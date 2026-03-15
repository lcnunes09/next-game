/**
 * Unit tests for components/RecommendationCard.tsx
 *
 * Covers:
 * - Renders game name and match percentage
 * - Shows HLTB times (Story, Extra, 100%)
 * - Shows IGDB rating
 * - Shows genres
 * - "Why you'd like this" button triggers explanation load
 * - Loading state during explanation fetch
 * - Displays explanation text after load
 * - Regenerate button present after explanation loaded
 */
import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { RecommendationCard } from "@/components/RecommendationCard"
import type { Recommendation } from "@/types"

vi.mock("framer-motion", () => ({
  motion: {
    div: ({ children, ...props }: React.HTMLAttributes<HTMLDivElement>) => (
      <div {...props}>{children}</div>
    ),
  },
  AnimatePresence: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))

vi.mock("@/lib/api", () => ({
  getExplanation: vi.fn(),
}))

function makeRec(overrides: Partial<Recommendation> = {}): Recommendation {
  return {
    id: 1,
    steam_appid: 570,
    name: "Hollow Knight",
    header_image: null,
    score: 0.87,
    als_score: 0.0,
    content_score: 0.87,
    learned_score: null,
    using_learned_ranker: null,
    diversity_badge: null,
    diversity_score: null,
    explanation_text: null,
    generated_at: "2026-01-01T00:00:00Z",
    game: {
      id: 1,
      steam_appid: 570,
      igdb_id: null,
      name: "Hollow Knight",
      header_image: null,
      capsule_image: null,
      description: null,
      genres: ["Platform", "Adventure"],
      themes: ["Fantasy"],
      game_modes: ["Single player"],
      player_perspectives: [],
      developer: "Team Cherry",
      publisher: null,
      release_year: 2017,
      igdb_rating: 90.0,
      igdb_rating_count: 5000,
      igdb_aggregated_rating: 89.0,
      hltb_main: 26.0,
      hltb_extra: 40.0,
      hltb_completionist: 55.0,
      igdb_enriched_at: null,
      hltb_enriched_at: null,
    },
    ...overrides,
  }
}

describe("RecommendationCard", () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  it("renders game name", () => {
    render(<RecommendationCard rec={makeRec()} steamId="76561198000000001" />)
    expect(screen.getAllByText("Hollow Knight").length).toBeGreaterThan(0)
  })

  it("shows match percentage from score", () => {
    render(<RecommendationCard rec={makeRec({ score: 0.87 })} steamId="76561198000000001" />)
    expect(screen.getByText("87%")).toBeInTheDocument()
  })

  it("shows HLTB main story time", () => {
    render(<RecommendationCard rec={makeRec()} steamId="76561198000000001" />)
    expect(screen.getByText(/26\.0h/)).toBeInTheDocument()
  })

  it("shows HLTB extra time", () => {
    render(<RecommendationCard rec={makeRec()} steamId="76561198000000001" />)
    expect(screen.getByText(/40\.0h/)).toBeInTheDocument()
  })

  it("shows HLTB completionist time", () => {
    render(<RecommendationCard rec={makeRec()} steamId="76561198000000001" />)
    expect(screen.getByText(/55\.0h/)).toBeInTheDocument()
  })

  it("shows IGDB rating", () => {
    render(<RecommendationCard rec={makeRec()} steamId="76561198000000001" />)
    // Component renders Math.round(igdb_rating) — just "90", not "90/100"
    expect(screen.getByText("90")).toBeInTheDocument()
  })

  it("shows genres", () => {
    render(<RecommendationCard rec={makeRec()} steamId="76561198000000001" />)
    expect(screen.getByText("Platform")).toBeInTheDocument()
    expect(screen.getByText("Adventure")).toBeInTheDocument()
  })

  it("renders Why you'd like this button", () => {
    render(<RecommendationCard rec={makeRec()} steamId="76561198000000001" />)
    expect(screen.getByText(/Why you'd like this/i)).toBeInTheDocument()
  })

  it("shows pre-loaded explanation text after expanding", async () => {
    const rec = makeRec({ explanation_text: "This game matches your taste." })
    render(<RecommendationCard rec={rec} steamId="76561198000000001" />)
    // Explanation panel starts collapsed; clicking the button expands it
    // When explanation_text is already set, the toggle just flips expanded state
    await userEvent.click(screen.getByText(/Why you'd like this/i))
    expect(screen.getByText(/This game matches your taste/)).toBeInTheDocument()
  })

  it("fetches explanation when Why button clicked", async () => {
    const { getExplanation } = await import("@/lib/api")
    ;(getExplanation as ReturnType<typeof vi.fn>).mockResolvedValue({
      explanation: "You'd enjoy this because of the challenging gameplay.",
      steam_appid: 570,
    })

    render(<RecommendationCard rec={makeRec()} steamId="76561198000000001" />)
    await userEvent.click(screen.getByText(/Why you'd like this/i))

    await waitFor(() => {
      expect(screen.getByText(/challenging gameplay/)).toBeInTheDocument()
    })
  })

  it("shows loading indicator during explanation fetch", async () => {
    const { getExplanation } = await import("@/lib/api")
    ;(getExplanation as ReturnType<typeof vi.fn>).mockImplementation(
      () => new Promise<void>(() => {})
    )

    render(<RecommendationCard rec={makeRec()} steamId="76561198000000001" />)
    await userEvent.click(screen.getByText(/Why you'd like this/i))

    // During fetch, some loading indicator should appear
    expect(document.querySelector("[class*='animate']")).toBeTruthy()
  })

  it("shows fallback error message when explanation fetch fails", async () => {
    const { getExplanation } = await import("@/lib/api")
    ;(getExplanation as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("Network error"))

    render(<RecommendationCard rec={makeRec()} steamId="76561198000000001" />)
    await userEvent.click(screen.getByText(/Why you'd like this/i))

    await waitFor(() => {
      expect(screen.getByText(/Unable to generate explanation/i)).toBeInTheDocument()
    })
  })

  it("Regenerate button appears after explanation is loaded", async () => {
    const { getExplanation } = await import("@/lib/api")
    ;(getExplanation as ReturnType<typeof vi.fn>).mockResolvedValue({
      explanation: "Great pick.",
      steam_appid: 570,
    })

    render(<RecommendationCard rec={makeRec()} steamId="76561198000000001" />)
    await userEvent.click(screen.getByText(/Why you'd like this/i))

    await waitFor(() => {
      expect(screen.getByText("Regenerate")).toBeInTheDocument()
    })
  })

  it("clicking Regenerate calls getExplanation with forceRefresh=true", async () => {
    const { getExplanation } = await import("@/lib/api")
    ;(getExplanation as ReturnType<typeof vi.fn>).mockResolvedValue({
      explanation: "Original.",
      steam_appid: 570,
    })

    render(<RecommendationCard rec={makeRec()} steamId="76561198000000001" />)
    await userEvent.click(screen.getByText(/Why you'd like this/i))

    await waitFor(() => screen.getByText("Regenerate"))
    ;(getExplanation as ReturnType<typeof vi.fn>).mockResolvedValue({
      explanation: "Refreshed explanation.",
      steam_appid: 570,
    })

    await userEvent.click(screen.getByText("Regenerate"))

    await waitFor(() => {
      expect(getExplanation).toHaveBeenLastCalledWith("76561198000000001", 570, true)
    })
  })

  it("shows 'Basic' badge when using_learned_ranker is false", () => {
    render(
      <RecommendationCard
        rec={makeRec({ using_learned_ranker: false, learned_score: null })}
        steamId="76561198000000001"
      />
    )
    expect(screen.getByText("Basic")).toBeInTheDocument()
  })

  it("shows 'Basic' badge when using_learned_ranker is null", () => {
    render(
      <RecommendationCard
        rec={makeRec({ using_learned_ranker: null, learned_score: null })}
        steamId="76561198000000001"
      />
    )
    expect(screen.getByText("Basic")).toBeInTheDocument()
  })

  it("does not show 'Basic' badge when using_learned_ranker is true", () => {
    render(
      <RecommendationCard
        rec={makeRec({ using_learned_ranker: true, learned_score: 0.75 })}
        steamId="76561198000000001"
      />
    )
    expect(screen.queryByText("Basic")).not.toBeInTheDocument()
  })
})
