/**
 * Unit tests for components/GameCard.tsx
 *
 * Covers:
 * - Renders game name, status badge, playtime
 * - Shows personal rating when set
 * - Shows HLTB time when available
 * - Achievement percentage calculation and bar
 * - Favorite button visibility (only when steamId + onFavoriteToggle provided)
 * - onClick handler fires on card click
 * - handleFavorite calls updateUserGame and onFavoriteToggle
 * - Image fallback when no header_image
 */
import { describe, it, expect, vi } from "vitest"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { GameCard } from "@/components/GameCard"
import type { UserGame } from "@/types"

// Top-level mock so the dynamic import("@/lib/api") inside handleFavorite
// resolves to the mocked version (vi.mock is hoisted at top-level only).
vi.mock("@/lib/api", () => ({
  updateUserGame: vi.fn(),
  addToWishlist: vi.fn(),
  removeFromWishlist: vi.fn(),
  giveFeedback: vi.fn(),
  removeFeedback: vi.fn(),
}))

function makeUserGame(overrides: Partial<UserGame> = {}): UserGame {
  return {
    id: 1,
    playtime_minutes: 120,
    playtime_2weeks: 0,
    achievement_count: 10,
    achievement_unlocked: 5,
    achievement_score: 50.0,
    status: "playing",
    status_locked: false,
    is_favorite: false,
    hidden: false,
    personal_rating: null,
    notes: null,
    last_played: null,
    game: {
      id: 1,
      steam_appid: 570,
      igdb_id: null,
      name: "Dota 2",
      header_image: null,
      capsule_image: null,
      igdb_cover_url: null,
      igdb_artwork_url: null,
      igdb_artwork_width: null,
      igdb_artwork_height: null,
      description: null,
      genres: ["Action", "Strategy"],
      themes: [],
      game_modes: ["Multiplayer"],
      player_perspectives: [],
      developer: "Valve",
      publisher: null,
      release_year: 2013,
      igdb_rating: 85.0,
      igdb_rating_count: null,
      igdb_aggregated_rating: null,
      hltb_main: null,
      hltb_extra: null,
      hltb_completionist: null,
      igdb_enriched_at: null,
      hltb_enriched_at: null,
      steam_tags: null,
    },
    ...overrides,
  }
}

describe("GameCard", () => {
  it("renders game name as a heading", () => {
    render(<GameCard userGame={makeUserGame()} />)
    expect(screen.getByRole("heading", { name: "Dota 2" })).toBeInTheDocument()
  })

  describe("Cover image", () => {
    it("uses header_image directly in landscape mode, even with a Steam appid", () => {
      const ug = makeUserGame({
        game: { ...makeUserGame().game, steam_appid: 570, header_image: "https://cdn.example.com/header.jpg" },
      })
      render(<GameCard userGame={ug} />)
      expect(screen.getByRole("img", { name: "Dota 2" })).toHaveAttribute("src", "https://cdn.example.com/header.jpg")
    })

    it("uses Steam's real portrait cover in portrait mode when a Steam appid is present", () => {
      // header_image is a landscape banner (460x215) — cropped into the
      // portrait frame it loses almost everything recognizable. Steam's
      // real portrait cover lives at a separate, deterministic URL.
      const ug = makeUserGame({
        game: { ...makeUserGame().game, steam_appid: 570, header_image: "https://cdn.example.com/header.jpg" },
      })
      render(<GameCard userGame={ug} usePortraitCover />)
      expect(screen.getByRole("img", { name: "Dota 2" })).toHaveAttribute(
        "src",
        "https://cdn.cloudflare.steamstatic.com/steam/apps/570/library_600x900.jpg"
      )
    })

    it("falls back to igdb_cover_url in portrait mode when there is no Steam appid", () => {
      // The actual regression fix: igdb_cover_url is IGDB's own portrait
      // cover (correctly shaped for this box), and takes priority over
      // header_image (landscape-only now — see the fix in api/igdb.py).
      const ug = makeUserGame({
        game: {
          ...makeUserGame().game, steam_appid: null,
          igdb_cover_url: "https://images.igdb.com/igdb/image/upload/t_cover_big/cover.jpg",
          header_image: "https://cdn.example.com/landscape-header.jpg",
        },
      })
      render(<GameCard userGame={ug} usePortraitCover />)
      expect(screen.getByRole("img", { name: "Dota 2" })).toHaveAttribute(
        "src",
        "https://images.igdb.com/igdb/image/upload/t_cover_big/cover.jpg"
      )
    })

    it("falls back to header_image in portrait mode when there is no Steam appid or igdb_cover_url", () => {
      const ug = makeUserGame({
        game: { ...makeUserGame().game, steam_appid: null, igdb_cover_url: null, header_image: "https://images.igdb.com/cover.jpg" },
      })
      render(<GameCard userGame={ug} usePortraitCover />)
      expect(screen.getByRole("img", { name: "Dota 2" })).toHaveAttribute("src", "https://images.igdb.com/cover.jpg")
    })

    it("shows the fallback icon when no image source at all is available", () => {
      const ug = makeUserGame({
        game: { ...makeUserGame().game, steam_appid: null, igdb_cover_url: null, header_image: null },
      })
      render(<GameCard userGame={ug} usePortraitCover />)
      expect(screen.queryByRole("img", { name: "Dota 2" })).not.toBeInTheDocument()
      expect(screen.getByText("🎮")).toBeInTheDocument()
    })

    // A demo or a recently-listed Steam app can have neither Steam's
    // portrait cover nor the legacy header.jpg banner: both URLs 404.
    // The card must not be left showing a broken image and its alt text.
    it("shows a titled placeholder in portrait mode when every image candidate fails to load", () => {
      const ug = makeUserGame({
        game: {
          ...makeUserGame().game, name: "EXODUS Demo", steam_appid: 3000000,
          igdb_cover_url: null,
          header_image: "https://cdn.cloudflare.steamstatic.com/steam/apps/3000000/header.jpg",
        },
      })
      render(<GameCard userGame={ug} usePortraitCover />)
      fireEvent.error(screen.getByRole("img", { name: "EXODUS Demo" }))
      // The Steam portrait cover failed, so the card moves on to header_image.
      expect(screen.getByRole("img", { name: "EXODUS Demo" })).toHaveAttribute(
        "src",
        "https://cdn.cloudflare.steamstatic.com/steam/apps/3000000/header.jpg"
      )
      fireEvent.error(screen.getByRole("img", { name: "EXODUS Demo" }))
      expect(screen.queryByRole("img", { name: "EXODUS Demo" })).not.toBeInTheDocument()
      expect(screen.getByTestId("cover-placeholder")).toHaveTextContent("EXODUS Demo")
    })

    it("tries IGDB artwork before giving up in portrait mode", () => {
      const ug = makeUserGame({
        game: {
          ...makeUserGame().game, steam_appid: 570, igdb_cover_url: null,
          igdb_artwork_url: "https://images.igdb.com/igdb/image/upload/t_1080p/art.jpg",
          igdb_artwork_width: 1920, igdb_artwork_height: 1080,
          header_image: null,
        },
      })
      render(<GameCard userGame={ug} usePortraitCover />)
      fireEvent.error(screen.getByRole("img", { name: "Dota 2" }))
      expect(screen.getByRole("img", { name: "Dota 2" })).toHaveAttribute(
        "src",
        "https://images.igdb.com/igdb/image/upload/t_1080p/art.jpg"
      )
    })

    it("shows a titled placeholder in landscape mode when header_image fails and nothing else exists", () => {
      const ug = makeUserGame({
        game: { ...makeUserGame().game, header_image: "https://cdn.example.com/missing.jpg" },
      })
      render(<GameCard userGame={ug} />)
      fireEvent.error(screen.getByRole("img", { name: "Dota 2" }))
      expect(screen.queryByRole("img", { name: "Dota 2" })).not.toBeInTheDocument()
      expect(screen.getByTestId("cover-placeholder")).toHaveTextContent("Dota 2")
    })
  })

  it("renders status badge", () => {
    render(<GameCard userGame={makeUserGame({ status: "playing" })} />)
    expect(screen.getByText("Playing")).toBeInTheDocument()
  })

  it("renders backlog status badge", () => {
    render(<GameCard userGame={makeUserGame({ status: "backlog", playtime_minutes: 0 })} />)
    expect(screen.getByText("Backlog")).toBeInTheDocument()
  })

  it("renders playtime correctly for hours and minutes", () => {
    render(<GameCard userGame={makeUserGame({ playtime_minutes: 90 })} />)
    expect(screen.getByText("1h 30m")).toBeInTheDocument()
  })

  it("renders playtime in minutes when under 60", () => {
    render(<GameCard userGame={makeUserGame({ playtime_minutes: 45 })} />)
    expect(screen.getByText("45m")).toBeInTheDocument()
  })

  it("shows personal rating when set", () => {
    render(<GameCard userGame={makeUserGame({ personal_rating: 8 })} />)
    expect(screen.getByText("8/10")).toBeInTheDocument()
  })

  it("does not show personal rating when null", () => {
    render(<GameCard userGame={makeUserGame({ personal_rating: null })} />)
    expect(screen.queryByText(/\/10/)).not.toBeInTheDocument()
  })

  it("shows HLTB time when available", () => {
    const ug = makeUserGame()
    ug.game.hltb_main = 25.0
    render(<GameCard userGame={ug} />)
    expect(screen.getByText(/HLTB/)).toBeInTheDocument()
    expect(screen.getByText(/25\.0h/)).toBeInTheDocument()
  })

  it("falls back to Completionist time when Main Story is missing", () => {
    // A game with only one HLTB stat submitted (common for a niche or
    // newly-listed title) needs to show that stat — a gate that only
    // checks hltb_main would show nothing at all.
    const ug = makeUserGame()
    ug.game.hltb_main = null
    ug.game.hltb_extra = null
    ug.game.hltb_completionist = 40.0
    render(<GameCard userGame={ug} />)
    expect(screen.getByText(/HLTB/)).toBeInTheDocument()
    expect(screen.getByText(/40\.0h/)).toBeInTheDocument()
  })

  it("falls back to Co-Op time for an MMO with no single-player HLTB fields", () => {
    // A co-op/multiplayer game (an MMO, say) can have a real 56h under
    // HLTB's "Co-Op" category, with every single-player field empty.
    const ug = makeUserGame()
    ug.game.hltb_main = null
    ug.game.hltb_extra = null
    ug.game.hltb_completionist = null
    ug.game.hltb_coop = 56.13
    render(<GameCard userGame={ug} />)
    expect(screen.getByText(/HLTB/)).toBeInTheDocument()
    expect(screen.getByText(/56\.1h/)).toBeInTheDocument()
  })

  it("falls back to Main + Extra time when Main Story is missing", () => {
    const ug = makeUserGame()
    ug.game.hltb_main = null
    ug.game.hltb_extra = 30.0
    ug.game.hltb_completionist = null
    render(<GameCard userGame={ug} />)
    expect(screen.getByText(/30\.0h/)).toBeInTheDocument()
  })

  it("prefers Main Story over the other two when all three are present", () => {
    const ug = makeUserGame()
    ug.game.hltb_main = 10.0
    ug.game.hltb_extra = 15.0
    ug.game.hltb_completionist = 20.0
    render(<GameCard userGame={ug} />)
    expect(screen.getByText(/10\.0h/)).toBeInTheDocument()
    expect(screen.queryByText(/15\.0h/)).not.toBeInTheDocument()
  })

  it("shows no HLTB stat when all three are missing", () => {
    const ug = makeUserGame()
    ug.game.hltb_main = null
    ug.game.hltb_extra = null
    ug.game.hltb_completionist = null
    render(<GameCard userGame={ug} />)
    expect(screen.queryByText(/HLTB/)).not.toBeInTheDocument()
  })

  it("shows achievement percentage", () => {
    render(<GameCard userGame={makeUserGame({ achievement_count: 10, achievement_unlocked: 5 })} />)
    expect(screen.getByText("50%")).toBeInTheDocument()
  })

  it("shows IGDB rating for games without achievements", () => {
    const ug = makeUserGame({ achievement_count: 0, achievement_unlocked: 0 })
    ug.game.igdb_rating = 85
    render(<GameCard userGame={ug} />)
    expect(screen.getByText("85/100")).toBeInTheDocument()
  })

  it("renders first two genres", () => {
    const ug = makeUserGame()
    ug.game.genres = ["Action", "Strategy", "RPG"]
    render(<GameCard userGame={ug} />)
    expect(screen.getByText("Action")).toBeInTheDocument()
    expect(screen.getByText("Strategy")).toBeInTheDocument()
    expect(screen.queryByText("RPG")).not.toBeInTheDocument()
  })

  it("calls onClick with the card's own userGame when clicked", async () => {
    // Lets a parent pass one stable (e.g. useCallback'd) handler across an
    // entire grid instead of a per-card closure — required for React.memo
    // on this component to actually prevent unrelated re-renders.
    const onClick = vi.fn()
    const ug = makeUserGame()
    render(<GameCard userGame={ug} onClick={onClick} />)
    const heading = screen.getByRole("heading", { name: "Dota 2" })
    await userEvent.click(heading)
    expect(onClick).toHaveBeenCalledOnce()
    expect(onClick).toHaveBeenCalledWith(ug)
  })

  it("favorite button not shown without steamId prop", () => {
    render(<GameCard userGame={makeUserGame()} />)
    expect(screen.queryByTitle(/favorite/i)).not.toBeInTheDocument()
  })

  it("favorite button shown when steamId and onFavoriteToggle provided", () => {
    render(
      <GameCard
        userGame={makeUserGame()}
        onFavoriteToggle={vi.fn()}
      />
    )
    expect(screen.getByTitle(/favorite/i)).toBeInTheDocument()
  })

  it("calls onFavoriteToggle after successful API call", async () => {
    const onFavoriteToggle = vi.fn()
    const updatedGame = makeUserGame({ is_favorite: true })

    // Configure the top-level mock's return value for this test
    const { updateUserGame } = await import("@/lib/api")
    ;(updateUserGame as ReturnType<typeof vi.fn>).mockResolvedValue(updatedGame)

    render(
      <GameCard
        userGame={makeUserGame()}
        onFavoriteToggle={onFavoriteToggle}
      />
    )

    const favBtn = screen.getByTitle(/Add to favorites/i)
    await userEvent.click(favBtn)

    await waitFor(() => {
      expect(onFavoriteToggle).toHaveBeenCalledWith(updatedGame)
    })
  })

  it("shows an error toast when the favorite toggle fails", async () => {
    const { updateUserGame } = await import("@/lib/api")
    ;(updateUserGame as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("network error"))
    const { toast } = await import("sonner")

    render(<GameCard userGame={makeUserGame()} onFavoriteToggle={vi.fn()} />)
    await userEvent.click(screen.getByTitle(/Add to favorites/i))

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith("Failed to update favorite")
    })
  })

  describe("wishlist toggle — catalog page only", () => {
    it("is not shown when onWishlistToggle is not provided", () => {
      render(<GameCard userGame={makeUserGame()} />)
      expect(screen.queryByTitle(/wishlist/i)).not.toBeInTheDocument()
    })

    it("is shown when onWishlistToggle is provided", () => {
      render(<GameCard userGame={makeUserGame()} onWishlistToggle={vi.fn()} />)
      expect(screen.getByTitle(/Add to wishlist/i)).toBeInTheDocument()
    })

    it("calls addToWishlist and onWishlistToggle(id, true) when not yet wishlisted", async () => {
      const onWishlistToggle = vi.fn()
      const { addToWishlist } = await import("@/lib/api")
      ;(addToWishlist as ReturnType<typeof vi.fn>).mockResolvedValue({ status: "added", game_id: 1 })

      render(<GameCard userGame={makeUserGame({ is_wishlisted: false })} onWishlistToggle={onWishlistToggle} />)
      await userEvent.click(screen.getByTitle(/Add to wishlist/i))

      await waitFor(() => {
        expect(addToWishlist).toHaveBeenCalledWith(1)
        expect(onWishlistToggle).toHaveBeenCalledWith(1, true, "Dota 2")
      })
    })

    it("calls removeFromWishlist and onWishlistToggle(id, false) when already wishlisted", async () => {
      const onWishlistToggle = vi.fn()
      const { removeFromWishlist } = await import("@/lib/api")
      ;(removeFromWishlist as ReturnType<typeof vi.fn>).mockResolvedValue({ status: "removed", game_id: 1 })

      render(<GameCard userGame={makeUserGame({ is_wishlisted: true })} onWishlistToggle={onWishlistToggle} />)
      await userEvent.click(screen.getByTitle(/Remove from wishlist/i))

      await waitFor(() => {
        expect(removeFromWishlist).toHaveBeenCalledWith(1)
        expect(onWishlistToggle).toHaveBeenCalledWith(1, false, "Dota 2")
      })
    })

    it("shows an error toast and does not call onWishlistToggle when the request fails", async () => {
      const onWishlistToggle = vi.fn()
      const { addToWishlist } = await import("@/lib/api")
      ;(addToWishlist as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("network error"))
      const { toast } = await import("sonner")

      render(<GameCard userGame={makeUserGame({ is_wishlisted: false })} onWishlistToggle={onWishlistToggle} />)
      await userEvent.click(screen.getByTitle(/Add to wishlist/i))

      await waitFor(() => {
        expect(toast.error).toHaveBeenCalledWith("Failed to add to wishlist")
      })
      expect(onWishlistToggle).not.toHaveBeenCalled()
    })

    it("can coexist with the favorite button when both handlers are provided", () => {
      render(
        <GameCard
          userGame={makeUserGame()}
          onFavoriteToggle={vi.fn()}
          onWishlistToggle={vi.fn()}
        />
      )
      expect(screen.getByTitle(/Add to favorites/i)).toBeInTheDocument()
      expect(screen.getByTitle(/Add to wishlist/i)).toBeInTheDocument()
    })
  })

  describe("cover action buttons on touch and keyboard", () => {
    function renderAll() {
      render(
        <GameCard
          userGame={makeUserGame()}
          onFavoriteToggle={vi.fn()}
          onWishlistToggle={vi.fn()}
          onFeedbackChange={vi.fn()}
        />
      )
      return [
        screen.getByTitle(/Add to favorites/i),
        screen.getByTitle(/Add to wishlist/i),
        screen.getByTitle(/^Like/i),
        screen.getByTitle(/^Dislike/i),
      ]
    }

    it("reveals each idle button on keyboard focus, not only on hover", () => {
      for (const button of renderAll()) {
        expect(button.className).toContain("focus-visible:opacity-100")
      }
    })

    it("keeps each idle button visible when the pointer cannot hover", () => {
      for (const button of renderAll()) {
        expect(button.className).toContain("pointer-coarse:opacity-100")
      }
    })

    it("gives each button a 44px hit area on touch", () => {
      for (const button of renderAll()) {
        expect(button.className).toContain("pointer-coarse:min-h-11")
        expect(button.className).toContain("pointer-coarse:min-w-11")
      }
    })

    it("gives each button an accessible name", () => {
      for (const button of renderAll()) {
        expect(button).toHaveAttribute("aria-label", button.getAttribute("title"))
      }
    })
  })

  describe("like/dislike feedback — catalog page only", () => {
    it("is not shown when onFeedbackChange is not provided", () => {
      render(<GameCard userGame={makeUserGame()} />)
      expect(screen.queryByTitle(/like/i)).not.toBeInTheDocument()
    })

    it("is shown when onFeedbackChange is provided", () => {
      render(<GameCard userGame={makeUserGame()} onFeedbackChange={vi.fn()} />)
      expect(screen.getByTitle(/^Like —/i)).toBeInTheDocument()
      expect(screen.getByTitle(/^Dislike —/i)).toBeInTheDocument()
    })

    it("calls giveFeedback and onFeedbackChange(id, 'like') when liking an unrated game", async () => {
      const onFeedbackChange = vi.fn()
      const { giveFeedback } = await import("@/lib/api")
      ;(giveFeedback as ReturnType<typeof vi.fn>).mockResolvedValue({ id: 1, feedback_type: "like" })

      render(<GameCard userGame={makeUserGame({ feedback_type: null })} onFeedbackChange={onFeedbackChange} />)
      await userEvent.click(screen.getByTitle(/^Like —/i))

      await waitFor(() => {
        expect(giveFeedback).toHaveBeenCalledWith(1, "like")
        expect(onFeedbackChange).toHaveBeenCalledWith(1, "like", "Dota 2")
      })
    })

    it("calls removeFeedback and onFeedbackChange(id, null) when un-liking an already-liked game", async () => {
      const onFeedbackChange = vi.fn()
      const { removeFeedback } = await import("@/lib/api")
      ;(removeFeedback as ReturnType<typeof vi.fn>).mockResolvedValue(undefined)

      render(<GameCard userGame={makeUserGame({ feedback_type: "like" })} onFeedbackChange={onFeedbackChange} />)
      await userEvent.click(screen.getByTitle(/Remove like/i))

      await waitFor(() => {
        expect(removeFeedback).toHaveBeenCalledWith(1)
        expect(onFeedbackChange).toHaveBeenCalledWith(1, null, "Dota 2")
      })
    })

    it("switches straight from like to dislike in one click", async () => {
      const onFeedbackChange = vi.fn()
      const { giveFeedback } = await import("@/lib/api")
      ;(giveFeedback as ReturnType<typeof vi.fn>).mockResolvedValue({ id: 1, feedback_type: "dislike" })

      render(<GameCard userGame={makeUserGame({ feedback_type: "like" })} onFeedbackChange={onFeedbackChange} />)
      await userEvent.click(screen.getByTitle(/^Dislike —/i))

      await waitFor(() => {
        expect(giveFeedback).toHaveBeenCalledWith(1, "dislike")
        expect(onFeedbackChange).toHaveBeenCalledWith(1, "dislike", "Dota 2")
      })
    })

    it("shows an error toast and does not call onFeedbackChange when the request fails", async () => {
      const onFeedbackChange = vi.fn()
      const { giveFeedback } = await import("@/lib/api")
      ;(giveFeedback as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("network error"))
      const { toast } = await import("sonner")

      render(<GameCard userGame={makeUserGame({ feedback_type: null })} onFeedbackChange={onFeedbackChange} />)
      await userEvent.click(screen.getByTitle(/^Like —/i))

      await waitFor(() => {
        expect(toast.error).toHaveBeenCalledWith("Failed to save feedback")
      })
      expect(onFeedbackChange).not.toHaveBeenCalled()
    })
  })

  describe("Available on", () => {
    it("shows nothing when igdb_platforms is null or empty", () => {
      const ug = makeUserGame({ game: { ...makeUserGame().game, igdb_platforms: null } })
      render(<GameCard userGame={ug} />)
      expect(screen.queryByText(/Exclusive/)).not.toBeInTheDocument()
    })

    it("shows a badge per raw IGDB platform name, verbatim", () => {
      const ug = makeUserGame({
        game: { ...makeUserGame().game, igdb_platforms: ["PC (Microsoft Windows)", "PlayStation 5", "Xbox Series X|S"] },
      })
      render(<GameCard userGame={ug} />)
      expect(screen.getByTitle("Available on PC (Microsoft Windows)")).toBeInTheDocument()
      expect(screen.getByTitle("Available on PlayStation 5")).toBeInTheDocument()
      expect(screen.getByTitle("Available on Xbox Series X|S")).toBeInTheDocument()
    })

    it("shows the first few platforms and folds the rest into a +N badge", () => {
      const names = ["PC (Microsoft Windows)", "PlayStation 5", "Xbox Series X|S", "Nintendo Switch", "Mac", "Linux"]
      const ug = makeUserGame({ game: { ...makeUserGame().game, igdb_platforms: names } })
      render(<GameCard userGame={ug} />)

      expect(screen.getByTitle("Available on PC (Microsoft Windows)")).toBeInTheDocument()
      expect(screen.getByTitle("Available on Xbox Series X|S")).toBeInTheDocument()
      expect(screen.queryByTitle("Available on Nintendo Switch")).not.toBeInTheDocument()
      const more = screen.getByText("+3")
      expect(more).toHaveAttribute("title", "Also available on Nintendo Switch, Mac, Linux")
    })

    it("shows exactly three platforms without a +N badge", () => {
      const ug = makeUserGame({
        game: { ...makeUserGame().game, igdb_platforms: ["PlayStation 5", "Xbox Series X|S", "Nintendo Switch"] },
      })
      render(<GameCard userGame={ug} />)

      expect(screen.getByTitle("Available on Nintendo Switch")).toBeInTheDocument()
      expect(screen.queryByText(/^\+\d/)).not.toBeInTheDocument()
    })

    it("shows an exclusive badge, not a list, when only one platform is present", () => {
      const ug = makeUserGame({
        game: { ...makeUserGame().game, igdb_platforms: ["PC (Microsoft Windows)"] },
      })
      render(<GameCard userGame={ug} />)
      expect(screen.getByText("PC (Microsoft Windows) Exclusive")).toBeInTheDocument()
      expect(screen.queryByTitle("Available on PC (Microsoft Windows)")).not.toBeInTheDocument()
    })

    it("shows a plain list, not an exclusive badge, when the same platform family has multiple entries", () => {
      const ug = makeUserGame({
        game: { ...makeUserGame().game, igdb_platforms: ["PlayStation 4", "PlayStation 5"] },
      })
      render(<GameCard userGame={ug} />)
      expect(screen.queryByText(/Exclusive/)).not.toBeInTheDocument()
      expect(screen.getByTitle("Available on PlayStation 4")).toBeInTheDocument()
      expect(screen.getByTitle("Available on PlayStation 5")).toBeInTheDocument()
    })
  })
})

describe("GameCard - Catalog HLTB Enrichment Scenarios", () => {
  it("handles game with hltb_enriched_at but no HLTB data", () => {
    // This represents a game like "Dig Island" that was checked for HLTB data
    // but none was found (too obscure/new game). The game should:
    // 1. Render without errors
    // 2. Show IGDB rating (since achievement_count is 0)
    // 3. NOT attempt to re-enrich (hltb_enriched_at is set)
    const game = makeUserGame({
      status: "catalog",
      achievement_count: 0, // Catalog games have no achievements
      game: {
        ...makeUserGame().game,
        name: "Dig Island",
        header_image: "https://cdn.akamai.steamstatic.com/steam/apps/12345/header.jpg",
        hltb_enriched_at: "2024-01-01T00:00:00Z", // Was checked
        hltb_main: null, // But no data found
        hltb_extra: null,
        hltb_completionist: null,
        igdb_rating: 75.0,
      },
    })
    
    render(<GameCard userGame={game} onClick={() => {}} />)
    
    // Game should render correctly with heading and image
    expect(screen.getByRole("heading", { name: "Dig Island" })).toBeInTheDocument()
    expect(screen.getByRole("img", { name: "Dig Island" })).toBeInTheDocument()
    // Should show IGDB rating (rounded to 75)
    expect(screen.getByText(/75\/100/)).toBeInTheDocument()
  })

  it("falls back to the critic score when IGDB has no user rating", () => {
    const game = makeUserGame({
      status: "catalog",
      achievement_count: 0,
      game: {
        ...makeUserGame().game,
        name: "Ballionaire",
        igdb_rating: null,
        igdb_aggregated_rating: 82.0,
      },
    })

    render(<GameCard userGame={game} onClick={() => {}} />)

    expect(screen.getByText(/82\/100/)).toBeInTheDocument()
  })

  it("displays game with successful HLTB enrichment", () => {
    const game = makeUserGame({
      status: "catalog",
      achievement_count: 0,
      game: {
        ...makeUserGame().game,
        name: "Hollow Knight",
        hltb_enriched_at: "2024-01-01T00:00:00Z",
        hltb_main: 120, // 2 hours
        hltb_extra: 180, // 3 hours
        hltb_completionist: 240, // 4 hours
        igdb_rating: 90.0,
      },
    })
    
    render(<GameCard userGame={game} onClick={() => {}} />)
    
    const hollowKnightElements = screen.getAllByText("Hollow Knight")
    expect(hollowKnightElements.length).toBeGreaterThan(0)
    expect(screen.getByText(/90\/100/)).toBeInTheDocument()
  })

  it("displays game not yet checked for HLTB (hltb_enriched_at is null)", () => {
    const game = makeUserGame({
      status: "catalog",
      achievement_count: 0,
      game: {
        ...makeUserGame().game,
        name: "New Game",
        hltb_enriched_at: null, // Not checked yet - will be enriched on click
        hltb_main: null,
        igdb_rating: 80.0,
      },
    })
    
    render(<GameCard userGame={game} onClick={() => {}} />)
    
    const newGameElements = screen.getAllByText("New Game")
    expect(newGameElements.length).toBeGreaterThan(0)
    expect(screen.getByText(/80\/100/)).toBeInTheDocument()
  })

  describe("the already-in-library marker", () => {
    it("marks a catalog row for a game the user owns", () => {
      const game = makeUserGame({ status: "catalog", in_library: true })

      render(<GameCard userGame={game} hideBadge onClick={() => {}} />)

      expect(screen.getByText("In library")).toBeInTheDocument()
    })

    it("draws the marker dark enough for its white text", () => {
      // White on the old green-500/90 measured 2.7:1; 4.5:1 needs a darker fill.
      const game = makeUserGame({ status: "catalog", in_library: true })

      render(<GameCard userGame={game} hideBadge onClick={() => {}} />)

      expect(screen.getByText("In library")).toHaveClass("bg-green-700", "text-white")
    })

    it("leaves an unowned catalog row unmarked", () => {
      const game = makeUserGame({ status: "catalog", in_library: false })

      render(<GameCard userGame={game} hideBadge onClick={() => {}} />)

      expect(screen.queryByText("In library")).not.toBeInTheDocument()
    })

    it("does not mark library cards, where in_library is absent", () => {
      // Every card on the library page would otherwise carry a redundant badge.
      render(<GameCard userGame={makeUserGame()} onClick={() => {}} />)

      expect(screen.queryByText("In library")).not.toBeInTheDocument()
    })
  })

  describe("platform badges", () => {
    it("shows which platform a game came from", () => {
      render(<GameCard userGame={makeUserGame({ platforms: ["steam"] })} onClick={() => {}} />)

      expect(screen.getByRole("img", { name: "Steam" })).toBeInTheDocument()
      expect(screen.queryByText("Steam")).not.toBeInTheDocument()
    })

    it("shows both for a game owned on two platforms", () => {
      // One entry, two sources — without both badges it looks Steam-only.
      render(<GameCard userGame={makeUserGame({ platforms: ["steam", "xbox"] })} onClick={() => {}} />)

      expect(screen.getByRole("img", { name: "Steam" })).toBeInTheDocument()
      expect(screen.getByRole("img", { name: "Xbox" })).toBeInTheDocument()
    })

    it("keeps the tooltip that says which library it is", () => {
      render(<GameCard userGame={makeUserGame({ platforms: ["xbox"] })} onClick={() => {}} />)

      expect(screen.getByTitle("In your Xbox library")).toBeInTheDocument()
    })

    it("shows none when the entry has no sources", () => {
      render(<GameCard userGame={makeUserGame({ platforms: [] })} onClick={() => {}} />)

      expect(screen.queryByRole("img", { name: "Steam" })).not.toBeInTheDocument()
      expect(screen.queryByRole("img", { name: "Xbox" })).not.toBeInTheDocument()
    })

    it("renders when the field is absent entirely", () => {
      // Catalog rows and older routes omit it; the card must still draw.
      render(<GameCard userGame={makeUserGame()} onClick={() => {}} />)

      expect(screen.getAllByText("Dota 2").length).toBeGreaterThan(0)
    })

    it("ignores a platform it has no config for", () => {
      render(<GameCard userGame={makeUserGame({ platforms: ["nintendo"] })} onClick={() => {}} />)

      expect(screen.getAllByText("Dota 2").length).toBeGreaterThan(0)
    })
  })
})

describe("GameCard details placeholder", () => {
  const slot = (container: HTMLElement) => container.querySelector("[data-slot='details']")

  it("shows a hidden shimmer and screen-reader text while details are pending and genres are empty", () => {
    const ug = makeUserGame({ details_state: "pending", game: { ...makeUserGame().game, genres: [] } })
    const { container } = render(<GameCard userGame={ug} />)
    expect(screen.getByText("Details loading")).toHaveClass("sr-only")
    const shimmer = slot(container)?.querySelector("[aria-hidden='true']")
    expect(shimmer).toHaveClass("skeleton-shimmer")
    expect(screen.queryByText("Action")).not.toBeInTheDocument()
  })

  it("shows already-loaded genres immediately even while details_state is still pending", () => {
    const { container } = render(<GameCard userGame={makeUserGame({ details_state: "pending" })} />)
    expect(screen.getByText("Action")).toBeInTheDocument()
    expect(screen.queryByText("Details loading")).not.toBeInTheDocument()
    expect(slot(container)?.querySelector(".skeleton-shimmer")).toBeNull()
  })

  it.each(["ready", "unavailable"] as const)("shows no placeholder once details are %s", (state) => {
    const { container } = render(<GameCard userGame={makeUserGame({ details_state: state })} />)
    expect(screen.queryByText("Details loading")).not.toBeInTheDocument()
    expect(slot(container)?.querySelector(".skeleton-shimmer")).toBeNull()
  })

  it("keeps the same slot size with and without the placeholder", () => {
    const pending = render(<GameCard userGame={makeUserGame({ details_state: "pending" })} />)
    const pendingClass = slot(pending.container)?.className
    pending.unmount()
    const ready = render(<GameCard userGame={makeUserGame({ details_state: "ready" })} />)
    expect(pendingClass).toBeTruthy()
    expect(slot(ready.container)?.className).toBe(pendingClass)
  })

  it("keeps the slot for a library game whose lookups found no genres", () => {
    const ug = makeUserGame({ details_state: "unavailable", game: { ...makeUserGame().game, genres: [] } })
    const { container } = render(<GameCard userGame={ug} />)
    expect(slot(container)).not.toBeNull()
  })

  it("leaves rows without a details state (catalog) as before", () => {
    const ug = makeUserGame({ game: { ...makeUserGame().game, genres: [] } })
    const { container } = render(<GameCard userGame={ug} />)
    expect(slot(container)).toBeNull()
    expect(screen.queryByText("Details loading")).not.toBeInTheDocument()
  })
})

describe("GameCard — active glow and undated Playing highlight", () => {
  it("applies the purple glow only when active is true, not merely playing", () => {
    const stalePlaying = render(<GameCard userGame={makeUserGame({ status: "playing", active: false })} />)
    expect(stalePlaying.container.firstElementChild).not.toHaveClass("shadow-purple-glow")
    stalePlaying.unmount()

    const activePlayed = render(<GameCard userGame={makeUserGame({ status: "played", active: true })} />)
    expect(activePlayed.container.firstElementChild).toHaveClass("shadow-purple-glow")
  })

  it("shows the No play date badge in the card body when auto_pause_skipped_no_date is true", () => {
    const { container, rerender } = render(
      <GameCard userGame={makeUserGame({ status: "playing", auto_pause_skipped_no_date: true })} />
    )
    const badge = screen.getByText("No play date")
    expect(badge).toBeInTheDocument()
    // Must stay outside the cover container (WCAG 1.4.11).
    const cover = container.querySelector(".aspect-460\\/215")
    expect(cover?.contains(badge)).toBe(false)

    rerender(<GameCard userGame={makeUserGame({ status: "playing", auto_pause_skipped_no_date: false })} />)
    expect(screen.queryByText("No play date")).not.toBeInTheDocument()
  })

  it("shows a subtle Hunt badge in the card body when trophy_hunting is true", () => {
    const { container, rerender } = render(
      <GameCard userGame={makeUserGame({ status: "played", trophy_hunting: true, trophy_hunt_goal: "full" })} />
    )
    const badge = screen.getByText("Hunt")
    expect(badge).toBeInTheDocument()
    // Must stay outside the cover container (WCAG 1.4.11).
    const cover = container.querySelector(".aspect-460\\/215")
    expect(cover?.contains(badge)).toBe(false)

    rerender(<GameCard userGame={makeUserGame({ status: "played", trophy_hunting: false })} />)
    expect(screen.queryByText("Hunt")).not.toBeInTheDocument()

    rerender(<GameCard userGame={makeUserGame({ status: "played" })} />)
    expect(screen.queryByText("Hunt")).not.toBeInTheDocument()
  })
})

