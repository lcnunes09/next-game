import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, within } from "@testing-library/react"
import { LibrarySourcesCard } from "@/components/LibrarySourcesCard"
import userEvent from "@testing-library/user-event"
import type { SyncDetails, SyncSource, SyncStatus } from "@/lib/api"

const NOW = Date.parse("2026-12-12T12:00:00Z")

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
  render(<LibrarySourcesCard id="sources" now={NOW} visible status={status} onAction={onAction} />)
  return onAction
}

describe("LibrarySourcesCard", () => {
  beforeEach(() => localStorage.clear())

  it("renders nothing until the first status arrives", () => {
    const { container } = render(<LibrarySourcesCard id="sources" now={NOW} visible status={null} onAction={vi.fn()} />)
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
      "Steam: 940 games · 2h ago",
      "Xbox: Syncing, 12 games so far",
      "PlayStation: Needs attention",
      "Nintendo Switch: Not connected",
    ])
  })

  describe("freshness", () => {
    const stale = {
      ...SYNCED, platform: "xbox", last_sync_at: "2026-11-20T10:00:00Z",
    } as const

    it("marks an outdated source amber with a Sync now action, not as an error", async () => {
      const onAction = renderCard(build({ steam: SYNCED, xbox: stale }))
      const chip = screen.getByText(/Xbox:/).closest("li")!
      expect(chip).toHaveTextContent("Xbox: 940 games · 22d ago · Outdated")
      expect(screen.getByRole("region", { name: "Library sources" })).not.toHaveAttribute("data-tone", "danger")
      expect(screen.queryByText("Xbox hasn't synced yet.")).not.toBeInTheDocument()

      await userEvent.click(within(chip).getByRole("button", { name: /Sync now\s+Xbox/ }))
      expect(onAction).toHaveBeenCalledWith(expect.objectContaining({ platform: "xbox" }))
    })

    it("offers no Sync now on a fresh source", () => {
      renderCard(build({ steam: SYNCED }))
      expect(screen.queryByRole("button", { name: /Sync now/ })).not.toBeInTheDocument()
    })
  })

  it("never says IGDB or HowLongToBeat", () => {
    const { container } = render(
      <LibrarySourcesCard id="sources" now={NOW} visible status={build({ steam: SYNCED }, PARTLY)} onAction={vi.fn()} />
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
      expect(screen.getByRole("link", { name: "Manage accounts" })).toHaveClass("max-md:min-h-11")
    })

    it("is also the target of a Not connected chip", () => {
      renderCard(build({ steam: SYNCED }))
      expect(screen.getByRole("link", { name: /Xbox: Not connected/ })).toHaveAttribute("href", "/settings?tab=platforms")
    })
  })

  describe("visibility", () => {
    it("is shown when visible, with the id the header toggle points at", () => {
      renderCard(build({ steam: SYNCED }))
      const region = screen.getByRole("region", { name: "Library sources" })
      expect(region).toBeVisible()
      expect(region).toHaveAttribute("id", "sources")
    })

    it("stays in the page but hidden when not visible, so aria-controls resolves", () => {
      const { container } = render(
        <LibrarySourcesCard id="sources" now={NOW} visible={false} status={build({ steam: SYNCED })} onAction={vi.fn()} />
      )
      const card = container.querySelector("#sources") as HTMLElement
      expect(card).toBeInTheDocument()
      expect(card).not.toBeVisible()
    })

    it("keeps announcing milestones while hidden", () => {
      const { rerender } = render(
        <LibrarySourcesCard id="sources" now={NOW} visible={false} status={build({ steam: { linked: true, status: "syncing" } }, { total_games: 0, state: "idle" })} onAction={vi.fn()} />
      )
      rerender(<LibrarySourcesCard id="sources" now={NOW} visible={false} status={build({ steam: SYNCED })} onAction={vi.fn()} />)
      expect(screen.getByRole("status")).toHaveTextContent("Steam synced.")
    })

    it("has no collapse button of its own any more", () => {
      renderCard(build({ steam: SYNCED }))
      expect(screen.queryByRole("button", { name: /collapse|show sources/i })).not.toBeInTheDocument()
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
        <LibrarySourcesCard id="sources" now={NOW} visible status={build({ steam: { linked: true, status: "syncing" } }, { total_games: 0, state: "idle" })} onAction={vi.fn()} />
      )
      rerender(<LibrarySourcesCard id="sources" now={NOW} visible status={build({ steam: SYNCED }, PARTLY)} onAction={vi.fn()} />)
      const region = screen.getByRole("status")
      expect(region).toHaveTextContent("Steam synced. 940 games. Loading game details.")

      rerender(<LibrarySourcesCard id="sources" now={NOW} visible status={build({ steam: SYNCED }, { ...PARTLY, details_done: 400 })} onAction={vi.fn()} />)
      expect(region).toHaveTextContent("Steam synced. 940 games. Loading game details.")
    })
  })

  it("explains a Switch that synced with no games instead of showing 0 games", () => {
    renderCard(build({ steam: SYNCED, switch: { linked: true, status: "synced", game_count: 0, last_sync_at: "2026-12-12T11:59:30Z" } }))
    const items = within(screen.getByRole("list", { name: "Sources" })).getAllByRole("listitem")
    expect(items[3]).toHaveTextContent("Nintendo Switch: No games yet · just now")
    expect(screen.getByText(/Nintendo usually only reports games played after your console was paired/)).toBeInTheDocument()
    expect(screen.queryByText(/\b0 games/)).not.toBeInTheDocument()
  })

  it("shows no Switch note when the Switch has games", () => {
    renderCard(build({ steam: SYNCED, switch: { linked: true, status: "synced", game_count: 5, last_sync_at: "2026-12-12T11:59:30Z" } }))
    expect(screen.queryByText(/Nintendo usually only reports games/)).not.toBeInTheDocument()
  })
})
