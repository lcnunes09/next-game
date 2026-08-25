/**
 * Unit tests for components/ContinuePlayingCard.tsx
 *
 * Covers rendering of name, playtime, last-played text, and taste-fit score
 * for a stale "playing" game resurfaced by the Continue Playing tab.
 */
import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { ContinuePlayingCard } from "@/components/ContinuePlayingCard"
import { makeContinuePlayingItem, makeGame } from "../../fixtures/factories"

describe("ContinuePlayingCard", () => {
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

  it("falls back to the placeholder icon when there's no header image", () => {
    render(
      <ContinuePlayingCard
        item={makeContinuePlayingItem({ header_image: null, game: makeGame({ header_image: null }) })}
      />
    )
    expect(screen.getByText("🎮")).toBeInTheDocument()
  })

  it("renders the full nudge sentence with no missing spaces", () => {
    render(
      <ContinuePlayingCard
        item={makeContinuePlayingItem({ playtime_minutes: 300, days_since_played: 730 })}
      />
    )
    expect(
      screen.getByText(
        "You've put in 5h, 2 years since you last played. Still matches what you're into — maybe it's worth picking back up?"
      )
    ).toBeInTheDocument()
  })
})
