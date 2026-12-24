/**
 * Unit tests for app/settings/tabs/PlatformsTab.tsx
 *
 * Had zero coverage before this rewrite, which generalised sync/unlink across
 * every token-linked platform (previously hardcoded to Xbox alone) and added
 * PlayStation's inline npsso form — a different shape entirely from Xbox's
 * redirect, since PSN has no OAuth authorization URL to send the browser to.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { PlatformsTab } from "@/app/(app)/settings/tabs/PlatformsTab"
import * as api from "@/lib/api"
import { toast } from "sonner"
import type { PlatformAccount, PlatformSyncStatus } from "@/lib/api"

vi.mock("@/lib/api")
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
}))
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

function platform(overrides: Partial<PlatformAccount> = {}): PlatformAccount {
  return {
    platform: "xbox",
    label: "Xbox",
    linked: false,
    display_name: null,
    last_sync_at: null,
    sync_last_error: null,
    available: true,
    unavailable_reason: null,
    ...overrides,
  }
}

const NOT_LINKED_STATUS: PlatformSyncStatus = { status: "not_linked" }

describe("PlatformsTab", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(api.getPlatformSyncStatus).mockResolvedValue(NOT_LINKED_STATUS)
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("shows a loading skeleton before platforms load", () => {
    vi.mocked(api.getPlatforms).mockImplementation(() => new Promise(() => {}))

    const { container } = render(<PlatformsTab />)

    expect(container.querySelector('[class*="animate-pulse"], [data-slot="skeleton"]')).toBeTruthy()
  })

  it("renders every platform's label", async () => {
    vi.mocked(api.getPlatforms).mockResolvedValue([
      platform({ platform: "steam", label: "Steam", linked: true }),
      platform({ platform: "xbox", label: "Xbox" }),
      platform({ platform: "playstation", label: "PlayStation" }),
    ])

    render(<PlatformsTab />)

    await waitFor(() => {
      expect(screen.getByText("Steam")).toBeInTheDocument()
      expect(screen.getByText("Xbox")).toBeInTheDocument()
      expect(screen.getByText("PlayStation")).toBeInTheDocument()
    })
  })

  it("gives Steam no action buttons — it's linked by signing in, not through here", async () => {
    vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "steam", label: "Steam", linked: true })])

    render(<PlatformsTab />)

    await waitFor(() => expect(screen.getByText("Steam")).toBeInTheDocument())
    expect(screen.queryByRole("button", { name: /sync/i })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /unlink/i })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /link/i })).not.toBeInTheDocument()
  })

  describe("Xbox — redirect-based linking", () => {
    it("shows a Link button when unlinked and available", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "xbox", label: "Xbox" })])

      render(<PlatformsTab />)

      await waitFor(() => expect(screen.getByRole("button", { name: /link/i })).toBeInTheDocument())
    })

    it("fetches the authorization URL when Link is clicked", async () => {
      const user = userEvent.setup()
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "xbox", label: "Xbox" })])
      vi.mocked(api.getXboxLinkUrl).mockImplementation(() => new Promise(() => {})) // never resolves — avoids jsdom navigation

      render(<PlatformsTab />)
      await user.click(await screen.findByRole("button", { name: /link/i }))

      expect(api.getXboxLinkUrl).toHaveBeenCalledOnce()
    })

    it("explains the missing app registration when not configured", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([
        platform({ platform: "xbox", label: "Xbox", available: false, unavailable_reason: "not_configured" }),
      ])

      render(<PlatformsTab />)

      await waitFor(() => expect(screen.getByText(/XBOX_CLIENT_ID/)).toBeInTheDocument())
    })
  })

  describe("PlayStation — pasted npsso, no redirect", () => {
    it("shows a code-entry form instead of a Link button when unlinked", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "playstation", label: "PlayStation" })])

      render(<PlatformsTab />)

      await waitFor(() => {
        expect(screen.getByPlaceholderText(/paste your playstation code/i)).toBeInTheDocument()
      })
      // No standalone "Link" button the way Xbox has — the form's own submit
      // button plays that role instead.
    })

    it("brings the code-entry form back when a linked account's last sync failed", async () => {
      /**
       * The gap this guards: a linked account whose stored code went stale
       * showed the error "link the account again" with no way to actually do
       * that — the form only rendered for an unlinked account, so recovering
       * meant unlinking first, which the message never even mentioned.
       */
      vi.mocked(api.getPlatforms).mockResolvedValue([
        platform({
          platform: "playstation", label: "PlayStation", linked: true,
          sync_last_error: "Your PlayStation code has stopped working — most likely it's simply expired.",
        }),
      ])

      render(<PlatformsTab />)

      await waitFor(() => {
        expect(screen.getByPlaceholderText(/paste your playstation code/i)).toBeInTheDocument()
      })
      expect(screen.getByRole("button", { name: /reconnect/i })).toBeInTheDocument()
    })

    it("does not show the form for a linked account with no error", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([
        platform({ platform: "playstation", label: "PlayStation", linked: true, sync_last_error: null }),
      ])

      render(<PlatformsTab />)

      await waitFor(() => expect(screen.getByRole("button", { name: /sync/i })).toBeInTheDocument())
      expect(screen.queryByPlaceholderText(/paste your playstation code/i)).not.toBeInTheDocument()
    })

    it("submitting the reconnect form calls the same link endpoint", async () => {
      const user = userEvent.setup()
      vi.mocked(api.getPlatforms).mockResolvedValue([
        platform({ platform: "playstation", label: "PlayStation", linked: true, sync_last_error: "stopped working" }),
      ])
      vi.mocked(api.linkPlaystation).mockResolvedValue({ status: "linked", display_name: "Sonctka-US" })

      render(<PlatformsTab />)
      const input = await screen.findByPlaceholderText(/paste your playstation code/i)
      await user.type(input, "fresh-npsso-value")
      await user.click(screen.getByRole("button", { name: /reconnect/i }))

      await waitFor(() => expect(api.linkPlaystation).toHaveBeenCalledWith("fresh-npsso-value"))
    })

    it("submits the pasted value and reports the linked identity", async () => {
      const user = userEvent.setup()
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "playstation", label: "PlayStation" })])
      vi.mocked(api.linkPlaystation).mockResolvedValue({ status: "linked", display_name: "Sonctka-US" })
      const { toast } = await import("sonner")

      render(<PlatformsTab />)
      const input = await screen.findByPlaceholderText(/paste your playstation code/i)
      await user.type(input, "fake-npsso-value")
      await user.click(screen.getByRole("button", { name: /link/i }))

      await waitFor(() => expect(api.linkPlaystation).toHaveBeenCalledWith("fake-npsso-value"))
      await waitFor(() => expect(toast.success).toHaveBeenCalledWith(expect.stringContaining("Sonctka-US")))
    })

    it("does not submit an empty code", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "playstation", label: "PlayStation" })])

      render(<PlatformsTab />)
      await screen.findByPlaceholderText(/paste your playstation code/i)

      expect(screen.getByRole("button", { name: /link/i })).toBeDisabled()
      expect(api.linkPlaystation).not.toHaveBeenCalled()
    })

    it("reports a clear error when the code doesn't work", async () => {
      const user = userEvent.setup()
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "playstation", label: "PlayStation" })])
      vi.mocked(api.linkPlaystation).mockRejectedValue(new api.ApiError(400, "bad code"))
      const { toast } = await import("sonner")

      render(<PlatformsTab />)
      const input = await screen.findByPlaceholderText(/paste your playstation code/i)
      await user.type(input, "expired-value")
      await user.click(screen.getByRole("button", { name: /link/i }))

      await waitFor(() => expect(toast.error).toHaveBeenCalled())
    })

    it("mentions the ~10-day expiry so a user knows to expect this again", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "playstation", label: "PlayStation" })])

      render(<PlatformsTab />)

      await waitFor(() => expect(screen.getByText(/10 days/)).toBeInTheDocument())
    })
  })

  describe("Nintendo Switch — hybrid: server-built URL, pasted-back result", () => {
    beforeEach(() => {
      vi.spyOn(window, "open").mockImplementation(() => null)
    })

    it("shows a Link button, not a form, when unlinked", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "switch", label: "Nintendo Switch" })])

      render(<PlatformsTab />)

      await waitFor(() => {
        expect(screen.getByRole("button", { name: /link nintendo account/i })).toBeInTheDocument()
      })
      expect(screen.queryByPlaceholderText(/paste the address/i)).not.toBeInTheDocument()
    })

    it("explains the pairing prerequisite before linking", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "switch", label: "Nintendo Switch" })])

      render(<PlatformsTab />)

      await waitFor(() => expect(screen.getByText(/parental controls/i)).toBeInTheDocument())
      expect(screen.getByText(/doesn't have them/i)).toBeInTheDocument()
    })

    it("fetches the authorization URL and opens it in a new tab when Link is clicked", async () => {
      const user = userEvent.setup()
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "switch", label: "Nintendo Switch" })])
      vi.mocked(api.getNintendoLinkUrl).mockResolvedValue({ authorization_url: "https://accounts.nintendo.com/authorize?x=1" })

      render(<PlatformsTab />)
      await user.click(await screen.findByRole("button", { name: /link nintendo account/i }))

      expect(api.getNintendoLinkUrl).toHaveBeenCalledOnce()
      expect(window.open).toHaveBeenCalledWith(
        "https://accounts.nintendo.com/authorize?x=1", "_blank", "noopener,noreferrer"
      )
    })

    it("reveals the paste-back form only after Link has been clicked", async () => {
      const user = userEvent.setup()
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "switch", label: "Nintendo Switch" })])
      vi.mocked(api.getNintendoLinkUrl).mockResolvedValue({ authorization_url: "https://accounts.nintendo.com/authorize" })

      render(<PlatformsTab />)
      expect(screen.queryByPlaceholderText(/paste the address/i)).not.toBeInTheDocument()

      await user.click(await screen.findByRole("button", { name: /link nintendo account/i }))

      await waitFor(() => expect(screen.getByPlaceholderText(/paste the address/i)).toBeInTheDocument())
    })

    it("submits the pasted redirect and reports the linked identity", async () => {
      const user = userEvent.setup()
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "switch", label: "Nintendo Switch" })])
      vi.mocked(api.getNintendoLinkUrl).mockResolvedValue({ authorization_url: "https://accounts.nintendo.com/authorize" })
      vi.mocked(api.linkNintendo).mockResolvedValue({ status: "linked", display_name: "Player One" })
      const { toast } = await import("sonner")

      render(<PlatformsTab />)
      await user.click(await screen.findByRole("button", { name: /link nintendo account/i }))
      const input = await screen.findByPlaceholderText(/paste the address/i)
      await user.type(input, "npf54789befb391a838://auth?session_token_code=abc&state=xyz")
      await user.click(screen.getByRole("button", { name: /^link$/i }))

      await waitFor(() =>
        expect(api.linkNintendo).toHaveBeenCalledWith("npf54789befb391a838://auth?session_token_code=abc&state=xyz")
      )
      await waitFor(() => expect(toast.success).toHaveBeenCalledWith(expect.stringContaining("Player One")))
    })

    it("does not submit an empty paste", async () => {
      const user = userEvent.setup()
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "switch", label: "Nintendo Switch" })])
      vi.mocked(api.getNintendoLinkUrl).mockResolvedValue({ authorization_url: "https://accounts.nintendo.com/authorize" })

      render(<PlatformsTab />)
      await user.click(await screen.findByRole("button", { name: /link nintendo account/i }))
      await screen.findByPlaceholderText(/paste the address/i)

      expect(screen.getByRole("button", { name: /^link$/i })).toBeDisabled()
      expect(api.linkNintendo).not.toHaveBeenCalled()
    })

    it("reports a clear error when the pasted redirect doesn't work", async () => {
      const user = userEvent.setup()
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "switch", label: "Nintendo Switch" })])
      vi.mocked(api.getNintendoLinkUrl).mockResolvedValue({ authorization_url: "https://accounts.nintendo.com/authorize" })
      vi.mocked(api.linkNintendo).mockRejectedValue(new api.ApiError(400, "bad redirect"))
      const { toast } = await import("sonner")

      render(<PlatformsTab />)
      await user.click(await screen.findByRole("button", { name: /link nintendo account/i }))
      const input = await screen.findByPlaceholderText(/paste the address/i)
      await user.type(input, "not-the-right-thing")
      await user.click(screen.getByRole("button", { name: /^link$/i }))

      await waitFor(() => expect(toast.error).toHaveBeenCalled())
    })

    it("brings the paste form back, as Reconnect, when a linked account's last sync failed", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([
        platform({
          platform: "switch", label: "Nintendo Switch", linked: true,
          sync_last_error: "This Nintendo Switch link has stopped working — link it again from Settings.",
        }),
      ])

      render(<PlatformsTab />)

      await waitFor(() => expect(screen.getByPlaceholderText(/paste the address/i)).toBeInTheDocument())
      expect(screen.getByRole("button", { name: /reconnect/i })).toBeInTheDocument()
    })

    it("does not show the pairing note or a Link button once linked", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([
        platform({ platform: "switch", label: "Nintendo Switch", linked: true, sync_last_error: null }),
      ])

      render(<PlatformsTab />)

      await waitFor(() => expect(screen.getByRole("button", { name: /sync/i })).toBeInTheDocument())
      expect(screen.queryByRole("button", { name: /link nintendo account/i })).not.toBeInTheDocument()
      expect(screen.queryByText(/parental controls/i)).not.toBeInTheDocument()
    })
  })

  describe("a linked token-based platform, generalised across Xbox and PlayStation", () => {
    it.each(["xbox", "playstation", "switch"] as const)("shows Sync and Unlink for a linked %s account", async (name) => {
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: name, label: name, linked: true })])

      render(<PlatformsTab />)

      await waitFor(() => {
        expect(screen.getByRole("button", { name: /sync/i })).toBeInTheDocument()
        expect(screen.getByRole("button", { name: /unlink/i })).toBeInTheDocument()
      })
    })

    it.each(["xbox", "playstation", "switch"] as const)("triggers a sync of the right platform for %s", async (name) => {
      const user = userEvent.setup()
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: name, label: name, linked: true })])
      vi.mocked(api.syncPlatform).mockResolvedValue({ status: "syncing" })

      render(<PlatformsTab />)
      await user.click(await screen.findByRole("button", { name: /sync/i }))

      expect(api.syncPlatform).toHaveBeenCalledWith(name)
    })

    it.each(["xbox", "playstation", "switch"] as const)("unlinks the right platform for %s", async (name) => {
      const user = userEvent.setup()
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: name, label: name, linked: true })])
      vi.mocked(api.unlinkPlatform).mockResolvedValue(undefined)

      render(<PlatformsTab />)
      await user.click(await screen.findByRole("button", { name: /unlink/i }))

      expect(api.unlinkPlatform).toHaveBeenCalledWith(name)
    })

    it("disables Sync while a sync is already running", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "playstation", label: "PlayStation", linked: true })])
      vi.mocked(api.getPlatformSyncStatus).mockResolvedValue({ status: "syncing" })

      render(<PlatformsTab />)

      await waitFor(() => expect(screen.getByRole("button", { name: /sync/i })).toBeDisabled())
    })

    it("shows the syncing indicator text while a sync runs", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "playstation", label: "PlayStation", linked: true })])
      vi.mocked(api.getPlatformSyncStatus).mockResolvedValue({ status: "syncing" })

      render(<PlatformsTab />)

      await waitFor(() => expect(screen.getByText(/importing your library/i)).toBeInTheDocument())
    })

    it("surfaces a sync error message when present", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([
        platform({ platform: "playstation", label: "PlayStation", linked: true, sync_last_error: "The stored PlayStation authorisation no longer works." }),
      ])

      render(<PlatformsTab />)

      await waitFor(() => expect(screen.getByText(/no longer works/)).toBeInTheDocument())
    })
  })

  // A press of Sync only *queues* a task. The server reports "syncing" once a
  // worker has claimed it, which can lag behind the press (queue wait, slow
  // start), so the first status read after the press says "complete" again.
  // The tab must keep showing progress through that gap and then report how
  // the sync ended, instead of looking like the press did nothing.
  describe("feedback after pressing Sync", () => {
    const PREVIOUS = "2026-12-12T10:00:00+00:00"
    const FRESH = "2026-12-24T19:30:00+00:00"

    function setup(statuses: PlatformSyncStatus[]) {
      vi.useFakeTimers({ shouldAdvanceTime: true })
      vi.mocked(api.getPlatforms).mockResolvedValue([
        platform({ platform: "xbox", label: "Xbox", linked: true, last_sync_at: PREVIOUS }),
      ])
      vi.mocked(api.syncPlatform).mockResolvedValue({ status: "syncing" })
      const queue = [...statuses]
      vi.mocked(api.getPlatformSyncStatus).mockImplementation(async () => (queue.length > 1 ? queue.shift()! : queue[0]))
    }

    afterEach(() => {
      vi.useRealTimers()
    })

    it("keeps showing progress while the worker has not claimed the sync yet", async () => {
      const idle: PlatformSyncStatus = { status: "complete", game_count: 31, last_sync_at: PREVIOUS }
      setup([idle])
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
      render(<PlatformsTab />)

      await user.click(await screen.findByRole("button", { name: /sync/i }))

      expect(await screen.findByText(/importing your library/i)).toBeInTheDocument()
      expect(screen.getByRole("button", { name: /sync/i })).toBeDisabled()
    })

    it("reports success with the game count once the sync finishes", async () => {
      const idle: PlatformSyncStatus = { status: "complete", game_count: 31, last_sync_at: PREVIOUS }
      setup([
        idle,
        idle,
        { status: "syncing", game_count: 31, last_sync_at: PREVIOUS },
        { status: "complete", game_count: 34, last_sync_at: FRESH },
      ])
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
      render(<PlatformsTab />)

      await user.click(await screen.findByRole("button", { name: /sync/i }))
      await vi.advanceTimersByTimeAsync(10_000)

      expect(toast.success).toHaveBeenCalledWith(expect.stringMatching(/Xbox synced.*34 games/))
      await waitFor(() => expect(screen.queryByText(/importing your library/i)).not.toBeInTheDocument())
      expect(screen.getByRole("button", { name: /sync/i })).toBeEnabled()
    })

    it("reports the failure when the sync ends in an error", async () => {
      const idle: PlatformSyncStatus = { status: "complete", game_count: 31, last_sync_at: PREVIOUS }
      setup([
        idle,
        idle,
        { status: "syncing", game_count: 31, last_sync_at: PREVIOUS },
        { status: "error", game_count: 31, last_sync_at: PREVIOUS, error: "Xbox sync failed: timeout" },
      ])
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
      render(<PlatformsTab />)

      await user.click(await screen.findByRole("button", { name: /sync/i }))
      await vi.advanceTimersByTimeAsync(10_000)

      expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/Xbox sync failed: timeout/))
    })

    it("says so when no worker picks the sync up in time", async () => {
      const idle: PlatformSyncStatus = { status: "complete", game_count: 31, last_sync_at: PREVIOUS }
      setup([idle])
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
      render(<PlatformsTab />)

      await user.click(await screen.findByRole("button", { name: /sync/i }))
      await vi.advanceTimersByTimeAsync(45_000)

      expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/didn't start|did not start/i))
      expect(screen.getByRole("button", { name: /sync/i })).toBeEnabled()
    })
  })

  it("states that syncing is manual only, for both platforms", async () => {
    vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "xbox", label: "Xbox" })])

    render(<PlatformsTab />)

    await waitFor(() => expect(screen.getByText(/nothing runs on a schedule/i)).toBeInTheDocument())
  })
})
