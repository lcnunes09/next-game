/**
 * Unit tests for components/ContinuePlayingCard.tsx
 *
 * Covers rendering of name/playtime/last-played/taste-fit, and the lazy
 * AI-nudge expand/fetch/regenerate flow (mirrors RecommendationCard's
 * "Why you'd like this" pattern).
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { ContinuePlayingCard } from "@/components/ContinuePlayingCard"
import { makeContinuePlayingItem, makeGame } from "../../fixtures/factories"

const mockGetContinuePlayingExplanation = vi.fn()
const mockUpdateUserGame = vi.fn()
const mockUseViewportTracking = vi.fn()
const mockLogRecommendationInteracted = vi.fn()

vi.mock("@/lib/api", () => ({
  getContinuePlayingExplanation: (...args: unknown[]) => mockGetContinuePlayingExplanation(...args),
  updateUserGame: (...args: unknown[]) => mockUpdateUserGame(...args),
}))

vi.mock("@/lib/tracking", () => ({
  useViewportTracking: (...args: unknown[]) => {
    mockUseViewportTracking(...args)
    return { elementRef: { current: null }, hasBeenViewed: false }
  },
  logRecommendationInteracted: (...args: unknown[]) => mockLogRecommendationInteracted(...args),
}))

vi.mock("@/components/ui/progress", () => ({
  Progress: ({ value }: { value: number }) => <div data-testid="progress" data-value={value}>Progress: {value}%</div>,
}))

describe("ContinuePlayingCard", () => {
  const user = userEvent.setup()

  beforeEach(() => {
    vi.clearAllMocks()
    mockGetContinuePlayingExplanation.mockResolvedValue({
      explanation: "You put real hours into this — still matches your taste.",
      game_id: 1,
    })
  })

  afterEach(() => {
    vi.clearAllMocks()
  })

  it("renders the game name", () => {
    render(<ContinuePlayingCard item={makeContinuePlayingItem({ name: "Clair Obscur: Expedition 33" })} />)
    expect(screen.getByText("Clair Obscur: Expedition 33")).toBeInTheDocument()
  })

  it("shows playtime and last-played text", () => {
    render(
      <ContinuePlayingCard
        item={makeContinuePlayingItem({ playtime_minutes: 125, days_since_played: 60 })}
      />
    )
    expect(screen.getByText(/2h 5m played/)).toBeInTheDocument()
    expect(screen.getByText(/Last played 2 months ago/)).toBeInTheDocument()
  })

  it("shows the taste-fit percentage", () => {
    render(<ContinuePlayingCard item={makeContinuePlayingItem({ taste_fit_score: 0.82 })} />)
    expect(screen.getByText("82%")).toBeInTheDocument()
  })

  it("renders a badge for each owned platform", () => {
    render(<ContinuePlayingCard item={makeContinuePlayingItem({ platforms: ["steam", "playstation"] })} />)
    expect(screen.getByRole("img", { name: "Steam" })).toBeInTheDocument()
    expect(screen.getByRole("img", { name: "PlayStation" })).toBeInTheDocument()
  })

  it("renders a subscription badge when also available via PS Plus", () => {
    render(<ContinuePlayingCard item={makeContinuePlayingItem({ subscription_sources: ["ps_plus"] })} />)
    expect(screen.getByText("PS Plus")).toBeInTheDocument()
  })

  it("falls back to the placeholder icon when there's no image source at all", () => {
    render(
      <ContinuePlayingCard
        item={makeContinuePlayingItem({
          steam_appid: null, header_image: null,
          game: makeGame({ steam_appid: null, header_image: null, igdb_cover_url: null, igdb_artwork_url: null }),
        })}
      />
    )
    expect(screen.getByText("🎮")).toBeInTheDocument()
  })

  it("renders a 'Why pick this back up' toggle", () => {
    render(<ContinuePlayingCard item={makeContinuePlayingItem()} />)
    expect(screen.getByText(/Why pick this back up/i)).toBeInTheDocument()
  })

  it("fetches and shows the AI nudge when the toggle is clicked", async () => {
    mockGetContinuePlayingExplanation.mockResolvedValue({
      explanation: "You logged real hours here before life got in the way.",
      game_id: 1,
    })

    render(<ContinuePlayingCard item={makeContinuePlayingItem()} />)
    await user.click(screen.getByText(/Why pick this back up/i))

    await waitFor(() => {
      expect(screen.getByText(/life got in the way/)).toBeInTheDocument()
    })
    expect(mockGetContinuePlayingExplanation).toHaveBeenCalledWith(1, false)
  })

  it("shows a loading indicator during the fetch", async () => {
    mockGetContinuePlayingExplanation.mockImplementation(() => new Promise(() => {}))

    render(<ContinuePlayingCard item={makeContinuePlayingItem()} />)
    await user.click(screen.getByText(/Why pick this back up/i))

    await waitFor(() => {
      expect(screen.getByText(/Generating personalised nudge/i)).toBeInTheDocument()
    })
  })

  it("shows a fallback message when the fetch fails", async () => {
    mockGetContinuePlayingExplanation.mockRejectedValue(new Error("Network error"))

    render(<ContinuePlayingCard item={makeContinuePlayingItem()} />)
    await user.click(screen.getByText(/Why pick this back up/i))

    await waitFor(() => {
      expect(screen.getByText(/Unable to generate a nudge/i)).toBeInTheDocument()
    })
  })

  // ── Completion signal (the same fact the AI nudge is grounded in) ──────

  it("shows achievement progress when completion_kind is achievements", () => {
    render(
      <ContinuePlayingCard
        item={makeContinuePlayingItem({
          completion_kind: "achievements",
          achievement_unlocked: 45,
          achievement_count: 55,
          completion_percent: 81,
        })}
      />
    )
    expect(screen.getByText("Progress")).toBeInTheDocument()
    expect(screen.getByText("45/55 (81%)")).toBeInTheDocument()
  })

  it("shows story progress (HLTB-based) when completion_kind is hltb", () => {
    render(
      <ContinuePlayingCard
        item={makeContinuePlayingItem({
          completion_kind: "hltb",
          hltb_progress_ratio: 0.03,
          playtime_minutes: 30,
          game: makeGame({ hltb_main: 15 }),
        })}
      />
    )
    expect(screen.getByText("Story progress")).toBeInTheDocument()
    expect(screen.getByText("30m of ~15.0h main story")).toBeInTheDocument()
  })

  it("shows no progress row at all when completion_kind is unknown", () => {
    render(<ContinuePlayingCard item={makeContinuePlayingItem({ completion_kind: "unknown" })} />)
    expect(screen.queryByText("Progress")).not.toBeInTheDocument()
    expect(screen.queryByText("Story progress")).not.toBeInTheDocument()
  })

  it("does not render the hltb row without a real hltb_main on the game", () => {
    render(
      <ContinuePlayingCard
        item={makeContinuePlayingItem({
          completion_kind: "hltb",
          hltb_progress_ratio: 0.03,
          game: makeGame({ hltb_main: null }),
        })}
      />
    )
    expect(screen.queryByText("Story progress")).not.toBeInTheDocument()
  })

  it("shows a Paused pill when the game was deliberately set aside", () => {
    render(<ContinuePlayingCard item={makeContinuePlayingItem({ status: "paused" })} />)
    expect(screen.getByText("Paused")).toBeInTheDocument()
  })

  it("shows no Paused pill for a game still marked playing", () => {
    render(<ContinuePlayingCard item={makeContinuePlayingItem({ status: "playing" })} />)
    expect(screen.queryByText("Paused")).not.toBeInTheDocument()
  })

  // ── See specs/enhanced-recommendations.md Phase 7 Round 3: reason
  // chips, "Barely started", viewport tracking ──────────────────────────

  it("renders the computed reason chips", () => {
    render(
      <ContinuePlayingCard
        item={makeContinuePlayingItem({
          reason_chips: ["Like Hades II: Fantasy + Platform", "84/100", "~4h story"],
        })}
      />
    )
    expect(screen.getByText("Like Hades II: Fantasy + Platform")).toBeInTheDocument()
    expect(screen.getByText("84/100")).toBeInTheDocument()
    expect(screen.getByText("~4h story")).toBeInTheDocument()
  })

  it("renders no chip row at all when there are no reasons", () => {
    render(<ContinuePlayingCard item={makeContinuePlayingItem({ reason_chips: [] })} />)
    expect(screen.queryByTestId("reason-chips")).not.toBeInTheDocument()
  })

  it("labels a barely-started game", () => {
    render(<ContinuePlayingCard item={makeContinuePlayingItem({ barely_started: true, reason_chips: [] })} />)
    expect(screen.getByText("Barely started")).toBeInTheDocument()
  })

  it("does not label an in-progress game as barely started", () => {
    render(<ContinuePlayingCard item={makeContinuePlayingItem({ barely_started: false, reason_chips: ["88/100"] })} />)
    expect(screen.queryByText("Barely started")).not.toBeInTheDocument()
  })

  it("tracks viewport visibility against the lane's delivered_id", () => {
    render(<ContinuePlayingCard item={makeContinuePlayingItem({ delivered_id: 4242 })} />)
    expect(mockUseViewportTracking).toHaveBeenCalledWith(4242)
  })

  it("logs a click interaction when the nudge is opened", async () => {
    render(<ContinuePlayingCard item={makeContinuePlayingItem({ delivered_id: 4242 })} />)
    await user.click(screen.getByText(/Why pick this back up/i))
    expect(mockLogRecommendationInteracted).toHaveBeenCalledWith(4242, "click")
  })

  it("logs no interaction without a delivered_id", async () => {
    render(<ContinuePlayingCard item={makeContinuePlayingItem({ delivered_id: null })} />)
    await user.click(screen.getByText(/Why pick this back up/i))
    expect(mockLogRecommendationInteracted).not.toHaveBeenCalled()
  })

  // ── "Finished it? Mark as played" ─────────────────────────────────────

  it("marks the game as played (locked) and tells the lane it's finished", async () => {
    mockUpdateUserGame.mockResolvedValue({})
    const onFinished = vi.fn()
    render(<ContinuePlayingCard item={makeContinuePlayingItem({ game_id: 42 })} onFinished={onFinished} />)
    await user.click(screen.getByText("Finished it? Mark as played"))
    await waitFor(() => expect(onFinished).toHaveBeenCalledWith(42))
    expect(mockUpdateUserGame).toHaveBeenCalledWith(42, { status: "played", status_locked: true })
  })

  it("keeps the card when marking as played fails", async () => {
    mockUpdateUserGame.mockRejectedValue(new Error("nope"))
    const onFinished = vi.fn()
    render(<ContinuePlayingCard item={makeContinuePlayingItem({ game_id: 42 })} onFinished={onFinished} />)
    await user.click(screen.getByText("Finished it? Mark as played"))
    await waitFor(() => expect(mockUpdateUserGame).toHaveBeenCalled())
    expect(onFinished).not.toHaveBeenCalled()
    expect(screen.getByText("Finished it? Mark as played")).toBeInTheDocument()
  })

  it("clicking Regenerate re-fetches with forceRefresh=true", async () => {
    render(<ContinuePlayingCard item={makeContinuePlayingItem()} />)
    await user.click(screen.getByText(/Why pick this back up/i))
    await waitFor(() => screen.getByText("Regenerate"))

    mockGetContinuePlayingExplanation.mockResolvedValue({
      explanation: "Refreshed nudge.",
      game_id: 1,
    })
    await user.click(screen.getByText("Regenerate"))

    await waitFor(() => {
      expect(screen.getByText("Refreshed nudge.")).toBeInTheDocument()
    })
    expect(mockGetContinuePlayingExplanation).toHaveBeenLastCalledWith(1, true)
  })
})
