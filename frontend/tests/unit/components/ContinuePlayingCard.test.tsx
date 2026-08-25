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

vi.mock("@/lib/api", () => ({
  getContinuePlayingExplanation: (...args: unknown[]) => mockGetContinuePlayingExplanation(...args),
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
    expect(screen.getByText("Steam")).toBeInTheDocument()
    expect(screen.getByText("PS")).toBeInTheDocument()
  })

  it("renders a subscription badge when also available via PS Plus", () => {
    render(<ContinuePlayingCard item={makeContinuePlayingItem({ subscription_sources: ["ps_plus"] })} />)
    expect(screen.getByText("PS Plus")).toBeInTheDocument()
  })

  it("falls back to the placeholder icon when there's no header image", () => {
    render(
      <ContinuePlayingCard
        item={makeContinuePlayingItem({ header_image: null, game: makeGame({ header_image: null }) })}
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
