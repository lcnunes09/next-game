/**
 * Unit tests for app/settings/tabs/SubscriptionsTab.tsx
 *
 * The tab is a plain profile-preference toggle (PATCH /api/profile), not an
 * account link — see PlatformsTab.test.tsx for the OAuth-linking equivalent.
 * The one thing worth its own coverage is the PS Plus warning: it must only
 * appear when the toggle is on AND no PlayStation account is linked, since
 * the preference and the data source are deliberately decoupled.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { SubscriptionsTab } from "@/app/(app)/settings/tabs/SubscriptionsTab"
import * as api from "@/lib/api"
import type { UserProfile, PlatformAccount, PsPlusCatalogStatus } from "@/lib/api"

vi.mock("@/lib/api")
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

function profile(overrides: Partial<UserProfile> = {}): UserProfile {
  return {
    id: 1,
    user_id: 1,
    questionnaire_responses: null,
    taste_description: null,
    questionnaire_completed_at: null,
    exploration_preference: 0.5,
    taste_recency_emphasis: 0,
    has_gamepass: false,
    gamepass_tier: null,
    has_ps_plus: false,
    auto_pause_enabled: false,
    auto_pause_months: 2,
    auto_pause_require_other_game: true,
    active_window_days: 7,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  }
}

function platform(overrides: Partial<PlatformAccount> = {}): PlatformAccount {
  return {
    platform: "playstation",
    label: "PlayStation",
    linked: false,
    display_name: null,
    last_sync_at: null,
    sync_last_error: null,
    available: true,
    unavailable_reason: null,
    ...overrides,
  }
}

function catalogStatus(overrides: Partial<PsPlusCatalogStatus> = {}): PsPlusCatalogStatus {
  return { game_count: 0, last_synced_at: null, ...overrides }
}

describe("SubscriptionsTab", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(api.getPlatforms).mockResolvedValue([platform()])
    vi.mocked(api.getPsPlusCatalogStatus).mockResolvedValue(catalogStatus())
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("shows a loading skeleton before the profile loads", () => {
    vi.mocked(api.getProfile).mockImplementation(() => new Promise(() => {}))

    const { container } = render(<SubscriptionsTab />)

    expect(container.querySelector('[class*="animate-pulse"], [data-slot="skeleton"]')).toBeTruthy()
  })

  it("does not show a tier selector until Game Pass is toggled on", async () => {
    vi.mocked(api.getProfile).mockResolvedValue(profile({ has_gamepass: false }))

    render(<SubscriptionsTab />)

    await waitFor(() => expect(screen.getByText("Xbox Game Pass")).toBeInTheDocument())
    expect(screen.queryByText("Ultimate (Console + PC + EA Play)")).not.toBeInTheDocument()
  })

  it("shows the tier selector once Game Pass is on", async () => {
    vi.mocked(api.getProfile).mockResolvedValue(profile({ has_gamepass: true, gamepass_tier: "pc" }))

    render(<SubscriptionsTab />)

    await waitFor(() => expect(screen.getByText("Ultimate (Console + PC + EA Play)")).toBeInTheDocument())
  })

  it("toggling Game Pass on PATCHes has_gamepass", async () => {
    const user = userEvent.setup()
    vi.mocked(api.getProfile).mockResolvedValue(profile({ has_gamepass: false }))
    vi.mocked(api.updateProfile).mockResolvedValue(profile({ has_gamepass: true }))

    render(<SubscriptionsTab />)
    await waitFor(() => expect(screen.getByRole("switch", { name: "I have Xbox Game Pass" })).toBeInTheDocument())

    await user.click(screen.getByRole("switch", { name: "I have Xbox Game Pass" }))

    expect(api.updateProfile).toHaveBeenCalledWith({ has_gamepass: true })
  })

  it("picking a tier PATCHes gamepass_tier", async () => {
    const user = userEvent.setup()
    vi.mocked(api.getProfile).mockResolvedValue(profile({ has_gamepass: true, gamepass_tier: "console" }))
    vi.mocked(api.updateProfile).mockResolvedValue(profile({ has_gamepass: true, gamepass_tier: "ultimate" }))

    render(<SubscriptionsTab />)
    await waitFor(() => expect(screen.getByText("Ultimate (Console + PC + EA Play)")).toBeInTheDocument())

    await user.click(screen.getByText("Ultimate (Console + PC + EA Play)"))

    expect(api.updateProfile).toHaveBeenCalledWith({ gamepass_tier: "ultimate" })
  })

  it("warns when PS Plus is on but no PlayStation account is linked", async () => {
    vi.mocked(api.getProfile).mockResolvedValue(profile({ has_ps_plus: true }))
    vi.mocked(api.getPlatforms).mockResolvedValue([platform({ linked: false })])

    render(<SubscriptionsTab />)

    await waitFor(() => expect(screen.getByText("No PlayStation account linked")).toBeInTheDocument())
  })

  it("does not warn when PS Plus is on and PlayStation is linked", async () => {
    vi.mocked(api.getProfile).mockResolvedValue(profile({ has_ps_plus: true }))
    vi.mocked(api.getPlatforms).mockResolvedValue([platform({ linked: true })])

    render(<SubscriptionsTab />)

    await waitFor(() => expect(screen.getByText("PlayStation Plus")).toBeInTheDocument())
    expect(screen.queryByText("No PlayStation account linked")).not.toBeInTheDocument()
  })

  it("does not warn when PS Plus is off, regardless of linking", async () => {
    vi.mocked(api.getProfile).mockResolvedValue(profile({ has_ps_plus: false }))
    vi.mocked(api.getPlatforms).mockResolvedValue([platform({ linked: false })])

    render(<SubscriptionsTab />)

    await waitFor(() => expect(screen.getByText("PlayStation Plus")).toBeInTheDocument())
    expect(screen.queryByText("No PlayStation account linked")).not.toBeInTheDocument()
  })

  describe("PS Plus catalog sync", () => {
    it("does not show a sync button when PSN is not linked", async () => {
      vi.mocked(api.getProfile).mockResolvedValue(profile({ has_ps_plus: true }))
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ linked: false })])

      render(<SubscriptionsTab />)

      await waitFor(() => expect(screen.getByText("No PlayStation account linked")).toBeInTheDocument())
      expect(screen.queryByRole("button", { name: /sync catalog/i })).not.toBeInTheDocument()
    })

    it("shows a sync button once PS Plus is on and PSN is linked", async () => {
      vi.mocked(api.getProfile).mockResolvedValue(profile({ has_ps_plus: true }))
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ linked: true })])

      render(<SubscriptionsTab />)

      await waitFor(() => expect(screen.getByRole("button", { name: /sync catalog/i })).toBeInTheDocument())
    })

    it("shows the not-synced-yet hint before any sync has run", async () => {
      vi.mocked(api.getProfile).mockResolvedValue(profile({ has_ps_plus: true }))
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ linked: true })])
      vi.mocked(api.getPsPlusCatalogStatus).mockResolvedValue(catalogStatus({ game_count: 0 }))

      render(<SubscriptionsTab />)

      await waitFor(() => expect(screen.getByText(/not synced yet/i)).toBeInTheDocument())
    })

    it("shows the game count and last-synced date once synced", async () => {
      vi.mocked(api.getProfile).mockResolvedValue(profile({ has_ps_plus: true }))
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ linked: true })])
      vi.mocked(api.getPsPlusCatalogStatus).mockResolvedValue(
        catalogStatus({ game_count: 210, last_synced_at: "2026-08-24T12:00:00Z" })
      )

      render(<SubscriptionsTab />)

      await waitFor(() => expect(screen.getByText(/210 games/i)).toBeInTheDocument())
    })

    it("clicking sync calls syncPsPlusCatalog and refreshes the status", async () => {
      const user = userEvent.setup()
      vi.mocked(api.getProfile).mockResolvedValue(profile({ has_ps_plus: true }))
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ linked: true })])
      vi.mocked(api.getPsPlusCatalogStatus)
        .mockResolvedValueOnce(catalogStatus({ game_count: 0 }))
        .mockResolvedValueOnce(catalogStatus({ game_count: 210, last_synced_at: "2026-08-24T12:00:00Z" }))
      vi.mocked(api.syncPsPlusCatalog).mockResolvedValue({ status: "synced", seen: 210, removed: 0 })

      render(<SubscriptionsTab />)
      await waitFor(() => expect(screen.getByRole("button", { name: /sync catalog/i })).toBeInTheDocument())

      await user.click(screen.getByRole("button", { name: /sync catalog/i }))

      expect(api.syncPsPlusCatalog).toHaveBeenCalledOnce()
      await waitFor(() => expect(screen.getByText(/210 games/i)).toBeInTheDocument())
    })

    it("shows an error toast when the sync fails", async () => {
      const { toast } = await import("sonner")
      const user = userEvent.setup()
      vi.mocked(api.getProfile).mockResolvedValue(profile({ has_ps_plus: true }))
      vi.mocked(api.getPlatforms).mockResolvedValue([platform({ linked: true })])
      vi.mocked(api.syncPsPlusCatalog).mockRejectedValue(new Error("expired"))

      render(<SubscriptionsTab />)
      await waitFor(() => expect(screen.getByRole("button", { name: /sync catalog/i })).toBeInTheDocument())

      await user.click(screen.getByRole("button", { name: /sync catalog/i }))

      await waitFor(() => expect(toast.error).toHaveBeenCalled())
    })
  })
})
