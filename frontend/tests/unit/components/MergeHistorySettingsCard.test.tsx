import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { toast } from "sonner"
import { MergeHistorySettingsCard } from "@/components/settings/MergeHistorySettingsCard"
import { ApiError, getRecentMerges, undoLibraryMerge, updateProfile, type UserProfile } from "@/lib/api"
import type { MergeHistoryEntry } from "@/types"

vi.mock("sonner", () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}))

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api")
  return {
    ...actual,
    getRecentMerges: vi.fn(),
    undoLibraryMerge: vi.fn(),
    updateProfile: vi.fn(),
  }
})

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
    merge_history_retention_days: 90,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    ...overrides,
  }
}

function makeMergeEntry(overrides: Partial<MergeHistoryEntry> = {}): MergeHistoryEntry {
  return {
    id: 10,
    winner_game_id: 1,
    loser_game_id: 2,
    winner_name: "Winner Game",
    loser_name: "Loser Game",
    merge_source: "manual",
    created_at: "2026-12-30T10:00:00Z",
    undone_at: null,
    can_undo: true,
    ...overrides,
  }
}

describe("MergeHistorySettingsCard", () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.mocked(getRecentMerges).mockResolvedValue([])
    vi.mocked(updateProfile).mockImplementation(async (data) => makeProfile({ ...data }))
  })

  it("renders retention setting with default 90 days and saves updated value including 0", async () => {
    const onSaved = vi.fn()
    render(<MergeHistorySettingsCard profile={makeProfile()} onSaved={onSaved} />)

    const input = screen.getByLabelText(/merge history retention/i)
    expect(input).toHaveValue(90)

    const user = userEvent.setup()
    await user.clear(input)
    await user.type(input, "0")
    await user.click(screen.getByRole("button", { name: /^save$/i }))

    await waitFor(() => {
      expect(updateProfile).toHaveBeenCalledWith({ merge_history_retention_days: 0 })
      expect(onSaved).toHaveBeenCalled()
    })
    expect(screen.getByText(/saved/i)).toBeInTheDocument()
  })

  it("validates retention days range before saving", async () => {
    render(<MergeHistorySettingsCard profile={makeProfile()} onSaved={vi.fn()} />)
    const input = screen.getByLabelText(/merge history retention/i)
    const user = userEvent.setup()

    await user.clear(input)
    await user.type(input, "4000")

    expect(screen.getByRole("alert")).toHaveTextContent(/0 and 3650/i)
    expect(screen.getByRole("button", { name: /^save$/i })).toBeDisabled()
  })

  it("lists recent merges, shows undone badge without Undo button, and triggers undo on reversible entries", async () => {
    vi.mocked(getRecentMerges)
      .mockResolvedValueOnce([
        makeMergeEntry({ id: 10, loser_name: "Alpha Dup", winner_name: "Alpha", can_undo: true }),
        makeMergeEntry({
          id: 9,
          loser_name: "Beta Dup",
          winner_name: "Beta",
          undone_at: "2026-12-29T12:00:00Z",
          can_undo: false,
        }),
      ])
      .mockResolvedValueOnce([
        makeMergeEntry({
          id: 10,
          loser_name: "Alpha Dup",
          winner_name: "Alpha",
          undone_at: "2026-12-30T11:00:00Z",
          can_undo: false,
        }),
      ])

    vi.mocked(undoLibraryMerge).mockResolvedValue({
      merge_id: 10,
      undone_at: "2026-12-30T11:00:00Z",
      restored: { id: 2, game: { id: 2, name: "Alpha Dup" } } as never,
      winner: { id: 1, game: { id: 1, name: "Alpha" } } as never,
    })

    render(<MergeHistorySettingsCard profile={makeProfile()} onSaved={vi.fn()} />)

    await waitFor(() => {
      expect(screen.getByText(/Alpha Dup/)).toBeInTheDocument()
      expect(screen.getByText(/Beta Dup/)).toBeInTheDocument()
    })
    expect(screen.getByText("Undone")).toBeInTheDocument()

    const undoButtons = screen.getAllByRole("button", { name: /^undo$/i })
    expect(undoButtons).toHaveLength(1)

    await userEvent.setup().click(undoButtons[0])

    await waitFor(() => {
      expect(undoLibraryMerge).toHaveBeenCalledWith(10)
      expect(toast.success).toHaveBeenCalledWith(expect.stringMatching(/restored/i))
    })
  })

  it("shows error toast when undo returns a 409 conflict", async () => {
    vi.mocked(getRecentMerges).mockResolvedValue([
      makeMergeEntry({ id: 11, loser_name: "Conflict Dup", winner_name: "Conflict Win", can_undo: true }),
    ])
    vi.mocked(undoLibraryMerge).mockRejectedValue(
      new ApiError(409, 'API error 409: {"detail":{"code":"unique_conflict","message":"ID is in use"}}'),
    )

    render(<MergeHistorySettingsCard profile={makeProfile()} onSaved={vi.fn()} />)
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /^undo$/i })).toBeInTheDocument()
    })

    await userEvent.setup().click(screen.getByRole("button", { name: /^undo$/i }))

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith("ID is in use")
    })
  })

  it("shows error state with Retry instead of empty state when loading recent merges fails", async () => {
    vi.mocked(getRecentMerges)
      .mockRejectedValueOnce(new Error("Network failure"))
      .mockResolvedValueOnce([])

    render(<MergeHistorySettingsCard profile={makeProfile()} onSaved={vi.fn()} />)

    const alert = await screen.findByRole("alert")
    expect(alert).toHaveTextContent(/could not load recent merges/i)
    expect(screen.queryByText(/no recent merges recorded yet/i)).not.toBeInTheDocument()

    await userEvent.setup().click(screen.getByRole("button", { name: /^retry$/i }))

    await waitFor(() => {
      expect(getRecentMerges).toHaveBeenCalledTimes(2)
      expect(screen.getByText(/no recent merges recorded yet/i)).toBeInTheDocument()
    })
  })
})
