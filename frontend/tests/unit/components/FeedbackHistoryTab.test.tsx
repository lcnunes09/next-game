/**
 * Unit tests for FeedbackHistoryTab component
 */
import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import React from "react"
import FeedbackHistoryTab from "@/components/FeedbackHistoryTab"
import type { RecommendationFeedback } from "@/types"

// next/image is mocked globally in vitest.setup.ts — this file used to
// shadow it with a version that forwarded every prop (including Next-only
// booleans like `unoptimized`/`fill`/`priority`) straight onto the native
// <img>, which is what produced "Received `true` for a non-boolean
// attribute `unoptimized`" in this file's test output.

vi.mock("sonner", () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}))

const mockGetFeedbackHistory = vi.fn()
const mockRemoveFeedback = vi.fn()
const mockGetFeedbackStats = vi.fn()
const mockGetRatingsSummary = vi.fn()
const mockGetRatedReviewedGames = vi.fn()

vi.mock("@/lib/api", () => ({
  getFeedbackHistory: (...args: unknown[]) => mockGetFeedbackHistory(...args),
  removeFeedback: (...args: unknown[]) => mockRemoveFeedback(...args),
  getFeedbackStats: (...args: unknown[]) => mockGetFeedbackStats(...args),
  getRatingsSummary: (...args: unknown[]) => mockGetRatingsSummary(...args),
  getRatedReviewedGames: (...args: unknown[]) => mockGetRatedReviewedGames(...args),
}))

vi.mock("@/components/ui/button", () => ({
  Button: ({ children, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement>) => <button {...props}>{children}</button>,
}))

vi.mock("@/components/ui/skeleton", () => ({
  Skeleton: ({ className }: { className?: string }) => <div data-testid="skeleton" className={className}>Loading...</div>,
}))

const mockFeedbacks: RecommendationFeedback[] = [
  {
    id: 1,
    user_id: 1,
    game_id: 10,
    recommendation_id: null,
    feedback_type: "like",
    model_version: null,
    rank_position: null,
    created_at: "2024-03-15T10:00:00Z",
    removed_at: null,
    game: {
      id: 10,
      steam_appid: 1234,
      igdb_id: null,
      name: "Game 1",
      header_image: "https://example.com/game1.jpg",
      capsule_image: null,
      igdb_cover_url: null,
      igdb_artwork_url: null,
      igdb_artwork_width: null,
      igdb_artwork_height: null,
      description: null,
      genres: [],
      themes: [],
      game_modes: [],
      player_perspectives: [],
      developer: null,
      publisher: null,
      release_year: null,
      igdb_rating: null,
      igdb_rating_count: null,
      igdb_aggregated_rating: null,
      hltb_main: null,
      hltb_extra: null,
      hltb_completionist: null,
      igdb_enriched_at: null,
      hltb_enriched_at: null,
      steam_tags: null,
    },
  },
  {
    id: 2,
    user_id: 1,
    game_id: 20,
    recommendation_id: null,
    feedback_type: "dislike",
    model_version: null,
    rank_position: null,
    created_at: "2024-03-15T11:00:00Z",
    removed_at: null,
    game: {
      id: 20,
      steam_appid: 5678,
      igdb_id: null,
      name: "Game 2",
      header_image: "https://example.com/game2.jpg",
      capsule_image: null,
      igdb_cover_url: null,
      igdb_artwork_url: null,
      igdb_artwork_width: null,
      igdb_artwork_height: null,
      description: null,
      genres: [],
      themes: [],
      game_modes: [],
      player_perspectives: [],
      developer: null,
      publisher: null,
      release_year: null,
      igdb_rating: null,
      igdb_rating_count: null,
      igdb_aggregated_rating: null,
      hltb_main: null,
      hltb_extra: null,
      hltb_completionist: null,
      igdb_enriched_at: null,
      hltb_enriched_at: null,
      steam_tags: null,
    },
  },
]

const emptyFeedbackStats = {
  liked_genres: [],
  disliked_genres: [],
  liked_themes: [],
  disliked_themes: [],
  liked_developers: [],
  disliked_developers: [],
  total_likes: 0,
  total_dislikes: 0,
}

const emptyRatingsSummary = {
  rated_count: 0,
  avg_rating: null,
  reviews_written: 0,
  would_recommend_count: 0,
  would_not_recommend_count: 0,
  note: "Rate a few games or write a review to add this signal.",
}

describe("FeedbackHistoryTab", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockGetFeedbackHistory.mockResolvedValue(mockFeedbacks)
    mockRemoveFeedback.mockResolvedValue({ status: "removed" })
    mockGetFeedbackStats.mockResolvedValue(emptyFeedbackStats)
    mockGetRatingsSummary.mockResolvedValue(emptyRatingsSummary)
    mockGetRatedReviewedGames.mockResolvedValue([])
  })

  it("shows loading skeletons initially", () => {
    render(<FeedbackHistoryTab />)
    expect(screen.getAllByTestId("skeleton").length).toBeGreaterThan(0)
  })

  it("loads feedback history and defaults to showing only likes", async () => {
    render(<FeedbackHistoryTab />)

    await waitFor(() => {
      expect(mockGetFeedbackHistory).toHaveBeenCalledWith()
    })

    await waitFor(() => {
      expect(screen.getByText("Game 1")).toBeInTheDocument()
    })
    // Game 2 is a dislike — hidden by default, the user doesn't want to see it.
    expect(screen.queryByText("Game 2")).not.toBeInTheDocument()

    const allButtons = screen.getAllByText(/All \(2\)/i)
    await userEvent.click(allButtons[0])

    await waitFor(() => {
      expect(screen.getByText("Game 2")).toBeInTheDocument()
    })
  })

  it("displays filter buttons with counts", async () => {
    render(<FeedbackHistoryTab />)
    
    await waitFor(() => {
      const allButtons = screen.getAllByText(/All \(2\)/i)
      const likesButtons = screen.getAllByText(/Likes \(1\)/i)
      const dislikesButtons = screen.getAllByText(/Dislikes \(1\)/i)
      expect(allButtons.length).toBeGreaterThan(0)
      expect(likesButtons.length).toBeGreaterThan(0)
      expect(dislikesButtons.length).toBeGreaterThan(0)
    })
  })

  it("filters feedback by type", async () => {
    const user = userEvent.setup()
    render(<FeedbackHistoryTab />)
    
    await waitFor(() => {
      expect(screen.getByText("Game 1")).toBeInTheDocument()
    })
    
    // Click Likes filter
    const likesButtons = screen.getAllByText(/Likes \(1\)/i)
    await user.click(likesButtons[0])
    
    await waitFor(() => {
      expect(screen.getByText("Game 1")).toBeInTheDocument()
      expect(screen.queryByText("Game 2")).not.toBeInTheDocument()
    })
  })

  it("removes feedback when remove button is clicked", async () => {
    const user = userEvent.setup()
    render(<FeedbackHistoryTab />)
    
    await waitFor(() => {
      expect(screen.getByText("Game 1")).toBeInTheDocument()
    })
    
    const removeButtons = screen.getAllByRole("button", { name: /remove/i })
    await user.click(removeButtons[0])
    
    await waitFor(() => {
      expect(mockRemoveFeedback).toHaveBeenCalledWith(10)
    })
  })

  it("shows empty state when no feedback exists", async () => {
    mockGetFeedbackHistory.mockResolvedValue([])
    render(<FeedbackHistoryTab />)
    
    await waitFor(() => {
      expect(screen.getByText(/No feedback yet/i)).toBeInTheDocument()
    })
  })

  it("offers no filters when there is no feedback to filter", async () => {
    mockGetFeedbackHistory.mockResolvedValue([])
    render(<FeedbackHistoryTab />)

    await waitFor(() => expect(screen.getByText(/No feedback yet/i)).toBeInTheDocument())
    expect(screen.queryByRole("button", { name: "Likes" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Dislikes" })).not.toBeInTheDocument()
  })

  it("still offers the filters when feedback exists but the chosen filter is empty", async () => {
    mockGetFeedbackHistory.mockResolvedValue([{ ...mockFeedbacks[0], feedback_type: "dislike" }])
    render(<FeedbackHistoryTab />)

    await waitFor(() => expect(screen.getByText(/No likes yet/i)).toBeInTheDocument())
    expect(screen.getByRole("button", { name: "Dislikes" })).toBeInTheDocument()
  })

  it("shows a distinct error state on a genuine fetch failure, not the empty-data copy", async () => {
    mockGetFeedbackHistory.mockRejectedValue(new Error("API Error"))
    render(<FeedbackHistoryTab />)

    await waitFor(() => {
      expect(screen.getByText("Couldn't load your feedback history")).toBeInTheDocument()
    })
    expect(screen.queryByText(/no feedback yet/i)).not.toBeInTheDocument()
  })

  it("retries the fetch when Try again is clicked on the error state", async () => {
    mockGetFeedbackHistory.mockRejectedValueOnce(new Error("API Error"))
    const user = userEvent.setup()
    render(<FeedbackHistoryTab />)

    await waitFor(() => {
      expect(screen.getByText("Couldn't load your feedback history")).toBeInTheDocument()
    })

    mockGetFeedbackHistory.mockResolvedValueOnce(mockFeedbacks)
    await user.click(screen.getByRole("button", { name: /try again/i }))

    await waitFor(() => {
      expect(screen.getByText("Game 1")).toBeInTheDocument()
    })
  })

  it("labels the like/dislike badge for accessibility", async () => {
    render(<FeedbackHistoryTab />)

    await waitFor(() => {
      expect(screen.getByLabelText("Liked")).toBeInTheDocument()
    })

    // Dislikes are hidden by the default "Liked" filter — switch to All to see the badge.
    const allButtons = screen.getAllByText(/All \(2\)/i)
    await userEvent.click(allButtons[0])

    await waitFor(() => {
      expect(screen.getByLabelText("Disliked")).toBeInTheDocument()
    })
  })

  it("keeps the badge inside the cover box, never overlapping the title", async () => {
    render(<FeedbackHistoryTab />)

    await waitFor(() => {
      expect(screen.getByText("Game 1")).toBeInTheDocument()
    })

    // The badge lives inside the cover box, which always precedes the
    // title in document order — positioning it relative to the card
    // instead would land it directly on the title whenever no image
    // renders.
    const badge = screen.getByLabelText("Liked")
    const title = screen.getByText("Game 1")
    expect(badge.compareDocumentPosition(title) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it("shows a genre/theme/developer breakdown as count chips once there is enough feedback, with no length stat", async () => {
    mockGetFeedbackStats.mockResolvedValue({
      liked_genres: [{ genre: "RPG", count: 3 }],
      disliked_genres: [{ genre: "Sports", count: 1 }],
      liked_themes: [{ theme: "Fantasy", count: 2 }],
      disliked_themes: [],
      liked_developers: [{ developer: "FromSoftware", count: 2 }],
      disliked_developers: [],
      total_likes: 4,
      total_dislikes: 1,
    })
    render(<FeedbackHistoryTab />)

    await waitFor(() => {
      expect(screen.getByText("What Your Feedback Shows")).toBeInTheDocument()
    })
    expect(screen.getByText("Genres You Like")).toBeInTheDocument()
    expect(screen.getByText("Themes You Like")).toBeInTheDocument()
    expect(screen.getByText("Fantasy")).toBeInTheDocument()
    expect(screen.getByText("Developers You Like")).toBeInTheDocument()
    // Counts are the honest unit — no proportional bar sized to count/total.
    expect(screen.getByText("×3")).toBeInTheDocument()
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument()
    expect(screen.queryByText(/avg\.?\s*liked length/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/\d+(\.\d+)?h/i)).not.toBeInTheDocument()
  })

  it("does not claim a pattern below the feedback threshold — shows a running count instead", async () => {
    // 2 likes: every genre would read "1 game" at exactly 50% — a
    // sparse-data artifact, not a pattern.
    mockGetFeedbackStats.mockResolvedValue({
      liked_genres: [{ genre: "Shooter", count: 1 }, { genre: "RPG", count: 1 }],
      disliked_genres: [],
      liked_themes: [{ theme: "Action", count: 2 }],
      disliked_themes: [],
      liked_developers: [{ developer: "Guerrilla Games", count: 1 }],
      disliked_developers: [],
      total_likes: 2,
      total_dislikes: 0,
    })
    render(<FeedbackHistoryTab />)

    await waitFor(() => {
      expect(screen.getByText(/2 of 5/)).toBeInTheDocument()
    })
    expect(screen.getByText(/not enough feedback yet/i)).toBeInTheDocument()
    expect(screen.queryByText("Genres You Like")).not.toBeInTheDocument()
    expect(screen.queryByText("Themes You Like")).not.toBeInTheDocument()
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument()
  })

  it("hides the breakdown when there is no feedback at all", async () => {
    render(<FeedbackHistoryTab />)
    await waitFor(() => {
      expect(screen.getByText("Game 1")).toBeInTheDocument()
    })
    expect(screen.queryByText("What Your Feedback Shows")).not.toBeInTheDocument()
  })

  it("explains that recommendation feedback is about fit, not game length", async () => {
    render(<FeedbackHistoryTab />)
    await waitFor(() => {
      expect(screen.getByText(/not how long a game is/i)).toBeInTheDocument()
    })
  })

  it("shows the placeholder inside the cover box when no image source is available", async () => {
    mockGetFeedbackHistory.mockResolvedValue([
      {
        ...mockFeedbacks[0],
        game: {
          ...mockFeedbacks[0].game!,
          steam_appid: null,
          header_image: null,
          igdb_cover_url: null,
          igdb_artwork_url: null,
        },
      },
    ])
    render(<FeedbackHistoryTab />)

    await waitFor(() => {
      expect(screen.getByText("Game 1")).toBeInTheDocument()
    })

    expect(screen.queryByRole("img", { name: "Game 1" })).not.toBeInTheDocument()
    expect(screen.getByText("🎮")).toBeInTheDocument()
    expect(screen.getByLabelText("Liked")).toBeInTheDocument()
  })

  describe("Ratings & Reviews section", () => {
    const mockRatedGames = [
      {
        game_id: 1, steam_appid: 100, name: "Rated Game", header_image: "https://example.com/rated.jpg",
        igdb_cover_url: null, igdb_artwork_url: null, igdb_artwork_width: null, igdb_artwork_height: null,
        personal_rating: 9, review_text: "Loved every minute of it", would_recommend: true,
      },
      {
        game_id: 2, steam_appid: 200, name: "Reviewed Only Game", header_image: "https://example.com/reviewed.jpg",
        igdb_cover_url: null, igdb_artwork_url: null, igdb_artwork_width: null, igdb_artwork_height: null,
        personal_rating: null, review_text: "Not for me", would_recommend: false,
      },
    ]
    const populatedRatingsSummary = {
      rated_count: 1, avg_rating: 9.0, reviews_written: 2,
      would_recommend_count: 1, would_not_recommend_count: 1,
      note: "From 1 rating(s) and 2 review(s).",
    }

    it("shows an empty state when nothing is rated or reviewed", async () => {
      render(<FeedbackHistoryTab />)
      await waitFor(() => {
        expect(screen.getByText("No ratings or reviews yet")).toBeInTheDocument()
      })
    })

    it("renders the aggregate summary and individual rated/reviewed games", async () => {
      mockGetRatingsSummary.mockResolvedValue(populatedRatingsSummary)
      mockGetRatedReviewedGames.mockResolvedValue(mockRatedGames)
      render(<FeedbackHistoryTab />)

      await waitFor(() => {
        expect(screen.getByText("Rated Game")).toBeInTheDocument()
      })
      expect(screen.getByText("Games Rated")).toBeInTheDocument()
      expect(screen.getByText("avg 9.0/10")).toBeInTheDocument()
      expect(screen.getByText("9/10")).toBeInTheDocument()
      expect(screen.getByText("Loved every minute of it")).toBeInTheDocument()
      expect(screen.getByText("Would recommend")).toBeInTheDocument()
      expect(screen.getByText("Reviewed Only Game")).toBeInTheDocument()
      expect(screen.getByText("Would not recommend")).toBeInTheDocument()
    })

    it("shows a distinct error state on a genuine fetch failure, not the empty-data copy", async () => {
      mockGetRatingsSummary.mockRejectedValue(new Error("API Error"))
      render(<FeedbackHistoryTab />)

      await waitFor(() => {
        expect(screen.getByText("Couldn't load your ratings & reviews")).toBeInTheDocument()
      })
      expect(screen.queryByText("No ratings or reviews yet")).not.toBeInTheDocument()
    })

    it("retries the fetch when Try again is clicked on the error state", async () => {
      mockGetRatingsSummary.mockRejectedValueOnce(new Error("API Error"))
      const user = userEvent.setup()
      render(<FeedbackHistoryTab />)

      await waitFor(() => {
        expect(screen.getByText("Couldn't load your ratings & reviews")).toBeInTheDocument()
      })

      mockGetRatingsSummary.mockResolvedValueOnce(populatedRatingsSummary)
      mockGetRatedReviewedGames.mockResolvedValueOnce(mockRatedGames)
      await user.click(screen.getByRole("button", { name: /try again/i }))

      await waitFor(() => {
        expect(screen.getByText("Rated Game")).toBeInTheDocument()
      })
    })

    it("explains that ratings are the user's own assessment, separate from recommendation fit", async () => {
      render(<FeedbackHistoryTab />)
      await waitFor(() => {
        expect(screen.getByText(/whether a recommendation was a good match/i)).toBeInTheDocument()
      })
    })
  })
})
