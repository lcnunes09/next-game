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

  describe("a linked token-based platform, generalised across Xbox and PlayStation", () => {
    it.each(["xbox", "playstation"] as const)("shows Sync and Unlink for a linked %s account", async (name) => {
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: name, label: name, linked: true })])

      render(<PlatformsTab />)

      await waitFor(() => {
        expect(screen.getByRole("button", { name: /sync/i })).toBeInTheDocument()
        expect(screen.getByRole("button", { name: /unlink/i })).toBeInTheDocument()
      })
    })

    it.each(["xbox", "playstation"] as const)("triggers a sync of the right platform for %s", async (name) => {
      const user = userEvent.setup()
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: name, label: name, linked: true })])
      vi.mocked(api.syncPlatform).mockResolvedValue({ status: "syncing" })

      render(<PlatformsTab />)
      await user.click(await screen.findByRole("button", { name: /sync/i }))

      expect(api.syncPlatform).toHaveBeenCalledWith(name)
    })

    it.each(["xbox", "playstation"] as const)("unlinks the right platform for %s", async (name) => {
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

  it("states that syncing is manual only, for both platforms", async () => {
    vi.mocked(api.getPlatforms).mockResolvedValue([platform({ platform: "xbox", label: "Xbox" })])

    render(<PlatformsTab />)

    await waitFor(() => expect(screen.getByText(/nothing runs on a schedule/i)).toBeInTheDocument())
  })
})
