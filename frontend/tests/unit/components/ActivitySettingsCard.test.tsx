import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { ActivitySettingsCard } from "@/components/settings/ActivitySettingsCard"
import type { AutoPausePreview, UserProfile } from "@/lib/api"

vi.mock("@/lib/api", () => ({
  getAutoPausePreview: vi.fn(),
  updateProfile: vi.fn(),
}))

import { getAutoPausePreview, updateProfile } from "@/lib/api"

function makeProfile(overrides: Partial<UserProfile> = {}): UserProfile {
  return {
    id: 1,
    user_id: 1,
    questionnaire_responses: null,
    taste_description: null,
    questionnaire_completed_at: null,
    exploration_preference: 0.35,
    taste_recency_emphasis: 0,
    has_gamepass: false,
    gamepass_tier: null,
    has_ps_plus: false,
    auto_pause_enabled: false,
    auto_pause_months: 2,
    auto_pause_require_other_game: true,
    active_window_days: 7,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    ...overrides,
  }
}

function makePreview(overrides: Partial<AutoPausePreview> = {}): AutoPausePreview {
  return {
    would_pause: 0,
    would_resume: 0,
    skipped_no_date: 0,
    active_count: 5,
    has_recent_other_game: true,
    ...overrides,
  }
}

describe("ActivitySettingsCard", () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.mocked(getAutoPausePreview).mockResolvedValue(makePreview())
    vi.mocked(updateProfile).mockImplementation(async (data) =>
      makeProfile({ ...data }),
    )
  })

  it("renders default off state with active count preview and hides sub-controls", async () => {
    const { container } = render(<ActivitySettingsCard profile={makeProfile()} onSaved={vi.fn()} />)

    const toggle = screen.getByRole("switch", { name: /automatically pause inactive games/i })
    expect(toggle).toHaveAttribute("aria-checked", "false")
    expect(screen.queryByLabelText(/pause after/i)).not.toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled()

    await waitFor(() => {
      expect(getAutoPausePreview).toHaveBeenCalledWith({
        auto_pause_enabled: false,
        auto_pause_months: 2,
        auto_pause_require_other_game: true,
        active_window_days: 7,
      })
    })
    await waitFor(() => {
      expect(container.textContent).toMatch(/5 games played in the last 7 days/i)
    })
  })

  it("reveals sub-controls and previews paused and undated counts when toggled on", async () => {
    vi.mocked(getAutoPausePreview)
      .mockResolvedValueOnce(makePreview({ active_count: 5 }))
      .mockResolvedValueOnce(
        makePreview({
          active_count: 5,
          would_pause: 109,
          skipped_no_date: 5,
          has_recent_other_game: true,
        }),
      )

    const { container } = render(<ActivitySettingsCard profile={makeProfile()} onSaved={vi.fn()} />)
    await userEvent.click(screen.getByRole("switch", { name: /automatically pause inactive games/i }))

    expect(screen.getByLabelText(/pause after/i)).toHaveValue(2)
    expect(screen.getByRole("switch", { name: /only auto-pause if already playing another game/i })).toHaveAttribute("aria-checked", "true")
    await waitFor(() => {
      expect(container.textContent).toMatch(/109 Playing games will move to Paused/i)
    })
    expect(container.textContent).toMatch(/5 Playing games have no last-played date/i)
  })

  it("explains hiatus protection when no other game was played recently", async () => {
    vi.mocked(getAutoPausePreview).mockResolvedValue(
      makePreview({ would_pause: 0, has_recent_other_game: false }),
    )

    render(
      <ActivitySettingsCard
        profile={makeProfile({ auto_pause_enabled: true, auto_pause_require_other_game: true })}
        onSaved={vi.fn()}
      />,
    )

    expect(
      await screen.findByText(/no other game played in the last 2 months, so nothing will auto-pause/i),
    ).toBeInTheDocument()
  })

  it("shows resume count when auto-pause is turned off with auto-paused games", async () => {
    vi.mocked(getAutoPausePreview)
      .mockResolvedValueOnce(makePreview())
      .mockResolvedValueOnce(makePreview({ would_resume: 12 }))

    const { container } = render(
      <ActivitySettingsCard
        profile={makeProfile({ auto_pause_enabled: true })}
        onSaved={vi.fn()}
      />,
    )

    await userEvent.click(screen.getByRole("switch", { name: /automatically pause inactive games/i }))
    await waitFor(() => {
      expect(container.textContent).toMatch(/12 auto-paused games will return to Playing/i)
    })
  })

  it("validates out-of-range inputs and keeps Save disabled", async () => {
    render(
      <ActivitySettingsCard
        profile={makeProfile({ auto_pause_enabled: true })}
        onSaved={vi.fn()}
      />,
    )

    const daysInput = screen.getByLabelText(/actively playing window/i)
    await userEvent.clear(daysInput)
    await userEvent.type(daysInput, "91")
    expect(await screen.findByText(/between 1 and 90 days/i)).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled()

    await userEvent.clear(daysInput)
    await userEvent.type(daysInput, "14")
    const monthsInput = screen.getByLabelText(/pause after/i)
    await userEvent.clear(monthsInput)
    await userEvent.type(monthsInput, "25")
    expect(await screen.findByText(/between 1 and 24 months/i)).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled()
  })

  it("saves updated settings and notifies parent", async () => {
    const onSaved = vi.fn()
    render(<ActivitySettingsCard profile={makeProfile()} onSaved={onSaved} />)

    await userEvent.click(screen.getByRole("switch", { name: /automatically pause inactive games/i }))
    await userEvent.click(screen.getByRole("button", { name: "Save" }))

    await waitFor(() => {
      expect(updateProfile).toHaveBeenCalledWith({
        active_window_days: 7,
        auto_pause_enabled: true,
        auto_pause_months: 2,
        auto_pause_require_other_game: true,
      })
    })
    expect(onSaved).toHaveBeenCalledTimes(1)
    expect(await screen.findByRole("status")).toHaveTextContent("Saved")
  })

  it("shows an alert when saving fails", async () => {
    vi.mocked(updateProfile).mockRejectedValue(new Error("boom"))
    render(<ActivitySettingsCard profile={makeProfile()} onSaved={vi.fn()} />)

    await userEvent.click(screen.getByRole("switch", { name: /automatically pause inactive games/i }))
    await userEvent.click(screen.getByRole("button", { name: "Save" }))

    expect(await screen.findByRole("alert")).toHaveTextContent(/could not save/i)
  })
})
