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
let mockSearch = ""
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(mockSearch),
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
    sync_outcome: null,
    available: true,
    unavailable_reason: null,
    ...overrides,
  }
}

const NOT_LINKED_STATUS: PlatformSyncStatus = { status: "not_linked" }

describe("PlatformsTab", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockSearch = ""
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

  describe("Switch with nothing to import yet", () => {
    const linkedSwitch = () =>
      platform({ platform: "switch", label: "Nintendo Switch", linked: true, display_name: "Player One", last_sync_at: "2026-12-24T22:00:00Z" })

    it("explains why a synced Switch has no games instead of saying 0 games", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([linkedSwitch()])
      vi.mocked(api.getPlatformSyncStatus).mockResolvedValue({ status: "complete", game_count: 0, last_sync_at: "2026-12-24T22:00:00Z" })

      render(<PlatformsTab />)

      expect(await screen.findByText(/Nintendo usually only reports games played after your console was paired/)).toBeInTheDocument()
      expect(screen.queryByText(/0 games/)).not.toBeInTheDocument()
    })

    it("keeps the plain count once the Switch has games", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([linkedSwitch()])
      vi.mocked(api.getPlatformSyncStatus).mockResolvedValue({ status: "complete", game_count: 6, last_sync_at: "2026-12-24T22:00:00Z" })

      render(<PlatformsTab />)

      expect(await screen.findByText(/6 games/)).toBeInTheDocument()
      expect(screen.queryByText(/Nintendo usually only reports games/)).not.toBeInTheDocument()
    })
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

    it("opens the Microsoft sign-in in a new tab, for Link and for Reconnect", async () => {
      const user = userEvent.setup()
      const open = vi.spyOn(window, "open").mockReturnValue(null)
      vi.mocked(api.getXboxLinkUrl).mockResolvedValue({ authorization_url: "https://login.example/authorize?x=1" })
      vi.mocked(api.getPlatforms).mockResolvedValue([
        platform({ platform: "xbox", label: "Xbox", linked: true, sync_last_error: "The Xbox authorisation is no longer valid.", sync_outcome: "sign_in_failed" }),
      ])

      render(<PlatformsTab />)
      await user.click(await screen.findByRole("button", { name: "Reconnect Xbox" }))

      await waitFor(() =>
        expect(open).toHaveBeenCalledWith("https://login.example/authorize?x=1", "_blank", "noopener,noreferrer"),
      )
    })

    describe("when the saved authorisation is no longer valid", () => {
      const expired = platform({
        platform: "xbox",
        label: "Xbox",
        linked: true,
        sync_last_error: "The Xbox authorisation is no longer valid. Select Reconnect to link the account again.", sync_outcome: "sign_in_failed",
      })

      it("offers a Reconnect button next to Sync and Unlink", async () => {
        vi.mocked(api.getPlatforms).mockResolvedValue([expired])

        render(<PlatformsTab />)

        expect(await screen.findByRole("button", { name: "Reconnect Xbox" })).toBeInTheDocument()
        expect(screen.getByRole("button", { name: /^sync/i })).toBeInTheDocument()
        expect(screen.getByRole("button", { name: /^unlink/i })).toBeInTheDocument()
      })

      it("starts the normal Xbox link flow when Reconnect is pressed, without unlinking", async () => {
        const user = userEvent.setup()
        vi.mocked(api.getPlatforms).mockResolvedValue([expired])
        vi.mocked(api.getXboxLinkUrl).mockImplementation(() => new Promise(() => {}))

        render(<PlatformsTab />)
        await user.click(await screen.findByRole("button", { name: "Reconnect Xbox" }))

        expect(api.getXboxLinkUrl).toHaveBeenCalledOnce()
        expect(api.unlinkPlatform).not.toHaveBeenCalled()
      })

      it("does not offer Reconnect after a sync that failed for another reason", async () => {
        vi.mocked(api.getPlatforms).mockResolvedValue([
          { ...expired, sync_last_error: "Xbox sync failed: timeout", sync_outcome: "error" },
        ])

        render(<PlatformsTab />)

        await screen.findByRole("button", { name: /^unlink/i })
        expect(screen.queryByRole("button", { name: "Reconnect Xbox" })).not.toBeInTheDocument()
      })

      it("does not offer Reconnect when Xbox is not linked", async () => {
        vi.mocked(api.getPlatforms).mockResolvedValue([{ ...expired, linked: false }])

        render(<PlatformsTab />)

        await screen.findByText("Xbox")
        expect(screen.queryByRole("button", { name: "Reconnect Xbox" })).not.toBeInTheDocument()
      })

      it("does not offer Reconnect while the link works", async () => {
        vi.mocked(api.getPlatforms).mockResolvedValue([{ ...expired, sync_last_error: null, sync_outcome: "ok" }])

        render(<PlatformsTab />)

        await screen.findByRole("button", { name: /^unlink/i })
        expect(screen.queryByRole("button", { name: "Reconnect Xbox" })).not.toBeInTheDocument()
      })
    })

    it("explains the missing app registration when not configured", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([
        platform({ platform: "xbox", label: "Xbox", available: false, unavailable_reason: "not_configured" }),
      ])

      render(<PlatformsTab />)

      await waitFor(() => expect(screen.getByText(/XBOX_CLIENT_ID/)).toBeInTheDocument())
    })

    it("shows the specific reason from the server instead of a generic line", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([
        platform({
          platform: "xbox",
          label: "Xbox",
          available: false,
          unavailable_reason: "not_configured",
          unavailable_detail: "XBOX_CLIENT_ID is not an Application (client) ID.",
        }),
      ])

      render(<PlatformsTab />)

      expect(await screen.findByText(/is not an Application \(client\) ID/)).toBeInTheDocument()
    })

    it("explains why a linked account cannot be reconnected when the settings are bad", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([
        platform({
          platform: "xbox",
          label: "Xbox",
          linked: true,
          display_name: "Gamer",
          sync_last_error: "The Xbox authorisation is no longer valid.", sync_outcome: "sign_in_failed",
          available: false,
          unavailable_reason: "not_configured",
          unavailable_detail: "XBOX_CLIENT_ID still holds an unresolved 1Password reference.",
        }),
      ])

      render(<PlatformsTab />)

      expect(await screen.findByText(/unresolved 1Password reference/)).toBeInTheDocument()
      expect(screen.queryByRole("button", { name: "Reconnect Xbox" })).not.toBeInTheDocument()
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
          sync_last_error: "Your PlayStation code has stopped working — most likely it's simply expired.", sync_outcome: "sign_in_failed",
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
        platform({ platform: "playstation", label: "PlayStation", linked: true, sync_last_error: "stopped working", sync_outcome: "sign_in_failed" }),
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

    it("shows the server's specific reason when the link is rejected", async () => {
      const user = userEvent.setup()
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "switch", label: "Nintendo Switch" })])
      vi.mocked(api.getNintendoLinkUrl).mockResolvedValue({ authorization_url: "https://accounts.nintendo.com/authorize" })
      vi.mocked(api.linkNintendo).mockRejectedValue(
        Object.assign(
          new Error('API error 400: {"detail":"Nintendo rejected that link — it was already used or has expired."}'),
          { status: 400 },
        )
      )
      const { toast } = await import("sonner")

      render(<PlatformsTab />)
      await user.click(await screen.findByRole("button", { name: /link nintendo account/i }))
      await user.type(await screen.findByPlaceholderText(/paste the address/i), "npf1://auth#x=1")
      await user.click(screen.getByRole("button", { name: /^link$/i }))

      await waitFor(() =>
        expect(toast.error).toHaveBeenCalledWith("Nintendo rejected that link — it was already used or has expired.")
      )
    })

    it("brings the paste form back, as Reconnect, when a linked account's last sync failed", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([
        platform({
          platform: "switch", label: "Nintendo Switch", linked: true,
          sync_last_error: "This Nintendo Switch link has stopped working — link it again from Settings.", sync_outcome: "sign_in_failed",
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

      await waitFor(() => expect(screen.getByRole("button", { name: /sync/i })).toHaveAttribute("aria-disabled", "true"))
    })

    it("shows the syncing indicator text while a sync runs", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "playstation", label: "PlayStation", linked: true })])
      vi.mocked(api.getPlatformSyncStatus).mockResolvedValue({ status: "syncing" })

      render(<PlatformsTab />)

      await waitFor(() => expect(screen.getByText(/importing your library/i)).toBeInTheDocument())
    })

    it("surfaces a sync error message when present", async () => {
      vi.mocked(api.getPlatforms).mockResolvedValue([
        platform({ platform: "playstation", label: "PlayStation", linked: true, sync_last_error: "The stored PlayStation authorisation no longer works.", sync_outcome: "sign_in_failed" }),
      ])

      render(<PlatformsTab />)

      await waitFor(() => expect(screen.getByText(/no longer works/)).toBeInTheDocument())
    })
  })

  // A press of Sync only queues a task. The server reports "syncing" with
  // queued=true until a worker starts it, then plain "syncing", and a queue mark
  // that no worker starts expires after three minutes. These tests drive the tab
  // with exactly those statuses.
  describe("feedback after pressing Sync", () => {
    const PREVIOUS = "2026-12-12T10:00:00+00:00"
    const FRESH = "2026-12-24T19:30:00+00:00"
    const idle: PlatformSyncStatus = { status: "complete", game_count: 31, last_sync_at: PREVIOUS }
    const queued: PlatformSyncStatus = { status: "syncing", game_count: 31, last_sync_at: PREVIOUS, queued: true }
    const running: PlatformSyncStatus = { status: "syncing", game_count: 31, last_sync_at: PREVIOUS, queued: false }

    /** Each status is served once, in order; the last one repeats. */
    function setup(statuses: PlatformSyncStatus[]) {
      vi.useFakeTimers({ shouldAdvanceTime: true })
      vi.mocked(api.getPlatforms).mockResolvedValue([
        platform({ platform: "xbox", label: "Xbox", linked: true, last_sync_at: PREVIOUS }),
      ])
      vi.mocked(api.syncPlatform).mockResolvedValue({ status: "syncing" })
      const queue = [...statuses]
      vi.mocked(api.getPlatformSyncStatus).mockImplementation(async () => (queue.length > 1 ? queue.shift()! : queue[0]))
    }

    async function press() {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
      render(<PlatformsTab />)
      await user.click(await screen.findByRole("button", { name: /sync/i }))
    }

    afterEach(() => {
      vi.useRealTimers()
    })

    it("shows that it is waiting for a worker right after the press", async () => {
      setup([idle, queued])
      await press()

      expect(await screen.findByText(/waiting for the background worker/i)).toBeInTheDocument()
      expect(screen.getByRole("button", { name: /sync/i })).toHaveAttribute("aria-disabled", "true")
    })

    it("reports success with the game count and keeps it on screen", async () => {
      setup([idle, queued, running, { status: "complete", game_count: 34, last_sync_at: FRESH }])
      await press()
      await vi.advanceTimersByTimeAsync(10_000)

      expect(toast.success).toHaveBeenCalledWith(expect.stringMatching(/Xbox synced.*34 games/))
      await waitFor(() => expect(screen.queryByText(/importing your library/i)).not.toBeInTheDocument())
      expect(screen.getByRole("status")).toHaveTextContent(/Xbox synced.*34 games/)
      expect(screen.getByRole("button", { name: /sync/i })).toHaveAttribute("aria-disabled", "false")
    })

    it("reports the failure when the sync ends in an error", async () => {
      setup([idle, queued, running, { ...idle, status: "error", error: "Xbox sync failed: timeout" }])
      await press()
      await vi.advanceTimersByTimeAsync(10_000)

      expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/Xbox sync failed: timeout/))
    })

    it("does not call a fast finish with the same error 'not started'", async () => {
      const failed: PlatformSyncStatus = { ...idle, status: "error", error: "Xbox sync failed: timeout" }
      // The worker started and failed between two polls: queued, then straight back to the same error.
      setup([failed, queued, failed])
      await press()
      await vi.advanceTimersByTimeAsync(10_000)

      expect(toast.error).toHaveBeenCalledWith("Xbox sync failed: timeout")
      expect(toast.error).not.toHaveBeenCalledWith(expect.stringMatching(/didn't start/i))
    })

    it("says so, and stops spinning, when the queue mark expires with no worker", async () => {
      setup([idle])
      let pressedAt = 0
      vi.mocked(api.syncPlatform).mockImplementation(async () => {
        pressedAt = Date.now()
        return { status: "syncing" }
      })
      // Like the server: queued for three minutes after the press, then idle again.
      vi.mocked(api.getPlatformSyncStatus).mockImplementation(async () =>
        pressedAt && Date.now() - pressedAt < 180_000 ? queued : idle
      )
      await press()
      await vi.advanceTimersByTimeAsync(185_000)

      expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/didn't start/i))
      expect(screen.getByRole("status")).toHaveTextContent(/didn't start/i)
      expect(screen.getByRole("button", { name: /sync/i })).toHaveAttribute("aria-disabled", "false")
    })
  })

  it("says which platforms sync by themselves and which only when Sync is pressed", async () => {
    vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "xbox", label: "Xbox" })])

    render(<PlatformsTab />)

    await waitFor(() => expect(screen.getByText(/also sync once a day by themselves/i)).toBeInTheDocument())
    expect(screen.getByText(/Nintendo Switch syncs only when you press Sync/i)).toBeInTheDocument()
  })

  it("does not offer Reconnect for Nintendo Switch after a sync that only stopped early", async () => {
    vi.mocked(api.getPlatforms).mockResolvedValue([
      platform({
        platform: "switch", label: "Nintendo Switch", linked: true,
        sync_last_error: "Nintendo asked the app to slow down. Your link is fine.", sync_outcome: "throttled",
      }),
    ])

    render(<PlatformsTab />)

    await waitFor(() => expect(screen.getByText(/your link is fine/i)).toBeInTheDocument())
    expect(screen.queryByRole("button", { name: /reconnect/i })).not.toBeInTheDocument()
  })

  it("does not offer Reconnect for a sync that only stopped early", async () => {
    vi.mocked(api.getPlatforms).mockResolvedValue([
      platform({
        platform: "playstation", label: "PlayStation", linked: true,
        sync_last_error: "PlayStation asked the app to slow down. Your sign-in is fine.", sync_outcome: "throttled",
      }),
    ])

    render(<PlatformsTab />)

    await waitFor(() => expect(screen.getByText(/your sign-in is fine/i)).toBeInTheDocument())
    expect(screen.queryByPlaceholderText(/paste your playstation code/i)).not.toBeInTheDocument()
  })

  describe("coming back from Microsoft", () => {
    beforeEach(() => {
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ linked: true, display_name: "G" })])
    })

    it("says Xbox was reconnected when an existing link was refreshed", async () => {
      mockSearch = "tab=platforms&xbox=reconnected"

      render(<PlatformsTab />)

      await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Xbox reconnected."))
    })

    it("says Xbox was linked on a first link", async () => {
      mockSearch = "tab=platforms&xbox=linked"

      render(<PlatformsTab />)

      await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Xbox account linked."))
    })

    it("clears the result from the address so a reload does not repeat the message", async () => {
      mockSearch = "tab=platforms&xbox=reconnected"
      const replace = vi.spyOn(window.history, "replaceState")

      render(<PlatformsTab />)

      await waitFor(() => expect(replace).toHaveBeenCalledWith({}, "", "/settings?tab=platforms"))
    })
  })
})
