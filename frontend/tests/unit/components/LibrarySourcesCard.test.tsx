import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { LibrarySourcesCard } from "@/components/LibrarySourcesCard"
import type { SyncDetails, SyncSource, SyncStatus } from "@/lib/api"

function src(platform: string, label: string, overrides: Partial<SyncSource> = {}): SyncSource {
  return {
    platform, label, linked: false, status: "not_connected", game_count: 0,
    last_sync_at: null, error_code: null, error_detail: null, action: null, ...overrides,
  }
}

const DONE: SyncDetails = {
  total_games: 940, details_done: 940, hltb_done: 940, state: "done", blocked_reason: null, last_progress_at: null,
}

function build(sources: Partial<Record<string, Partial<SyncSource>>>, details: Partial<SyncDetails> = {}): SyncStatus {
  const all: [string, string][] = [
    ["steam", "Steam"], ["xbox", "Xbox"], ["playstation", "PlayStation"], ["switch", "Nintendo Switch"],
  ]
  return {
    status: "complete",
    sources: all.map(([p, l]) => src(p, l, sources[p] ?? {})),
    details: { ...DONE, ...details },
  }
}

const SYNCED = { linked: true, status: "synced", game_count: 940, last_sync_at: "2026-12-12T10:00:00Z" } as const
const PARTLY = { total_games: 940, details_done: 312, state: "running" } as const

function renderCard(status: SyncStatus | null, onAction = vi.fn().mockResolvedValue(undefined)) {
  render(<LibrarySourcesCard status={status} onAction={onAction} />)
  return onAction
}

describe("LibrarySourcesCard", () => {
  beforeEach(() => localStorage.clear())

  it("renders nothing until the first status arrives", () => {
    const { container } = render(<LibrarySourcesCard status={null} onAction={vi.fn()} />)
    expect(container).toBeEmptyDOMElement()
  })

  it("shows one chip per store with a word for every state", () => {
    renderCard(build({
      steam: SYNCED,
      xbox: { linked: true, status: "syncing", game_count: 12 },
      playstation: { linked: true, status: "needs_attention", error_code: "sync_failed", action: "retry" },
    }))
    const list = screen.getByRole("list", { name: "Sources" })
    const items = within(list).getAllByRole("listitem")
    expect(items.map((i) => i.textContent)).toEqual([
      "Steam: Synced, 940 games",
      "Xbox: Syncing, 12 games so far",
      "PlayStation: Needs attention",
      "Nintendo Switch: Not connected",
    ])
  })

  it("never says IGDB or HowLongToBeat", () => {
    const { container } = render(
      <LibrarySourcesCard status={build({ steam: SYNCED }, PARTLY)} onAction={vi.fn()} />
    )
    expect(container.textContent).not.toMatch(/igdb|howlongtobeat|hltb/i)
  })

  describe("details progress", () => {
    it("shows N of M with a labelled progress bar", () => {
      renderCard(build({ steam: SYNCED }, PARTLY))
      expect(screen.getByText("Loading game details: 312 of 940")).toBeInTheDocument()
      const bar = screen.getByRole("progressbar", { name: "Loading game details: 312 of 940" })
      expect(bar).toHaveAttribute("aria-valuenow", "33")
      expect(bar).toHaveAttribute("aria-valuetext", "312 of 940")
      expect(screen.getByText("You can keep browsing. This can take a while.")).toBeInTheDocument()
    })

    it("disappears when details are done", () => {
      renderCard(build({ steam: SYNCED }))
      expect(screen.queryByText(/Loading game details/)).toBeNull()
      expect(screen.queryByRole("progressbar")).toBeNull()
    })

    it("shows an indeterminate bar while the first import runs", () => {
      renderCard(build({ steam: { linked: true, status: "syncing" } }, { total_games: 0, state: "idle" }))
      const bar = screen.getByRole("progressbar", { name: "Finding your games on Steam" })
      expect(bar).not.toHaveAttribute("aria-valuenow")
    })

    it("says it is checking for changes on a re-sync", () => {
      renderCard(build({ steam: { ...SYNCED, status: "syncing" } }))
      expect(screen.getByRole("progressbar", { name: "Checking Steam for new games" })).toBeInTheDocument()
    })
  })

  describe("errors", () => {
    const privateSteam = {
      linked: true, status: "needs_attention", error_code: "steam_profile_private", action: "retry",
      error_detail: "raw detail IGDB",
    } as const

    it("shows plain copy and one Try again action for a private profile", async () => {
      const onAction = renderCard(build({ steam: privateSteam }))
      expect(screen.getByText("Steam can't see your games.")).toBeInTheDocument()
      expect(screen.queryByText(/raw detail/)).toBeNull()
      await userEvent.click(screen.getByRole("button", { name: "Try again" }))
      expect(onAction).toHaveBeenCalledWith(expect.objectContaining({ platform: "steam" }))
    })

    it("links an expired token to the accounts page", () => {
      renderCard(build({
        steam: SYNCED,
        xbox: { linked: true, status: "needs_attention", error_code: "token_expired", action: "reconnect" },
      }))
      expect(screen.getByText("Xbox needs you to sign in again.")).toBeInTheDocument()
      expect(screen.getByRole("link", { name: "Reconnect Xbox" })).toHaveAttribute("href", "/settings?tab=platforms")
    })

    it("tints the card danger when something needs attention", () => {
      renderCard(build({ steam: privateSteam }))
      expect(screen.getByRole("region", { name: "Library sources" })).toHaveAttribute("data-tone", "danger")
    })

    it("opens the Steam privacy page safely in a new tab", () => {
      renderCard(build({ steam: privateSteam }))
      const link = screen.getByRole("link", { name: /Open Steam privacy settings/ })
      expect(link).toHaveAttribute("href", "https://steamcommunity.com/my/edit/settings")
      expect(link).toHaveAttribute("target", "_blank")
      expect(link.getAttribute("rel")).toContain("noopener")
      expect(within(link).getByText("(opens in a new tab)")).toHaveClass("sr-only")
    })

    it("passes the right source to the action for a non-Steam source", async () => {
      const onAction = renderCard(build({
        steam: SYNCED,
        xbox: { linked: true, status: "needs_attention", error_code: "not_synced_yet", action: "retry" },
      }))
      await userEvent.click(screen.getByRole("button", { name: "Sync now" }))
      expect(onAction).toHaveBeenCalledTimes(1)
      expect(onAction).toHaveBeenCalledWith(expect.objectContaining({ platform: "xbox", error_code: "not_synced_yet" }))
    })

    it("disables the action while it runs", async () => {
      let finish: () => void = () => {}
      const onAction = vi.fn(() => new Promise<void>((r) => { finish = r }))
      renderCard(build({ steam: privateSteam }), onAction)
      await userEvent.click(screen.getByRole("button", { name: "Try again" }))
      expect(screen.getByRole("button", { name: "Try again" })).toBeDisabled()
      finish()
      expect(await screen.findByRole("button", { name: "Try again" })).toBeEnabled()
    })
  })

  describe("tone", () => {
    it("is success when everything is synced and loaded", () => {
      renderCard(build({ steam: SYNCED }))
      expect(screen.getByRole("region", { name: "Library sources" })).toHaveAttribute("data-tone", "success")
    })

    it("has no tone while details load", () => {
      renderCard(build({ steam: SYNCED }, PARTLY))
      expect(screen.getByRole("region", { name: "Library sources" })).not.toHaveAttribute("data-tone")
    })
  })

  describe("manage accounts link", () => {
    it.each([
      ["syncing", build({ steam: { linked: true, status: "syncing" } })],
      ["partly loaded", build({ steam: SYNCED }, PARTLY)],
      ["failing", build({ steam: { linked: true, status: "needs_attention", error_code: "sync_failed" } })],
      ["done", build({ steam: SYNCED })],
    ])("is visible when %s", (_name, status) => {
      renderCard(status)
      expect(screen.getByRole("link", { name: "Manage accounts" })).toHaveAttribute("href", "/settings?tab=platforms")
    })

    it("stays visible when collapsed", async () => {
      renderCard(build({ steam: SYNCED }))
      await userEvent.click(screen.getByRole("button", { name: "Collapse" }))
      expect(screen.getByRole("link", { name: "Manage accounts" })).toBeVisible()
    })

    it("is also the target of a Not connected chip", () => {
      renderCard(build({ steam: SYNCED }))
      expect(screen.getByRole("link", { name: /Xbox: Not connected/ })).toHaveAttribute("href", "/settings?tab=platforms")
    })
  })

  describe("collapse", () => {
    it("toggles aria-expanded and points aria-controls at the body", async () => {
      renderCard(build({ steam: SYNCED }))
      const button = screen.getByRole("button", { name: "Collapse" })
      expect(button).toHaveAttribute("aria-expanded", "true")
      const body = document.getElementById(button.getAttribute("aria-controls")!)!
      expect(body).toBeVisible()

      await userEvent.click(button)
      const show = screen.getByRole("button", { name: "Show sources" })
      expect(show).toHaveAttribute("aria-expanded", "false")
      expect(show).toHaveAttribute("aria-controls", body.id)
      expect(body).not.toBeVisible()
    })

    it("remembers the choice in localStorage", async () => {
      renderCard(build({ steam: SYNCED }))
      await userEvent.click(screen.getByRole("button", { name: "Collapse" }))
      expect(localStorage.getItem("ng_sources_collapsed")).toBe("1")
    })

    it("opens collapsed when that was remembered, still showing every platform", () => {
      localStorage.setItem("ng_sources_collapsed", "1")
      renderCard(build({ steam: SYNCED }))
      expect(screen.getByRole("button", { name: "Show sources" })).toBeInTheDocument()
      const list = screen.getByRole("list", { name: "Sources" })
      expect(list).toBeVisible()
      for (const label of ["Steam", "Xbox", "PlayStation", "Nintendo Switch"]) {
        expect(within(list).getByText(`${label}:`)).toBeVisible()
      }
      expect(screen.queryByText("All sources synced")).not.toBeInTheDocument()
    })

    const failing = {
      linked: true, status: "needs_attention", error_code: "steam_profile_private", action: "retry",
    } as const

    it("opens by itself for an error although collapsed was remembered, storing nothing", () => {
      localStorage.setItem("ng_sources_collapsed", "1")
      renderCard(build({ steam: failing }))
      expect(screen.getByRole("button", { name: "Collapse" })).toHaveAttribute("aria-expanded", "true")
      expect(screen.getByRole("list", { name: "Sources" })).toBeVisible()
      expect(localStorage.getItem("ng_sources_collapsed")).toBe("1")
    })

    it("does not open for a normal sync when collapsed was remembered", () => {
      localStorage.setItem("ng_sources_collapsed", "1")
      renderCard(build({ steam: { linked: true, status: "syncing" } }, PARTLY))
      expect(screen.getByRole("button", { name: "Show sources" })).toHaveAttribute("aria-expanded", "false")
    })

    it("applies the remembered collapse again once the problem clears", () => {
      localStorage.setItem("ng_sources_collapsed", "1")
      const { rerender } = render(<LibrarySourcesCard status={build({ steam: failing })} onAction={vi.fn()} />)
      expect(screen.getByRole("button", { name: "Collapse" })).toBeInTheDocument()
      rerender(<LibrarySourcesCard status={build({ steam: SYNCED })} onAction={vi.fn()} />)
      expect(screen.getByRole("button", { name: "Show sources" })).toBeInTheDocument()
    })

    it("lets Collapse work while an error shows, keeping the chips and the error", async () => {
      renderCard(build({ steam: failing }))
      await userEvent.click(screen.getByRole("button", { name: "Collapse" }))
      expect(screen.getByRole("button", { name: "Show sources" })).toHaveAttribute("aria-expanded", "false")
      expect(screen.getByRole("list", { name: "Sources" })).toBeVisible()
      expect(screen.getByText("Steam can't see your games.")).toBeVisible()
      expect(screen.getByRole("button", { name: "Try again" })).toBeVisible()
    })

    it("re-opens a collapsed card when a different error appears", async () => {
      const { rerender } = render(<LibrarySourcesCard status={build({ steam: failing })} onAction={vi.fn()} />)
      await userEvent.click(screen.getByRole("button", { name: "Collapse" }))
      rerender(<LibrarySourcesCard
        status={build({ steam: failing, xbox: { linked: true, status: "needs_attention", error_code: "token_expired", action: "reconnect" } })}
        onAction={vi.fn()}
      />)
      expect(screen.getByRole("button", { name: "Collapse" })).toHaveAttribute("aria-expanded", "true")
    })

    it("is expanded by default", () => {
      renderCard(build({ steam: { linked: true, status: "syncing" } }))
      expect(screen.getByRole("button", { name: "Collapse" })).toHaveAttribute("aria-expanded", "true")
    })
  })

  describe("announcements", () => {
    it("has one polite status region, silent at first", () => {
      renderCard(build({ steam: SYNCED }, PARTLY))
      const regions = screen.getAllByRole("status")
      expect(regions).toHaveLength(1)
      expect(regions[0]).toBeEmptyDOMElement()
    })

    it("announces a milestone but not count ticks", () => {
      const { rerender } = render(
        <LibrarySourcesCard status={build({ steam: { linked: true, status: "syncing" } }, { total_games: 0, state: "idle" })} onAction={vi.fn()} />
      )
      rerender(<LibrarySourcesCard status={build({ steam: SYNCED }, PARTLY)} onAction={vi.fn()} />)
      const region = screen.getByRole("status")
      expect(region).toHaveTextContent("Steam synced. 940 games. Loading game details.")

      rerender(<LibrarySourcesCard status={build({ steam: SYNCED }, { ...PARTLY, details_done: 400 })} onAction={vi.fn()} />)
      expect(region).toHaveTextContent("Steam synced. 940 games. Loading game details.")
    })
  })
})
