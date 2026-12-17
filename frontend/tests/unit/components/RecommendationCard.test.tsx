/**
 * Comprehensive unit tests for components/RecommendationCard.tsx
 *
 * Covers:
 * - Basic rendering (name, score, image, metadata)
 * - Feedback functionality (like/dislike with persistence)
 * - Explanation loading and display
 * - Wishlist integration
 * - Game detail modal
 * - Dismiss functionality
 * - Diversity badges
 * - Accessibility
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { RecommendationCard } from "@/components/RecommendationCard"
import type { Recommendation, RecommendationFeedback } from "@/types"
import { makeRecommendation } from "../../fixtures/factories"

// API mocks - only mock what's not in global setup
const mockGetExplanation = vi.fn()
const mockGiveFeedback = vi.fn()
const mockRemoveFeedback = vi.fn()
const mockAddToWishlist = vi.fn()
const mockRemoveFromWishlist = vi.fn()
const mockLogRecommendationInteracted = vi.fn()

vi.mock("@/lib/tracking", () => ({
  useViewportTracking: () => ({ elementRef: { current: null }, hasBeenViewed: false }),
  logRecommendationInteracted: (...args: unknown[]) => mockLogRecommendationInteracted(...args),
}))

vi.mock("@/lib/api", () => ({
  getExplanation: (...args: unknown[]) => mockGetExplanation(...args),
  giveFeedback: (...args: unknown[]) => mockGiveFeedback(...args),
  removeFeedback: (...args: unknown[]) => mockRemoveFeedback(...args),
  addToWishlist: (...args: unknown[]) => mockAddToWishlist(...args),
  removeFromWishlist: (...args: unknown[]) => mockRemoveFromWishlist(...args),
}))

vi.mock("@/components/GameDetailModal", () => ({
  GameDetailModal: ({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) => (
    open ? <div data-testid="game-detail-modal" onClick={() => onOpenChange(false)}>Game Detail Modal</div> : null
  ),
}))

vi.mock("@/components/ui/progress", () => ({
  Progress: ({ value }: { value: number }) => <div data-testid="progress" data-value={value}>Progress: {value}%</div>,
}))

function makeRec(overrides: Partial<Recommendation> = {}): Recommendation {
  return makeRecommendation({
    name: "Hollow Knight",
    score: 0.87,
    content_score: 0.87,
    diversity_score: null,
    explanation_text: null,
    generated_at: "2026-01-01T00:00:00Z",
    game: {
      id: 1,
      steam_appid: 570,
      igdb_id: 12345,
      name: "Hollow Knight",
      header_image: "https://cdn.akamai.steamstatic.com/steam/apps/570/header.jpg",
      capsule_image: null,
      igdb_cover_url: null,
      igdb_artwork_url: null,
      igdb_artwork_width: null,
      igdb_artwork_height: null,
      description: "A challenging 2D action-adventure",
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
      steam_tags: null,
    },
    ...overrides,
  })
}

const mockFeedback: RecommendationFeedback = {
  id: 1,
  user_id: 1,
  game_id: 1,
  recommendation_id: null,
  feedback_type: "like",
  model_version: null,
  rank_position: null,
  created_at: "2024-03-15T10:00:00Z",
  removed_at: null,
}

describe("RecommendationCard", () => {
  const user = userEvent.setup()

  beforeEach(() => {
    vi.clearAllMocks()
    mockGetExplanation.mockResolvedValue({ explanation: "This game matches your preferences.", steam_appid: 570 })
    mockGiveFeedback.mockResolvedValue(mockFeedback)
    mockRemoveFeedback.mockResolvedValue({ status: "removed" })
    mockAddToWishlist.mockResolvedValue({ status: "added", game_id: 1 })
    mockRemoveFromWishlist.mockResolvedValue({ status: "removed", game_id: 1 })
  })

  afterEach(() => {
    vi.clearAllMocks()
  })

  it("renders game name", () => {
    render(<RecommendationCard rec={makeRec()} />)
    expect(screen.getAllByText("Hollow Knight").length).toBeGreaterThan(0)
  })

  it("shows match percentage from score", () => {
    render(<RecommendationCard rec={makeRec({ score: 0.87 })} />)
    expect(screen.getByText("87%")).toBeInTheDocument()
  })

  it("shows HLTB main story time", () => {
    render(<RecommendationCard rec={makeRec()} />)
    expect(screen.getByText(/26\.0h/)).toBeInTheDocument()
  })

  it("shows HLTB extra time", () => {
    render(<RecommendationCard rec={makeRec()} />)
    expect(screen.getByText(/40\.0h/)).toBeInTheDocument()
  })

  it("shows HLTB completionist time", () => {
    render(<RecommendationCard rec={makeRec()} />)
    expect(screen.getByText(/55\.0h/)).toBeInTheDocument()
  })

  it("shows IGDB rating", () => {
    render(<RecommendationCard rec={makeRec()} />)
    // Component renders Math.round(igdb_rating) — just "90", not "90/100"
    expect(screen.getByText("90")).toBeInTheDocument()
  })

  it("shows genres", () => {
    render(<RecommendationCard rec={makeRec()} />)
    expect(screen.getByText("Platform")).toBeInTheDocument()
    expect(screen.getByText("Adventure")).toBeInTheDocument()
  })

  it("renders a badge for each owned platform", () => {
    render(<RecommendationCard rec={makeRec({ platforms: ["steam", "xbox"] })} />)
    expect(screen.getByRole("img", { name: "Steam" })).toBeInTheDocument()
    expect(screen.getByRole("img", { name: "Xbox" })).toBeInTheDocument()
  })

  it("renders no platform badges when platforms is empty", () => {
    render(<RecommendationCard rec={makeRec({ platforms: [] })} />)
    expect(screen.queryByRole("img", { name: "Steam" })).not.toBeInTheDocument()
  })

  it("renders a subscription badge when also available via Game Pass", () => {
    render(<RecommendationCard rec={makeRec({ subscription_sources: ["gamepass_console"] })} />)
    expect(screen.getByText("Game Pass")).toBeInTheDocument()
  })

  it("dedupes Game Pass tiers to a single badge", () => {
    render(<RecommendationCard rec={makeRec({ subscription_sources: ["gamepass_console", "gamepass_pc"] })} />)
    expect(screen.getAllByText("Game Pass")).toHaveLength(1)
  })

  it("renders Why you'd like this button", () => {
    render(<RecommendationCard rec={makeRec()} />)
    expect(screen.getByText(/Why you'd like this/i)).toBeInTheDocument()
  })

  it("shows pre-loaded explanation text after expanding", async () => {
    const rec = makeRec({ explanation_text: "This game matches your taste." })
    render(<RecommendationCard rec={rec} />)
    // Explanation panel starts collapsed; clicking the button expands it
    // When explanation_text is already set, the toggle just flips expanded state
    await user.click(screen.getByText(/Why you'd like this/i))
    expect(screen.getByText(/This game matches your taste/)).toBeInTheDocument()
  })

  it("fetches explanation when Why button clicked", async () => {
    mockGetExplanation.mockResolvedValue({
      explanation: "You'd enjoy this because of the challenging gameplay.",
      steam_appid: 570,
    })

    render(<RecommendationCard rec={makeRec()} />)
    await user.click(screen.getByText(/Why you'd like this/i))

    await waitFor(() => {
      expect(screen.getByText(/challenging gameplay/)).toBeInTheDocument()
    })
  })

  it("shows loading indicator during explanation fetch", async () => {
    mockGetExplanation.mockImplementation(() => new Promise(() => {
      // Never resolves - keeps loading state active
    }))

    render(<RecommendationCard rec={makeRec()} />)
    await user.click(screen.getByText(/Why you'd like this/i))

    // During fetch, some loading indicator should appear
    await waitFor(() => {
      expect(document.querySelector("[class*='animate']")).toBeTruthy()
    })
  })

  it("shows fallback error message when explanation fetch fails", async () => {
    mockGetExplanation.mockRejectedValue(new Error("Network error"))

    render(<RecommendationCard rec={makeRec()} />)
    await user.click(screen.getByText(/Why you'd like this/i))

    await waitFor(() => {
      expect(screen.getByText(/Unable to generate explanation/i)).toBeInTheDocument()
    })
  })

  it("Regenerate button appears after explanation is loaded", async () => {
    mockGetExplanation.mockResolvedValue({
      explanation: "Great pick.",
      steam_appid: 570,
    })

    render(<RecommendationCard rec={makeRec()} />)
    await user.click(screen.getByText(/Why you'd like this/i))

    await waitFor(() => {
      expect(screen.getByText("Regenerate")).toBeInTheDocument()
    })
  })

  it("clicking Regenerate calls getExplanation with forceRefresh=true", async () => {
    mockGetExplanation.mockResolvedValue({
      explanation: "Original.",
      steam_appid: 570,
    })

    render(<RecommendationCard rec={makeRec()} />)
    await user.click(screen.getByText(/Why you'd like this/i))

    await waitFor(() => screen.getByText("Regenerate"))
    mockGetExplanation.mockResolvedValue({
      explanation: "Refreshed explanation.",
      steam_appid: 570,
    })

    await user.click(screen.getByText("Regenerate"))

    await waitFor(() => {
      expect(mockGetExplanation).toHaveBeenLastCalledWith(1, true)
    })
  })

  it("shows 'Basic' badge when using_learned_ranker is false", () => {
    render(
      <RecommendationCard
        rec={makeRec({ using_learned_ranker: false, learned_score: null })}
      />
    )
    expect(screen.getByText("Basic")).toBeInTheDocument()
  })

  it("shows 'Basic' badge when using_learned_ranker is null", () => {
    render(
      <RecommendationCard
        rec={makeRec({ using_learned_ranker: null, learned_score: null })}
      />
    )
    expect(screen.getByText("Basic")).toBeInTheDocument()
  })

  it("does not show 'Basic' badge when using_learned_ranker is true", () => {
    render(
      <RecommendationCard
        rec={makeRec({ using_learned_ranker: true, learned_score: 0.75 })}
      />
    )
    expect(screen.queryByText("Basic")).not.toBeInTheDocument()
  })

  it("shows placeholder cover when no image source is available at all", () => {
    const g = makeRec().game!
    render(
      <RecommendationCard
        rec={makeRec({
          steam_appid: null, header_image: null,
          game: { ...g, steam_appid: null, header_image: null, igdb_cover_url: null, igdb_artwork_url: null },
        })}
      />
    )
    expect(screen.getByText("🎮")).toBeInTheDocument()
  })

  it("falls back title to Game {game_id} when name and game are absent", () => {
    // game_id, not steam_appid — a Xbox/PSN recommendation has no Steam
    // appid at all, so game_id is the only identifier guaranteed present.
    render(
      <RecommendationCard
        rec={makeRec({
          name: null,
          game: null,
        })}
      />
    )
    expect(screen.getByRole("heading", { level: 3, name: "Game 1" })).toBeInTheDocument()
  })

  it("hides the Steam link when the recommendation has no Steam appid", () => {
    render(
      <RecommendationCard
        rec={makeRec({
          steam_appid: null,
          game: null,
        })}
      />
    )
    expect(screen.queryByRole("link", { name: /view .* on steam/i })).not.toBeInTheDocument()
  })

  it("renders strength row and factor breakdown in tooltip", async () => {
    render(
      <RecommendationCard
        rec={makeRec({
          strength_score: 72,
          strength_factors: { "Genre overlap": "+2", "Critique signal": "-1" },
        })}
      />
    )
    // No progress bar for Strength — deliberately less prominent than Taste
    // fit, which is the only score that actually drives ranking.
    expect(screen.getByText("Strength 72%")).toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: "About strength score" }))

    expect(await screen.findByText("Contributing factors:")).toBeInTheDocument()
    expect(screen.getByText("Genre overlap:")).toBeInTheDocument()
    expect(screen.getByText("+2")).toBeInTheDocument()
    expect(screen.getByText("Critique signal:")).toBeInTheDocument()
    expect(screen.getByText("-1")).toBeInTheDocument()
  })

  it("discloses that Strength does not affect ranking", async () => {
    render(<RecommendationCard rec={makeRec({ strength_score: 72 })} />)

    await user.click(screen.getByRole("button", { name: "About strength score" }))

    expect(await screen.findByText(/does not affect ranking or order/i)).toBeInTheDocument()
  })

  describe("Feedback - Like/Dislike", () => {
    it("renders like and dislike buttons with accessible state", () => {
      render(<RecommendationCard rec={makeRec()} />)
      const likeButton = screen.getByRole("button", { name: "Like" })
      const dislikeButton = screen.getByRole("button", { name: "Dislike" })
      expect(likeButton).toHaveAttribute("aria-pressed", "false")
      expect(dislikeButton).toHaveAttribute("aria-pressed", "false")
    })

    it("shows like button as pressed when initialFeedback is like", () => {
      render(<RecommendationCard rec={makeRec()} initialFeedback={mockFeedback} />)
      const likeButton = screen.getByRole("button", { name: "Like" })
      expect(likeButton).toHaveAttribute("aria-pressed", "true")
    })

    it("calls giveFeedback when like button is clicked", async () => {
      render(<RecommendationCard rec={makeRec()} index={0} />)
      
      const likeButton = screen.getByRole("button", { name: "Like" })
      await user.click(likeButton)
      
      await waitFor(() => {
        expect(mockGiveFeedback).toHaveBeenCalledWith(1, "like", 1, 0)
      })
      expect(likeButton).toHaveAttribute("aria-pressed", "true")
    })

    it("calls removeFeedback when like button is clicked again", async () => {
      render(<RecommendationCard rec={makeRec()} initialFeedback={mockFeedback} />)
      
      const likeButton = screen.getByRole("button", { name: "Like" })
      await user.click(likeButton)
      
      await waitFor(() => {
        expect(mockRemoveFeedback).toHaveBeenCalledWith(1)
      })
      expect(likeButton).toHaveAttribute("aria-pressed", "false")
    })

    it("removes dislike when like is clicked", async () => {
      const dislikeFeedback = { ...mockFeedback, feedback_type: "dislike" as const }
      render(<RecommendationCard rec={makeRec()} initialFeedback={dislikeFeedback} />)
      
      const likeButton = screen.getByRole("button", { name: "Like" })
      const dislikeButton = screen.getByRole("button", { name: "Dislike" })
      
      await user.click(likeButton)
      
      await waitFor(() => {
        expect(likeButton).toHaveAttribute("aria-pressed", "true")
        expect(dislikeButton).toHaveAttribute("aria-pressed", "false")
      })
    })

    it("calls giveFeedback when dislike button is clicked", async () => {
      render(<RecommendationCard rec={makeRec()} index={0} />)
      
      const dislikeButton = screen.getByRole("button", { name: "Dislike" })
      await user.click(dislikeButton)
      
      await waitFor(() => {
        expect(mockGiveFeedback).toHaveBeenCalledWith(1, "dislike", 1, 0)
      })
      expect(dislikeButton).toHaveAttribute("aria-pressed", "true")
    })

    it("calls onDismiss when dislike button is clicked, backing the card out like a dismiss", async () => {
      const onDismiss = vi.fn()
      render(<RecommendationCard rec={makeRec()} index={0} onDismiss={onDismiss} />)

      const dislikeButton = screen.getByRole("button", { name: "Dislike" })
      await user.click(dislikeButton)

      await waitFor(() => {
        expect(onDismiss).toHaveBeenCalledWith(1)
      })
    })

    it("does not call onDismiss when like button is clicked", async () => {
      const onDismiss = vi.fn()
      render(<RecommendationCard rec={makeRec()} onDismiss={onDismiss} />)

      const likeButton = screen.getByRole("button", { name: "Like" })
      await user.click(likeButton)

      await waitFor(() => {
        expect(likeButton).toHaveAttribute("aria-pressed", "true")
      })
      expect(onDismiss).not.toHaveBeenCalled()
    })

    it("handles feedback API error gracefully", async () => {
      mockGiveFeedback.mockRejectedValueOnce(new Error("API Error"))
      
      render(<RecommendationCard rec={makeRec()} />)
      
      const likeButton = screen.getByRole("button", { name: "Like" })
      await user.click(likeButton)
      
      await waitFor(() => {
        expect(likeButton).toHaveAttribute("aria-pressed", "false")
      })
    })
  })

  describe("Wishlist Integration", () => {
    it("renders wishlist button", () => {
      render(<RecommendationCard rec={makeRec()} />)
      expect(screen.getByRole("button", { name: "Wishlist" })).toBeInTheDocument()
    })

    it("hides wishlist button when fromLibrary is true", () => {
      render(<RecommendationCard rec={makeRec()} fromLibrary={true} />)
      expect(screen.queryByRole("button", { name: "Wishlist" })).not.toBeInTheDocument()
    })

    it("calls addToWishlist when wishlist button is clicked", async () => {
      render(<RecommendationCard rec={makeRec()} />)
      
      const wishlistBtn = screen.getByRole("button", { name: "Wishlist" })
      await user.click(wishlistBtn)
      
      await waitFor(() => {
        expect(mockAddToWishlist).toHaveBeenCalledWith(1)
      })
    })

    it("calls removeFromWishlist when wishlist button is clicked twice", async () => {
      render(<RecommendationCard rec={makeRec()} />)
      
      const wishlistBtn = screen.getByRole("button", { name: "Wishlist" })
      
      // First click - add to wishlist
      await user.click(wishlistBtn)
      await waitFor(() => {
        expect(mockAddToWishlist).toHaveBeenCalledWith(1)
      })
      
      // Second click - remove from wishlist
      await user.click(wishlistBtn)
      await waitFor(() => {
        expect(mockRemoveFromWishlist).toHaveBeenCalledWith(1)
      })
    })
  })

  describe("Game Detail Modal", () => {
    it("opens game detail modal when More Details button is clicked", async () => {
      render(<RecommendationCard rec={makeRec()} />)
      
      const moreDetailsButtons = screen.getAllByRole("button", { name: /more details/i })
      await user.click(moreDetailsButtons[0])
      
      await waitFor(() => {
        expect(screen.getByTestId("game-detail-modal")).toBeInTheDocument()
      })
    })

    it("closes game detail modal when close is triggered", async () => {
      render(<RecommendationCard rec={makeRec()} />)
      
      const moreDetailsButtons = screen.getAllByRole("button", { name: /more details/i })
      await user.click(moreDetailsButtons[0])
      
      await waitFor(() => {
        expect(screen.getByTestId("game-detail-modal")).toBeInTheDocument()
      })
      
      const modal = screen.getByTestId("game-detail-modal")
      await user.click(modal)
      
      await waitFor(() => {
        expect(screen.queryByTestId("game-detail-modal")).not.toBeInTheDocument()
      })
    })
  })

  describe("Interaction Tracking", () => {
    it("logs a click interaction when More Details is clicked, given a delivered_id", async () => {
      render(<RecommendationCard rec={makeRec({ delivered_id: 42 })} />)

      const moreDetailsButtons = screen.getAllByRole("button", { name: /more details/i })
      await user.click(moreDetailsButtons[0])

      expect(mockLogRecommendationInteracted).toHaveBeenCalledWith(42, "click")
    })

    it("does not log a click interaction without a delivered_id", async () => {
      render(<RecommendationCard rec={makeRec({ delivered_id: null })} />)

      const moreDetailsButtons = screen.getAllByRole("button", { name: /more details/i })
      await user.click(moreDetailsButtons[0])

      expect(mockLogRecommendationInteracted).not.toHaveBeenCalled()
    })

    it("logs a save interaction when the wishlist button adds the game, given a delivered_id", async () => {
      render(<RecommendationCard rec={makeRec({ delivered_id: 42 })} />)

      const wishlistBtn = screen.getByRole("button", { name: "Wishlist" })
      await user.click(wishlistBtn)

      await waitFor(() => {
        expect(mockAddToWishlist).toHaveBeenCalledWith(1)
      })
      expect(mockLogRecommendationInteracted).toHaveBeenCalledWith(42, "save")
    })

    it("does not log a save interaction when removing from the wishlist", async () => {
      render(<RecommendationCard rec={makeRec({ delivered_id: 42 })} />)

      const wishlistBtn = screen.getByRole("button", { name: "Wishlist" })
      await user.click(wishlistBtn)
      await waitFor(() => expect(mockAddToWishlist).toHaveBeenCalledWith(1))
      mockLogRecommendationInteracted.mockClear()

      await user.click(wishlistBtn)
      await waitFor(() => expect(mockRemoveFromWishlist).toHaveBeenCalledWith(1))
      expect(mockLogRecommendationInteracted).not.toHaveBeenCalled()
    })
  })

  describe("Dismiss Functionality", () => {
    it("calls onDismiss when dismiss button is clicked", async () => {
      const onDismiss = vi.fn()
      render(<RecommendationCard rec={makeRec()} onDismiss={onDismiss} />)
      
      const dismissButton = screen.getByRole("button", { name: /dismiss/i })
      await user.click(dismissButton)
      
      expect(onDismiss).toHaveBeenCalledWith(1)
    })
  })

  describe("Diversity Badges", () => {
    it("displays diversity badge when present", () => {
      render(<RecommendationCard rec={makeRec({ diversity_badge: "Hidden gem", diversity_score: 0.92 })} />)
      expect(screen.getByText("92%")).toBeInTheDocument()
    })

    it("does not display diversity badge when not present", () => {
      const { container } = render(<RecommendationCard rec={makeRec()} />)
      // Should not have the diversity badge
      expect(container.querySelector('[class*="diversity"]')).not.toBeInTheDocument()
    })
  })

  describe("Accessibility", () => {
    it("has proper ARIA labels on feedback buttons", () => {
      render(<RecommendationCard rec={makeRec()} />)
      
      expect(screen.getByRole("button", { name: "Like" })).toHaveAttribute("aria-pressed")
      expect(screen.getByRole("button", { name: "Dislike" })).toHaveAttribute("aria-pressed")
    })

    it("maintains focus management when interacting with buttons", async () => {
      render(<RecommendationCard rec={makeRec()} />)
      
      const likeButton = screen.getByRole("button", { name: "Like" })
      await user.click(likeButton)
      
      expect(likeButton).toBeInTheDocument()
    })
  })
})

describe("RecommendationCard layout contract", () => {
  it("lets a long title truncate instead of widening the card (min-w-0 on the title column)", () => {
    const longName = "An Extraordinarily Long Game Title That Would Otherwise Push The Card Past The Viewport Edge"
    render(<RecommendationCard rec={makeRecommendation({ name: longName })} />)
    const heading = screen.getByRole("heading", { name: longName })
    expect(heading).toHaveClass("truncate")
    // The flex child wrapping the title must opt out of min-width:auto,
    // or `truncate` never engages and a long title can push the document
    // past the viewport (measured at 390px).
    expect(heading.parentElement).toHaveClass("min-w-0")
  })
})
