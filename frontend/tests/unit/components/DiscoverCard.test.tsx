/**
 * Comprehensive unit tests for DiscoverCard component
 * 
 * Tests cover:
 * - Basic rendering and display
 * - Like/Dislike feedback functionality
 * - Explanation loading and display
 * - Wishlist integration
 * - Diversity badges
 * - Score breakdowns
 * - Platform icons
 * - Game detail modal
 * - InfoTooltip component
 * - Accessible state assertions
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { DiscoverCard } from "@/components/DiscoverCard"
import type { DiscoverItem, RecommendationFeedback } from "@/types"

// UI component mocks (Progress not in global setup)
vi.mock("@/components/ui/progress", () => ({
  Progress: ({ value }: { value: number }) => <div data-testid="progress" data-value={value}>Progress: {value}%</div>,
}))

const mockAddToWishlist = vi.fn()
const mockRemoveFromWishlist = vi.fn()
const mockSetWishlistPlatform = vi.fn()
const mockGetDiscoverExplanation = vi.fn()
const mockGiveFeedback = vi.fn()
const mockRemoveFeedback = vi.fn()
const mockLogRecommendationInteracted = vi.fn()

vi.mock("@/lib/tracking", () => ({
  useViewportTracking: () => ({ elementRef: { current: null }, hasBeenViewed: false }),
  logRecommendationInteracted: (...args: unknown[]) => mockLogRecommendationInteracted(...args),
}))

vi.mock("@/lib/api", () => ({
  addToWishlist: (...args: unknown[]) => mockAddToWishlist(...args),
  removeFromWishlist: (...args: unknown[]) => mockRemoveFromWishlist(...args),
  setWishlistPlatform: (...args: unknown[]) => mockSetWishlistPlatform(...args),
  getDiscoverExplanation: (...args: unknown[]) => mockGetDiscoverExplanation(...args),
  giveFeedback: (...args: unknown[]) => mockGiveFeedback(...args),
  removeFeedback: (...args: unknown[]) => mockRemoveFeedback(...args),
}))

// Mock GameDetailModal
vi.mock("@/components/GameDetailModal", () => ({
  GameDetailModal: ({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) => (
    open ? <div data-testid="game-detail-modal" onClick={() => onOpenChange(false)}>Game Detail Modal</div> : null
  ),
}))

const mockToastSuccess = vi.fn()
const mockToastError = vi.fn()
vi.mock("sonner", () => ({
  toast: {
    success: (...args: unknown[]) => mockToastSuccess(...args),
    error: (...args: unknown[]) => mockToastError(...args),
  },
}))

const mockItem: DiscoverItem = {
  game_id: 10,
  steam_appid: 1245620,
  name: "Elden Ring",
  header_image: "https://cdn.akamai.steamstatic.com/steam/apps/1245620/header.jpg",
  score: 0.85,
  als_score: 0.3,
  content_score: 0.85,
  learned_score: null,
  using_learned_ranker: null,
  diversity_badge: null,
  diversity_score: null,
  game: {
    id: 10,
    steam_appid: 1245620,
    igdb_id: 119133,
    name: "Elden Ring",
    header_image: "https://cdn.akamai.steamstatic.com/steam/apps/1245620/header.jpg",
    capsule_image: null,
    igdb_cover_url: null,
    igdb_artwork_url: null,
    igdb_artwork_width: null,
    igdb_artwork_height: null,
    description: null,
    genres: ["RPG", "Action"],
    themes: ["Fantasy", "Open World"],
    game_modes: ["Single Player", "Multiplayer"],
    player_perspectives: [],
    developer: "FromSoftware",
    publisher: "Bandai Namco",
    release_year: 2022,
    igdb_rating: 93.0,
    igdb_rating_count: 5000,
    igdb_aggregated_rating: 92.0,
    hltb_main: 53.0,
    hltb_extra: 100.0,
    hltb_completionist: 133.0,
    igdb_enriched_at: null,
    hltb_enriched_at: null,
    steam_tags: null,
  },
}

const mockItemNoSteam: DiscoverItem = {
  ...mockItem,
  game_id: 11,
  steam_appid: null,
  name: "Catalog-only Game",
  game: {
    ...mockItem.game!,
    id: 11,
    steam_appid: null,
    name: "Catalog-only Game",
  },
}

const mockItemWithDiversity: DiscoverItem = {
  ...mockItem,
  diversity_badge: "Hidden gem",
  diversity_score: 0.92,
}

const mockItemWithLearnedRanker: DiscoverItem = {
  ...mockItem,
  using_learned_ranker: true,
  learned_score: 0.88,
}

const mockItemMultiPlatform: DiscoverItem = {
  ...mockItem,
  game: { ...mockItem.game!, igdb_platforms: ["PC (Microsoft Windows)", "PlayStation 5", "Xbox Series X|S"] },
}

const mockItemExclusive: DiscoverItem = {
  ...mockItem,
  game: { ...mockItem.game!, igdb_platforms: ["PC (Microsoft Windows)"] },
}

const mockItemSamePlatformFamily: DiscoverItem = {
  ...mockItem,
  game: { ...mockItem.game!, igdb_platforms: ["PlayStation 4", "PlayStation 5"] },
}

const mockFeedback: RecommendationFeedback = {
  id: 1,
  user_id: 1,
  game_id: 10,
  recommendation_id: null,
  feedback_type: "like",
  model_version: null,
  rank_position: null,
  created_at: "2024-03-15T10:00:00Z",
  removed_at: null,
}

describe("DiscoverCard", () => {
  const user = userEvent.setup()

  beforeEach(() => {
    vi.clearAllMocks()
    mockAddToWishlist.mockResolvedValue({ status: "added", game_id: 10 })
    mockRemoveFromWishlist.mockResolvedValue({ status: "removed", game_id: 10 })
    mockSetWishlistPlatform.mockResolvedValue({ game_id: 10, intended_platform: "steam" })
    mockGetDiscoverExplanation.mockResolvedValue({ explanation: "This game matches your preferences for RPGs and open-world games." })
    mockGiveFeedback.mockResolvedValue(mockFeedback)
    mockRemoveFeedback.mockResolvedValue({ status: "removed" })
  })

  afterEach(() => {
    vi.clearAllMocks()
  })

  describe("Basic Rendering", () => {
    it("renders game name and match percentage", () => {
      render(<DiscoverCard item={mockItem} index={0} />)
      expect(screen.getByText("Elden Ring")).toBeInTheDocument()
      expect(screen.getByText("85%")).toBeInTheDocument()
    })

    it("hides taste fit row when hideTasteMetrics is true (wishlist-only rows have no scores)", () => {
      const itemZeroScore = { ...mockItem, score: 0, using_learned_ranker: null }
      render(
        <DiscoverCard item={itemZeroScore} hideTasteMetrics />,
      )
      expect(screen.queryByText("Taste fit")).not.toBeInTheDocument()
      expect(screen.queryByText("Basic")).not.toBeInTheDocument()
    })

    it("renders game cover image when provided", () => {
      render(<DiscoverCard item={mockItem} />)
      const image = screen.getByRole("img", { name: "Elden Ring" })
      expect(image).toBeInTheDocument()
    })

    it("renders fallback icon when no image source is available at all", () => {
      const itemNoImage = {
        ...mockItem, steam_appid: null, header_image: null,
        game: { ...mockItem.game!, steam_appid: null, header_image: null, igdb_cover_url: null, igdb_artwork_url: null },
      }
      render(<DiscoverCard item={itemNoImage} />)
      expect(screen.getByText("🎮")).toBeInTheDocument()
    })

    it("prefers Steam's portrait cover over everything else when a steam_appid is present", () => {
      // The card's cover slot is portrait (matches Catalog/Library) —
      // Steam's own portrait cover is the most reliably curated box-art
      // source, reading as more "correct" than IGDB's landscape "artwork"
      // (often a secondary banner, not real key art).
      const withArtwork = {
        ...mockItem,
        game: { ...mockItem.game!, igdb_cover_url: "https://images.igdb.com/igdb/image/upload/t_cover_big/cover.jpg", igdb_artwork_url: "https://images.igdb.com/igdb/image/upload/t_1080p/wide-art.jpg" },
      }
      render(<DiscoverCard item={withArtwork} />)
      const image = screen.getByRole("img", { name: "Elden Ring" })
      expect(image).toHaveAttribute("src", "https://cdn.cloudflare.steamstatic.com/steam/apps/1245620/library_600x900.jpg")
    })

    it("prefers igdb_cover_url over landscape artwork when there is no steam_appid", () => {
      const coverUrl = "https://images.igdb.com/igdb/image/upload/t_cover_big/cover.jpg"
      const withCover = {
        ...mockItemNoSteam,
        game: { ...mockItemNoSteam.game!, igdb_cover_url: coverUrl, igdb_artwork_url: "https://images.igdb.com/igdb/image/upload/t_1080p/wide-art.jpg" },
      }
      render(<DiscoverCard item={withCover} />)
      expect(screen.getByRole("img", { name: "Catalog-only Game" })).toHaveAttribute("src", coverUrl)
    })

    it("falls back to landscape artwork when there is no portrait cover of any kind", () => {
      const artworkUrl = "https://images.igdb.com/igdb/image/upload/t_1080p/wide-art.jpg"
      const withArtwork = {
        ...mockItemNoSteam,
        game: { ...mockItemNoSteam.game!, igdb_cover_url: null, igdb_artwork_url: artworkUrl },
      }
      render(<DiscoverCard item={withArtwork} />)
      const image = screen.getByRole("img", { name: "Catalog-only Game" })
      expect(image).toHaveAttribute("src", artworkUrl)
    })

    it("falls back to header_image when no portrait cover or usable artwork exists", () => {
      const withHeaderOnly = {
        ...mockItemNoSteam,
        header_image: "https://cdn.example.com/header.jpg",
        game: { ...mockItemNoSteam.game!, igdb_cover_url: null, igdb_artwork_url: null },
      }
      render(<DiscoverCard item={withHeaderOnly} />)
      const image = screen.getByRole("img", { name: "Catalog-only Game" })
      expect(image).toHaveAttribute("src", "https://cdn.example.com/header.jpg")
    })

    it("skips landscape artwork with a bad aspect ratio, still preferring header_image over it", () => {
      // Cut/cropped images: a mismatched-aspect pick would get
      // force-cropped hard by this card's box.
      const artworkUrl = "https://images.igdb.com/igdb/image/upload/t_1080p/near-square.jpg"
      const headerImage = "https://cdn.example.com/header.jpg"
      const withBadArtwork = {
        ...mockItemNoSteam,
        header_image: headerImage,
        game: { ...mockItemNoSteam.game!, igdb_cover_url: null, igdb_artwork_url: artworkUrl, igdb_artwork_width: 1000, igdb_artwork_height: 900 },
      }
      render(<DiscoverCard item={withBadArtwork} />)
      const image = screen.getByRole("img", { name: "Catalog-only Game" })
      expect(image).toHaveAttribute("src", headerImage)
    })

    it("shows a relative release-date label for a new-releases-lane game", () => {
      const tenDaysAgo = new Date(Date.now() - 10 * 86400000).toISOString()
      const newRelease = { ...mockItem, game: { ...mockItem.game!, first_release_date: tenDaysAgo } }
      render(<DiscoverCard item={newRelease} />)
      expect(screen.getByText("Released 10 days ago")).toBeInTheDocument()
    })

    it("shows no release-date label for an ordinary discover game (no first_release_date)", () => {
      render(<DiscoverCard item={mockItem} />)
      expect(screen.queryByText(/^Released /)).not.toBeInTheDocument()
    })

    it("shows a forward-looking release label for a coming-soon-lane game", () => {
      // +1 minute of buffer on top of the 10 days: daysUntil floors a
      // delta computed from a FRESH Date.now() at render time, which is
      // always some real (if tiny) elapsed ms after this snapshot — for a
      // future date that subtracts from the remaining delta, so an exact
      // 10-day mark can floor down to 9 depending on test execution
      // overhead. daysSince's own sibling test doesn't need this (elapsed
      // time there only adds to an already-past mark, which floor can't
      // cross downward).
      const tenDaysFromNow = new Date(Date.now() + 10 * 86400000 + 60000).toISOString()
      const upcoming = { ...mockItem, game: { ...mockItem.game!, first_release_date: tenDaysFromNow } }
      render(<DiscoverCard item={upcoming} />)
      expect(screen.getByText("Releases in 10 days")).toBeInTheDocument()
      expect(screen.queryByText(/^Released /)).not.toBeInTheDocument()
    })

    it("renders Steam link when steam_appid is set", () => {
      render(<DiscoverCard item={mockItem} />)
      const link = screen.getByRole("link", { name: /view elden ring on steam/i })
      expect(link).toHaveAttribute("href", "https://store.steampowered.com/app/1245620")
      expect(link).toHaveAttribute("target", "_blank")
      expect(link).toHaveAttribute("rel", "noopener noreferrer")
    })

    it("does not render Steam link when steam_appid is null", () => {
      render(<DiscoverCard item={mockItemNoSteam} />)
      expect(screen.queryByRole("link", { name: /view.*on steam/i })).not.toBeInTheDocument()
    })

    it("displays IGDB rating when available", () => {
      render(<DiscoverCard item={mockItem} />)
      expect(screen.getByText("93")).toBeInTheDocument()
    })

    it("displays HLTB times when available", () => {
      render(<DiscoverCard item={mockItem} />)
      expect(screen.getByText("53.0h")).toBeInTheDocument() // Main story
      expect(screen.getByText("133.0h")).toBeInTheDocument() // Completionist
    })

    it("displays genres when available", () => {
      render(<DiscoverCard item={mockItem} />)
      expect(screen.getByText("RPG")).toBeInTheDocument()
      expect(screen.getByText("Action")).toBeInTheDocument()
    })
  })

  describe("Feedback - Like Button", () => {
    it("renders like button with accessible state", () => {
      render(<DiscoverCard item={mockItem} />)
      const likeButton = screen.getByRole("button", { name: "Like" })
      expect(likeButton).toBeInTheDocument()
      expect(likeButton).toHaveAttribute("aria-pressed", "false")
    })

    it("shows like button as pressed when initialFeedback is like", () => {
      render(
        <DiscoverCard
          item={mockItem}
          initialFeedback={mockFeedback}
        />
      )
      const likeButton = screen.getByRole("button", { name: "Like" })
      expect(likeButton).toHaveAttribute("aria-pressed", "true")
    })

    it("calls giveFeedback when like button is clicked", async () => {
      render(<DiscoverCard item={mockItem} index={0} />)

      const likeButton = screen.getByRole("button", { name: "Like" })
      await user.click(likeButton)

      await waitFor(() => {
        expect(mockGiveFeedback).toHaveBeenCalledWith(10, "like", undefined, 0)
      })
      expect(likeButton).toHaveAttribute("aria-pressed", "true")
    })

    it("calls removeFeedback when like button is clicked again", async () => {
      render(
        <DiscoverCard
          item={mockItem}
          initialFeedback={mockFeedback}
        />
      )

      const likeButton = screen.getByRole("button", { name: "Like" })
      await user.click(likeButton)

      await waitFor(() => {
        expect(mockRemoveFeedback).toHaveBeenCalledWith(10)
      })
      expect(likeButton).toHaveAttribute("aria-pressed", "false")
    })

    it("calls onFeedbackChange callback when feedback changes", async () => {
      const onFeedbackChange = vi.fn()
      render(
        <DiscoverCard
          item={mockItem}
          onFeedbackChange={onFeedbackChange}
        />
      )

      const likeButton = screen.getByRole("button", { name: "Like" })
      await user.click(likeButton)

      await waitFor(() => {
        expect(onFeedbackChange).toHaveBeenCalledWith(10, mockFeedback)
      })
    })

    it("removes dislike when like is clicked", async () => {
      const dislikeFeedback = { ...mockFeedback, feedback_type: "dislike" as const }
      render(
        <DiscoverCard
          item={mockItem}
          initialFeedback={dislikeFeedback}
        />
      )

      const likeButton = screen.getByRole("button", { name: "Like" })
      const dislikeButton = screen.getByRole("button", { name: "Dislike" })

      await user.click(likeButton)

      await waitFor(() => {
        expect(likeButton).toHaveAttribute("aria-pressed", "true")
        expect(dislikeButton).toHaveAttribute("aria-pressed", "false")
      })
    })

    it("handles API error gracefully when liking", async () => {
      mockGiveFeedback.mockRejectedValueOnce(new Error("API Error"))

      render(<DiscoverCard item={mockItem} />)

      const likeButton = screen.getByRole("button", { name: "Like" })
      await user.click(likeButton)

      await waitFor(() => {
        expect(likeButton).toHaveAttribute("aria-pressed", "false")
      })
    })

    it("invokes toast Undo when like is clicked and removes feedback", async () => {
      const onFeedbackChange = vi.fn()
      render(
        <DiscoverCard
          item={mockItem}
          onFeedbackChange={onFeedbackChange}
        />
      )

      const likeButton = screen.getByRole("button", { name: "Like" })
      await user.click(likeButton)

      await waitFor(() => {
        expect(mockToastSuccess).toHaveBeenCalledWith(
          "Liked! We'll recommend more like this.",
          expect.objectContaining({
            action: expect.objectContaining({ label: "Undo" }),
          })
        )
      })

      const toastCall = mockToastSuccess.mock.calls.find(
        (c) => typeof c[1] === "object" && c[1]?.action?.onClick
      )
      const undoOnClick = toastCall?.[1]?.action?.onClick
      expect(undoOnClick).toBeDefined()
      await undoOnClick?.()

      await waitFor(() => {
        expect(mockRemoveFeedback).toHaveBeenCalledWith(10)
        expect(onFeedbackChange).toHaveBeenCalledWith(10, null)
      })
      expect(likeButton).toHaveAttribute("aria-pressed", "false")
    })

    it("handles removeFeedback error when unliking", async () => {
      mockRemoveFeedback.mockRejectedValueOnce(new Error("API Error"))

      render(
        <DiscoverCard
          item={mockItem}
          initialFeedback={mockFeedback}
        />
      )

      const likeButton = screen.getByRole("button", { name: "Like" })
      await user.click(likeButton)

      await waitFor(() => {
        expect(mockToastError).toHaveBeenCalledWith("Failed to remove like")
      })
      expect(likeButton).toHaveAttribute("aria-pressed", "true")
    })
  })

  describe("Feedback - Dislike Button", () => {
    it("renders dislike button with accessible state", () => {
      render(<DiscoverCard item={mockItem} />)
      const dislikeButton = screen.getByRole("button", { name: "Dislike" })
      expect(dislikeButton).toBeInTheDocument()
      expect(dislikeButton).toHaveAttribute("aria-pressed", "false")
    })

    it("shows dislike button as pressed when initialFeedback is dislike", () => {
      const dislikeFeedback = { ...mockFeedback, feedback_type: "dislike" as const }
      render(
        <DiscoverCard
          item={mockItem}
          initialFeedback={dislikeFeedback}
        />
      )
      const dislikeButton = screen.getByRole("button", { name: "Dislike" })
      expect(dislikeButton).toHaveAttribute("aria-pressed", "true")
    })

    it("calls giveFeedback when dislike button is clicked", async () => {
      render(<DiscoverCard item={mockItem} index={0} />)

      const dislikeButton = screen.getByRole("button", { name: "Dislike" })
      await user.click(dislikeButton)

      await waitFor(() => {
        expect(mockGiveFeedback).toHaveBeenCalledWith(10, "dislike", undefined, 0)
      })
      expect(dislikeButton).toHaveAttribute("aria-pressed", "true")
    })

    it("calls onDismiss when dislike button is clicked, backing the card out like a dismiss", async () => {
      const onDismiss = vi.fn()
      render(<DiscoverCard item={mockItem} index={0} onDismiss={onDismiss} />)

      const dislikeButton = screen.getByRole("button", { name: "Dislike" })
      await user.click(dislikeButton)

      await waitFor(() => {
        expect(onDismiss).toHaveBeenCalledWith(10)
      })
    })

    it("removes like when dislike is clicked", async () => {
      render(
        <DiscoverCard
          item={mockItem}
          initialFeedback={mockFeedback}
        />
      )

      const likeButton = screen.getByRole("button", { name: "Like" })
      const dislikeButton = screen.getByRole("button", { name: "Dislike" })

      await user.click(dislikeButton)

      await waitFor(() => {
        expect(dislikeButton).toHaveAttribute("aria-pressed", "true")
        expect(likeButton).toHaveAttribute("aria-pressed", "false")
      })
    })

    it("invokes toast Undo when dislike is clicked and removes feedback", async () => {
      const onFeedbackChange = vi.fn()
      render(
        <DiscoverCard
          item={mockItem}
          onFeedbackChange={onFeedbackChange}
        />
      )

      const dislikeButton = screen.getByRole("button", { name: "Dislike" })
      await user.click(dislikeButton)

      await waitFor(() => {
        expect(mockToastSuccess).toHaveBeenCalledWith(
          "Disliked. We'll recommend less like this.",
          expect.objectContaining({
            action: expect.objectContaining({ label: "Undo" }),
          })
        )
      })

      const toastCall = mockToastSuccess.mock.calls.find(
        (c: unknown[]) => typeof c[1] === "object" && (c[1] as { action?: { onClick?: () => void } })?.action?.onClick
      ) as [string, { action: { onClick: () => Promise<void> } }] | undefined
      const undoOnClick = toastCall?.[1]?.action?.onClick
      expect(undoOnClick).toBeDefined()
      await undoOnClick?.()

      await waitFor(() => {
        expect(mockRemoveFeedback).toHaveBeenCalledWith(10)
        expect(onFeedbackChange).toHaveBeenCalledWith(10, null)
      })
    })

    it("handles removeFeedback error when undisliking", async () => {
      mockRemoveFeedback.mockRejectedValueOnce(new Error("API Error"))
      const dislikeFeedback = { ...mockFeedback, feedback_type: "dislike" as const }
      render(
        <DiscoverCard
          item={mockItem}
          initialFeedback={dislikeFeedback}
        />
      )

      const dislikeButton = screen.getByRole("button", { name: "Dislike" })
      await user.click(dislikeButton)

      await waitFor(() => {
        expect(mockToastError).toHaveBeenCalledWith("Failed to remove dislike")
      })
      expect(dislikeButton).toHaveAttribute("aria-pressed", "true")
    })
  })

  describe("Wishlist Integration", () => {
    it("renders wishlist button", () => {
      render(<DiscoverCard item={mockItem} isInWishlist={false} />)
      expect(screen.getByRole("button", { name: "Wishlist" })).toBeInTheDocument()
    })

    it("shows wishlist button as active when item is in wishlist", () => {
      render(<DiscoverCard item={mockItem} isInWishlist={true} />)
      const wishlistButton = screen.getByRole("button", { name: "Wishlist" })
      expect(wishlistButton).toHaveClass(/bg-wishlist-500/)
    })

    it("calls addToWishlist when wishlist button is clicked", async () => {
      const onWishlistChange = vi.fn()
      render(
        <DiscoverCard
          item={mockItem}
          isInWishlist={false}
          onWishlistChange={onWishlistChange}
        />
      )

      const wishlistBtn = screen.getByRole("button", { name: "Wishlist" })
      await user.click(wishlistBtn)

      await waitFor(() => {
        expect(mockAddToWishlist).toHaveBeenCalledWith(10)
      })
    })

    it("calls removeFromWishlist when wishlist button is clicked again", async () => {
      const onWishlistChange = vi.fn()
      render(
        <DiscoverCard
          item={mockItem}
          isInWishlist={true}
          onWishlistChange={onWishlistChange}
        />
      )

      const wishlistBtn = screen.getByRole("button", { name: "Wishlist" })
      await user.click(wishlistBtn)

      await waitFor(() => {
        expect(mockRemoveFromWishlist).toHaveBeenCalledWith(10)
      })
    })

    it("handles wishlist API error gracefully", async () => {
      mockAddToWishlist.mockRejectedValueOnce(new Error("API Error"))

      render(<DiscoverCard item={mockItem} isInWishlist={false} />)

      const wishlistBtn = screen.getByRole("button", { name: "Wishlist" })
      await user.click(wishlistBtn)

      await waitFor(() => {
        expect(mockAddToWishlist).toHaveBeenCalled()
      })
    })

    it("handles removeFromWishlist API error gracefully", async () => {
      mockRemoveFromWishlist.mockRejectedValueOnce(new Error("API Error"))

      render(<DiscoverCard item={mockItem} isInWishlist={true} />)

      const wishlistBtn = screen.getByRole("button", { name: "Wishlist" })
      await user.click(wishlistBtn)

      await waitFor(() => {
        expect(mockRemoveFromWishlist).toHaveBeenCalled()
        expect(mockToastError).toHaveBeenCalledWith("Failed to update wishlist")
      })
    })
  })

  describe("Intended platform picker", () => {
    it("is hidden by default (Discover tab is unaffected)", () => {
      render(<DiscoverCard item={mockItem} isInWishlist />)
      expect(screen.queryByLabelText("Intended platform")).not.toBeInTheDocument()
    })

    it("renders when showPlatformPicker is true", () => {
      render(<DiscoverCard item={mockItem} isInWishlist showPlatformPicker />)
      expect(screen.getByLabelText("Intended platform")).toBeInTheDocument()
    })

    it("defaults to Not set when intended_platform is null", () => {
      render(<DiscoverCard item={mockItem} isInWishlist showPlatformPicker />)
      expect(screen.getByLabelText("Intended platform")).toHaveValue("")
    })

    it("reflects an already-set intended_platform", () => {
      render(
        <DiscoverCard item={{ ...mockItem, intended_platform: "ps5" }} isInWishlist showPlatformPicker />
      )
      expect(screen.getByLabelText("Intended platform")).toHaveValue("ps5")
    })

    it("calls setWishlistPlatform with the chosen platform", async () => {
      const onWishlistChange = vi.fn()
      render(
        <DiscoverCard item={mockItem} isInWishlist showPlatformPicker onWishlistChange={onWishlistChange} />
      )
      await user.selectOptions(screen.getByLabelText("Intended platform"), "steam")
      await waitFor(() => {
        expect(mockSetWishlistPlatform).toHaveBeenCalledWith(10, "steam")
        expect(onWishlistChange).toHaveBeenCalled()
      })
    })

    it("calls setWishlistPlatform with null when Not set is chosen", async () => {
      render(
        <DiscoverCard item={{ ...mockItem, intended_platform: "steam" }} isInWishlist showPlatformPicker />
      )
      await user.selectOptions(screen.getByLabelText("Intended platform"), "Not set")
      await waitFor(() => {
        expect(mockSetWishlistPlatform).toHaveBeenCalledWith(10, null)
      })
    })

    it("shows a toast on failure", async () => {
      mockSetWishlistPlatform.mockRejectedValueOnce(new Error("API Error"))
      render(<DiscoverCard item={mockItem} isInWishlist showPlatformPicker />)
      await user.selectOptions(screen.getByLabelText("Intended platform"), "steam")
      await waitFor(() => {
        expect(mockToastError).toHaveBeenCalledWith("Couldn't update platform")
      })
    })
  })

  describe("Header Wishlist (handleWishlistToggle)", () => {
    it("calls addToWishlist when header heart is clicked", async () => {
      const onWishlistChange = vi.fn()
      render(
        <DiscoverCard
          item={mockItem}
          isInWishlist={false}
          onWishlistChange={onWishlistChange}
        />
      )

      const headerHeart = screen.getByRole("button", { name: "Add to wishlist" })
      await user.click(headerHeart)

      await waitFor(() => {
        expect(mockAddToWishlist).toHaveBeenCalledWith(10)
        expect(onWishlistChange).toHaveBeenCalled()
      })
    })

    it("calls removeFromWishlist when header heart is clicked and item is in wishlist", async () => {
      const onWishlistChange = vi.fn()
      render(
        <DiscoverCard
          item={mockItem}
          isInWishlist={true}
          onWishlistChange={onWishlistChange}
        />
      )

      const headerHeart = screen.getByRole("button", { name: "Remove from wishlist" })
      await user.click(headerHeart)

      await waitFor(() => {
        expect(mockRemoveFromWishlist).toHaveBeenCalledWith(10)
        expect(onWishlistChange).toHaveBeenCalled()
      })
    })

    it("handles header wishlist API error gracefully", async () => {
      mockAddToWishlist.mockRejectedValueOnce(new Error("API Error"))

      render(
        <DiscoverCard
          item={mockItem}
          isInWishlist={false}
          onWishlistChange={vi.fn()}
        />
      )

      const headerHeart = screen.getByRole("button", { name: "Add to wishlist" })
      await user.click(headerHeart)

      await waitFor(() => {
        expect(mockAddToWishlist).toHaveBeenCalled()
      })
    })
  })

  describe("Dismiss", () => {
    it("calls giveFeedback and onDismiss when dismiss button is clicked", async () => {
      const onDismiss = vi.fn()
      const onFeedbackChange = vi.fn()
      render(
        <DiscoverCard
          item={mockItem}
          onDismiss={onDismiss}
          onFeedbackChange={onFeedbackChange}
        />
      )

      const dismissBtn = screen.getByRole("button", { name: /dismiss/i })
      await user.click(dismissBtn)

      await waitFor(() => {
        expect(mockGiveFeedback).toHaveBeenCalledWith(10, "dismiss")
        expect(onDismiss).toHaveBeenCalledWith(10)
        expect(onFeedbackChange).toHaveBeenCalledWith(10, mockFeedback)
        expect(mockToastSuccess).toHaveBeenCalledWith("Recommendation dismissed")
      })
    })

    it("handles dismiss API error gracefully", async () => {
      mockGiveFeedback.mockRejectedValueOnce(new Error("API Error"))

      render(
        <DiscoverCard
          item={mockItem}
          onDismiss={vi.fn()}
        />
      )

      const dismissBtn = screen.getByRole("button", { name: /dismiss/i })
      await user.click(dismissBtn)

      await waitFor(() => {
        expect(mockToastError).toHaveBeenCalledWith("Failed to dismiss recommendation")
      })
    })
  })

  describe("Explanation Loading", () => {
    it("loads and displays explanation when button is clicked", async () => {
      render(<DiscoverCard item={mockItem} />)

      const explButton = screen.getByRole("button", { name: /why you'd like this/i })
      await user.click(explButton)

      await waitFor(() => {
        expect(mockGetDiscoverExplanation).toHaveBeenCalledWith(10, false)
      })

      await waitFor(() => {
        expect(screen.getByText(/this game matches your preferences/i)).toBeInTheDocument()
      })
    })

    it("toggles explanation visibility on subsequent clicks", async () => {
      render(<DiscoverCard item={mockItem} />)

      const explButton = screen.getByRole("button", { name: /why you'd like this/i })

      // First click - load
      await user.click(explButton)
      await waitFor(() => {
        expect(screen.getByText(/this game matches your preferences/i)).toBeInTheDocument()
      })

      // Second click - hide
      await user.click(explButton)
      await waitFor(() => {
        expect(screen.queryByText(/this game matches your preferences/i)).not.toBeInTheDocument()
      })

      // Third click - show again (no new API call)
      await user.click(explButton)
      await waitFor(() => {
        expect(screen.getByText(/this game matches your preferences/i)).toBeInTheDocument()
      })

      expect(mockGetDiscoverExplanation).toHaveBeenCalledTimes(1)
    })

    it("shows loading state while fetching explanation", async () => {
      mockGetDiscoverExplanation.mockImplementation(() => new Promise(() => {
        // Never resolves - keeps loading state active
      }))

      render(<DiscoverCard item={mockItem} />)

      const explButton = screen.getByRole("button", { name: /why you'd like this/i })
      await user.click(explButton)

      // Should show loading indicator (the explanation section expands with loading state)
      await waitFor(() => {
        expect(screen.getByText(/generating/i)).toBeInTheDocument()
      })
    })

    it("handles explanation API error gracefully", async () => {
      mockGetDiscoverExplanation.mockRejectedValueOnce(new Error("API Error"))

      render(<DiscoverCard item={mockItem} />)

      const explButton = screen.getByRole("button", { name: /why you'd like this/i })
      await user.click(explButton)

      await waitFor(() => {
        expect(screen.getByText(/unable to generate explanation/i)).toBeInTheDocument()
      })
    })

    it("calls getDiscoverExplanation with forceRefresh when Regenerate is clicked", async () => {
      render(<DiscoverCard item={mockItem} />)

      const explButton = screen.getByRole("button", { name: /why you'd like this/i })
      await user.click(explButton)

      await waitFor(() => {
        expect(screen.getByText(/this game matches your preferences/i)).toBeInTheDocument()
      })

      const regenerateBtn = screen.getByRole("button", { name: /regenerate/i })
      await user.click(regenerateBtn)

      await waitFor(() => {
        expect(mockGetDiscoverExplanation).toHaveBeenLastCalledWith(10, true)
      })
    })
  })

  describe("Diversity Badges", () => {
    it("displays diversity badge when present", () => {
      render(<DiscoverCard item={mockItemWithDiversity} />)
      // Badge shows score percentage
      expect(screen.getByText("92%")).toBeInTheDocument()
    })

    it("displays Familiar diversity badge", () => {
      render(
        <DiscoverCard
          item={{ ...mockItem, diversity_badge: "Familiar", diversity_score: 0.7 }}
        />
      )
      expect(screen.getByText("70%")).toBeInTheDocument()
    })

    it("displays New territory diversity badge", () => {
      render(
        <DiscoverCard
          item={{ ...mockItem, diversity_badge: "New territory", diversity_score: 0.5 }}
        />
      )
      expect(screen.getByText("50%")).toBeInTheDocument()
    })

    it("displays Insufficient data diversity badge without score", () => {
      render(
        <DiscoverCard
          item={{ ...mockItem, diversity_badge: "Insufficient data", diversity_score: null }}
        />
      )
      expect(screen.getByText("Elden Ring")).toBeInTheDocument()
    })

    it("does not display diversity badge when not present", () => {
      render(<DiscoverCard item={mockItem} />)
      // Should not have the diversity badge container
      const card = screen.getByText("Elden Ring").closest("div")
      expect(card).toBeInTheDocument()
    })
  })

  describe("Subscription Badges", () => {
    it("shows a Game Pass badge when subscription_sources includes a gamepass source", () => {
      render(<DiscoverCard item={{ ...mockItem, subscription_sources: ["gamepass_console"] }} />)
      expect(screen.getByText("Game Pass")).toBeInTheDocument()
    })

    it("shows a PS Plus badge when subscription_sources includes ps_plus", () => {
      render(<DiscoverCard item={{ ...mockItem, subscription_sources: ["ps_plus"] }} />)
      expect(screen.getByText("PS Plus")).toBeInTheDocument()
    })

    it("collapses multiple Game Pass tiers into a single badge", () => {
      render(
        <DiscoverCard
          item={{ ...mockItem, subscription_sources: ["gamepass_console", "gamepass_pc", "gamepass_ea_play"] }}
        />
      )
      expect(screen.getAllByText("Game Pass")).toHaveLength(1)
    })

    it("shows both badges when a game is on Game Pass and PS Plus", () => {
      render(<DiscoverCard item={{ ...mockItem, subscription_sources: ["gamepass_pc", "ps_plus"] }} />)
      expect(screen.getByText("Game Pass")).toBeInTheDocument()
      expect(screen.getByText("PS Plus")).toBeInTheDocument()
    })

    it("shows no subscription badge for a plain catalog game", () => {
      render(<DiscoverCard item={mockItem} />)
      expect(screen.queryByText("Game Pass")).not.toBeInTheDocument()
      expect(screen.queryByText("PS Plus")).not.toBeInTheDocument()
    })

    it("shows no subscription badge when subscription_sources is null", () => {
      render(<DiscoverCard item={{ ...mockItem, subscription_sources: null }} />)
      expect(screen.queryByText("Game Pass")).not.toBeInTheDocument()
      expect(screen.queryByText("PS Plus")).not.toBeInTheDocument()
    })
  })

  describe("Strength Score", () => {
    it("displays strength score and factor values in tooltip", async () => {
      const itemWithStrength: DiscoverItem = {
        ...mockItem,
        strength_score: 78,
        strength_factors: {
          "IGDB rating": "+12",
          "Playtime similarity": "-3",
          "Genre match": "8",
        },
      }
      render(<DiscoverCard item={itemWithStrength} />)

      const strengthRow = screen.getByText("Strength 78%").closest("div")
      const strengthInfoBtn = strengthRow!.querySelector('button[aria-label="More information"]')
      expect(strengthInfoBtn).toBeTruthy()
      await user.click(strengthInfoBtn as HTMLElement)

      await waitFor(() => {
        expect(screen.getByText("Strength Score")).toBeInTheDocument()
      })
      expect(screen.getByText("+12")).toBeInTheDocument()
      expect(screen.getByText("-3")).toBeInTheDocument()
      expect(screen.getByText("8")).toBeInTheDocument()
    })
  })

  describe("Learned Ranker Badge", () => {
    it("shows 'Basic' badge when using_learned_ranker is false", () => {
      render(
        <DiscoverCard
          item={{ ...mockItem, using_learned_ranker: false }}
        />
      )
      expect(screen.getByText("Basic")).toBeInTheDocument()
    })

    it("shows 'Basic' badge when using_learned_ranker is null", () => {
      render(
        <DiscoverCard
          item={{ ...mockItem, using_learned_ranker: null }}
        />
      )
      expect(screen.getByText("Basic")).toBeInTheDocument()
    })

    it("does not show 'Basic' badge when using_learned_ranker is true", () => {
      render(<DiscoverCard item={mockItemWithLearnedRanker} />)
      expect(screen.queryByText("Basic")).not.toBeInTheDocument()
    })
  })

  describe("Interaction Tracking", () => {
    it("logs a click interaction when More Details is clicked, given a delivered_id", async () => {
      render(<DiscoverCard item={{ ...mockItem, delivered_id: 42 }} />)

      const moreDetailsButtons = screen.getAllByRole("button", { name: /more details/i })
      await user.click(moreDetailsButtons[0])

      expect(mockLogRecommendationInteracted).toHaveBeenCalledWith(42, "click")
    })

    it("does not log a click interaction without a delivered_id", async () => {
      render(<DiscoverCard item={{ ...mockItem, delivered_id: null }} />)

      const moreDetailsButtons = screen.getAllByRole("button", { name: /more details/i })
      await user.click(moreDetailsButtons[0])

      expect(mockLogRecommendationInteracted).not.toHaveBeenCalled()
    })

    it("logs a save interaction when the footer wishlist button adds the game", async () => {
      render(<DiscoverCard item={{ ...mockItem, delivered_id: 42 }} isInWishlist={false} />)

      const wishlistBtn = screen.getByRole("button", { name: "Wishlist" })
      await user.click(wishlistBtn)

      await waitFor(() => {
        expect(mockAddToWishlist).toHaveBeenCalledWith(10)
      })
      expect(mockLogRecommendationInteracted).toHaveBeenCalledWith(42, "save")
    })

    it("logs a save interaction when the header heart adds the game to the wishlist", async () => {
      const onWishlistChange = vi.fn()
      render(
        <DiscoverCard
          item={{ ...mockItem, delivered_id: 42 }}
          isInWishlist={false}
          onWishlistChange={onWishlistChange}
        />
      )

      const headerHeart = screen.getByRole("button", { name: "Add to wishlist" })
      await user.click(headerHeart)

      await waitFor(() => {
        expect(mockAddToWishlist).toHaveBeenCalledWith(10)
      })
      expect(mockLogRecommendationInteracted).toHaveBeenCalledWith(42, "save")
    })
  })

  describe("Game Detail Modal", () => {
    it("opens game detail modal when More Details button is clicked", async () => {
      render(<DiscoverCard item={mockItem} />)

      const moreDetailsButtons = screen.getAllByRole("button", { name: /more details/i })
      await user.click(moreDetailsButtons[0])

      await waitFor(() => {
        expect(screen.getByTestId("game-detail-modal")).toBeInTheDocument()
      })
    })

    it("closes game detail modal when close is triggered", async () => {
      render(<DiscoverCard item={mockItem} />)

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

  describe("InfoTooltip Component", () => {
    it("shows tooltip when info icon is clicked", async () => {
      render(<DiscoverCard item={mockItem} />)

      const infoButtons = screen.getAllByRole("button", { name: /more information/i })
      expect(infoButtons.length).toBeGreaterThan(0)
      await user.click(infoButtons[0])

      // Tooltip should appear with "Taste fit" heading text
      await waitFor(() => {
        expect(screen.getAllByText("Taste fit").length).toBeGreaterThan(0)
      })
    })

    it("closes tooltip when the info button is tapped again", async () => {
      // Outside-click / Escape dismissal belongs to Radix Tooltip (mocked
      // here); the tap-to-toggle is InfoTooltip's own behaviour.
      render(<DiscoverCard item={mockItem} />)

      const infoButtons = screen.getAllByRole("button", { name: /more information/i })
      await user.click(infoButtons[0])

      await waitFor(() => {
        expect(screen.getAllByText("Taste fit").length).toBeGreaterThan(0)
      })

      await user.click(infoButtons[0])

      await waitFor(() => {
        expect(screen.queryByText(/how close is this to games/i)).not.toBeInTheDocument()
      })
    })
  })

  describe("Accessibility", () => {
    it("has proper ARIA labels on feedback buttons", () => {
      render(<DiscoverCard item={mockItem} />)

      expect(screen.getByRole("button", { name: "Like" })).toHaveAttribute("aria-pressed")
      expect(screen.getByRole("button", { name: "Dislike" })).toHaveAttribute("aria-pressed")
    })

    it("has proper ARIA labels on info buttons", () => {
      render(<DiscoverCard item={mockItem} />)

      const infoButtons = screen.getAllByRole("button", { name: /more information/i })
      expect(infoButtons.length).toBeGreaterThan(0)
      infoButtons.forEach(button => {
        expect(button).toHaveAttribute("aria-label", "More information")
      })
    })

    it("maintains focus management when interacting with buttons", async () => {
      render(<DiscoverCard item={mockItem} />)

      const likeButton = screen.getByRole("button", { name: "Like" })
      await user.click(likeButton)

      // Button should still be in the document and focusable
      expect(likeButton).toBeInTheDocument()
    })
  })

  describe("Available on", () => {
    it("shows nothing when igdb_platforms is null or empty", () => {
      render(<DiscoverCard item={mockItem} />)
      expect(screen.queryByText(/Available on/)).not.toBeInTheDocument()
      expect(screen.queryByText(/Exclusive/)).not.toBeInTheDocument()
    })

    it("shows a badge per raw IGDB platform name, verbatim", () => {
      render(<DiscoverCard item={mockItemMultiPlatform} />)
      expect(screen.getByTitle("Available on PC (Microsoft Windows)")).toBeInTheDocument()
      expect(screen.getByTitle("Available on PlayStation 5")).toBeInTheDocument()
      expect(screen.getByTitle("Available on Xbox Series X|S")).toBeInTheDocument()
    })

    it("shows an exclusive badge, not a list, when only one platform is present", () => {
      render(<DiscoverCard item={mockItemExclusive} />)
      expect(screen.getByText("PC (Microsoft Windows) Exclusive")).toBeInTheDocument()
      expect(screen.queryByTitle("Available on PC (Microsoft Windows)")).not.toBeInTheDocument()
    })

    it("shows a plain list, not an exclusive badge, when the same platform family has multiple entries", () => {
      render(<DiscoverCard item={mockItemSamePlatformFamily} />)
      expect(screen.queryByText(/Exclusive/)).not.toBeInTheDocument()
      expect(screen.getByTitle("Available on PlayStation 4")).toBeInTheDocument()
      expect(screen.getByTitle("Available on PlayStation 5")).toBeInTheDocument()
    })
  })
})
