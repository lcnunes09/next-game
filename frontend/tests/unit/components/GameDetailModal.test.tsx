/**
 * Unit tests for components/GameDetailModal.tsx
 *
 * Covers:
 * - Returns null when userGame prop is null
 * - Renders game name when open
 * - Renders all status selector buttons
 * - Clicking a status button marks it as selected
 * - Reset-to-auto button appears after a status is manually chosen
 * - Reset-to-auto restores auto-detected status
 * - Status/rating/favorite auto-save (debounced) — no Save button
 * - Hide button calls updateUserGame with hidden: true, modal stays open
 * - Unhide button calls updateUserGame with hidden: false
 * - Rating shows /10 label when a star is clicked
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { render, screen, waitFor, fireEvent, act } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { GameDetailModal } from "@/components/GameDetailModal"
import type { UserGame } from "@/types"

// Radix UI Dialog does not work well in jsdom — replace with a transparent wrapper
vi.mock("@/components/ui/dialog", () => ({
  Dialog: ({ open, children }: { open: boolean; children: React.ReactNode }) =>
    open ? <div role="dialog">{children}</div> : null,
  DialogContent: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  DialogHeader: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  DialogTitle: ({ children }: { children: React.ReactNode }) => <h2>{children}</h2>,
  DialogDescription: ({ children, className }: { children: React.ReactNode; className?: string }) => (
    <p className={className}>{children}</p>
  ),
}))

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api")
  return {
    ...actual,
    updateUserGame: vi.fn(),
    getLlmStatus: () => Promise.resolve({ state: "unloaded", model: "m", expires_at: null }),
    // A game with no steam_appid triggers the component's own background
    // enrichment effect (unrelated to Save/Hide) — mocked so it resolves
    // quietly instead of an unhandled rejection when tests use that case.
    apiFetch: vi.fn().mockResolvedValue({}),
    recheckHltb: vi.fn(),
    recheckIgdb: vi.fn(),
    manualIgdbMatch: vi.fn(),
    retryEnrichment: vi.fn(),
    manualHltbMatch: vi.fn(),
    updateSourceFormat: vi.fn(),
    addSource: vi.fn(),
    removeSource: vi.fn(),
    setSourceCurrent: vi.fn(),
    correctSourcePlatform: vi.fn(),
    getGamePlatformRefs: vi.fn().mockResolvedValue([]),
    unlinkPlatformRef: vi.fn(),
    getRecentMerges: vi.fn().mockResolvedValue([]),
    undoLibraryMerge: vi.fn(),
    getGameAchievements: vi.fn().mockResolvedValue({
      game_id: 1,
      has_achievement_system: false,
      is_switch_only: false,
      platforms: [],
    }),
    getReviewForGame: vi.fn().mockRejectedValue(new Error("404")),
    createReview: vi.fn(),
    updateReview: vi.fn(),
  }
})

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
      description: "A great game.",
      genres: ["Strategy", "Action"],
      themes: [],
      game_modes: ["Multiplayer"],
      player_perspectives: [],
      developer: "Valve",
      publisher: null,
      release_year: 2013,
      igdb_rating: 88.0,
      igdb_rating_count: 5000,
      igdb_aggregated_rating: 87.0,
      hltb_main: null,
      hltb_extra: null,
      hltb_completionist: null,
      hltb_coop: null,
      hltb_listed_no_data: null,
      igdb_enriched_at: null,
      hltb_enriched_at: null,
      steam_tags: null,
    },
    ...overrides,
  }
}

function renderModal(userGame: UserGame | null, open = true) {
  const onOpenChange = vi.fn()
  const onUpdate = vi.fn()
  const onLibraryChanged = vi.fn()
  const result = render(
    <GameDetailModal
      userGame={userGame}
      open={open}
      onOpenChange={onOpenChange}
      onUpdate={onUpdate}
      onLibraryChanged={onLibraryChanged}
    />
  )
  return { onOpenChange, onUpdate, onLibraryChanged, ...result }
}

describe("GameDetailModal", () => {
  function selectTab(name: "My Progress" | "About" | "Review") {
    const tab = screen.getByRole("tab", { name: new RegExp(`^${name}`, "i") })
    fireEvent.mouseDown(tab, { button: 0, ctrlKey: false })
    fireEvent.click(tab)
  }

  beforeEach(async () => {
    vi.resetAllMocks()
    // resetAllMocks wipes the module-level default set in vi.mock above —
    // re-establish it so the background-enrichment effect (unrelated to
    // what most tests exercise) resolves quietly instead of throwing.
    const { apiFetch, getReviewForGame, updateUserGame, getGamePlatformRefs, getRecentMerges, getGameAchievements } = await import("@/lib/api")
    ;(apiFetch as ReturnType<typeof vi.fn>).mockResolvedValue({})
    ;(getReviewForGame as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("404"))
    ;(getGamePlatformRefs as ReturnType<typeof vi.fn>).mockResolvedValue([])
    ;(getGameAchievements as ReturnType<typeof vi.fn>).mockResolvedValue({
      game_id: 1,
      has_achievement_system: false,
      is_switch_only: false,
      platforms: [],
    })
    ;(getRecentMerges as ReturnType<typeof vi.fn>).mockResolvedValue([])
    // Default resolution so an auto-save incidental to a test that isn't
    // about saving (or the flush-on-unmount effect, at teardown) doesn't
    // throw — tests that care about the payload override this themselves.
    ;(updateUserGame as ReturnType<typeof vi.fn>).mockResolvedValue(makeUserGame())
  })

  it("renders nothing when userGame is null", () => {
    const { container } = render(
      <GameDetailModal
        userGame={null}
        open={true}
        onOpenChange={vi.fn()}
      />
    )
    expect(container.firstChild).toBeNull()
  })

  it("renders the game name in the dialog title", () => {
    renderModal(makeUserGame())
    expect(screen.getByRole("heading", { name: "Dota 2" })).toBeInTheDocument()
  })

  describe("Hero image", () => {
    it("uses igdb_artwork_url when its known dimensions are a safe landscape aspect ratio", () => {
      const artworkUrl = "https://images.igdb.com/igdb/image/upload/t_1080p/wide-art.jpg"
      const userGame = makeUserGame({
        game: { ...makeUserGame().game, igdb_artwork_url: artworkUrl, igdb_artwork_width: 1920, igdb_artwork_height: 1080, header_image: "https://cdn.example.com/header.jpg" },
      })
      renderModal(userGame)
      expect(screen.getByRole("img", { name: "Dota 2" })).toHaveAttribute("src", artworkUrl)
    })

    it("skips igdb_artwork_url and falls back to header_image when its known dimensions are too close to square", () => {
      // Cut/cropped images: this hero box (~2.8:1) crops a
      // mismatched-aspect pick hard.
      const artworkUrl = "https://images.igdb.com/igdb/image/upload/t_1080p/near-square.jpg"
      const headerImage = "https://cdn.example.com/header.jpg"
      const userGame = makeUserGame({
        game: { ...makeUserGame().game, igdb_artwork_url: artworkUrl, igdb_artwork_width: 1000, igdb_artwork_height: 900, header_image: headerImage },
      })
      renderModal(userGame)
      expect(screen.getByRole("img", { name: "Dota 2" })).toHaveAttribute("src", headerImage)
    })

    it("falls back to the placeholder when igdb_artwork_url has a bad aspect ratio and there is no header_image", () => {
      const artworkUrl = "https://images.igdb.com/igdb/image/upload/t_1080p/near-square.jpg"
      const userGame = makeUserGame({
        game: { ...makeUserGame().game, igdb_artwork_url: artworkUrl, igdb_artwork_width: 1000, igdb_artwork_height: 900, header_image: null },
      })
      renderModal(userGame)
      expect(screen.queryByRole("img", { name: "Dota 2" })).not.toBeInTheDocument()
      expect(screen.getByText("🎮")).toBeInTheDocument()
    })

    it("still uses igdb_artwork_url when its dimensions are unknown (legacy row, not backfilled)", () => {
      const artworkUrl = "https://images.igdb.com/igdb/image/upload/t_1080p/legacy-art.jpg"
      const userGame = makeUserGame({
        game: { ...makeUserGame().game, igdb_artwork_url: artworkUrl, igdb_artwork_width: null, igdb_artwork_height: null },
      })
      renderModal(userGame)
      expect(screen.getByRole("img", { name: "Dota 2" })).toHaveAttribute("src", artworkUrl)
    })
  })

  describe("Hero image load failure", () => {
    it("falls through to the next candidate when the first image fails to load", () => {
      const headerImage = "https://cdn.example.com/header.jpg"
      const coverUrl = "https://images.igdb.com/cover.jpg"
      renderModal(makeUserGame({
        game: { ...makeUserGame().game, header_image: headerImage, igdb_cover_url: coverUrl },
      }))
      fireEvent.error(screen.getByRole("img", { name: "Dota 2" }))
      expect(screen.getByRole("img", { name: "Dota 2" })).toHaveAttribute("src", coverUrl)
    })

    it("shows the placeholder instead of a broken image once every candidate fails", () => {
      renderModal(makeUserGame({
        game: { ...makeUserGame().game, header_image: "https://cdn.example.com/header.jpg", igdb_cover_url: null },
      }))
      fireEvent.error(screen.getByRole("img", { name: "Dota 2" }))
      expect(screen.queryByRole("img", { name: "Dota 2" })).not.toBeInTheDocument()
      expect(screen.getByTestId("cover-placeholder")).toBeInTheDocument()
    })
  })

  it("renders community tags alongside genres", () => {
    const game = makeUserGame({
      game: { ...makeUserGame().game, steam_tags: ["Souls-like", "Difficult", "Dark Fantasy"] },
    })
    renderModal(game)
    expect(screen.getByText("Souls-like")).toBeInTheDocument()
    expect(screen.getByText("Difficult")).toBeInTheDocument()
    expect(screen.getByText("Dark Fantasy")).toBeInTheDocument()
  })

  it("caps community tags at 6 even when more are present", () => {
    const game = makeUserGame({
      game: {
        ...makeUserGame().game,
        steam_tags: ["A", "B", "C", "D", "E", "F", "G", "H"],
      },
    })
    renderModal(game)
    expect(screen.getByText("F")).toBeInTheDocument()
    expect(screen.queryByText("G")).not.toBeInTheDocument()
    expect(screen.queryByText("H")).not.toBeInTheDocument()
  })

  it("renders no community tag row when steam_tags is null", () => {
    const game = makeUserGame({ game: { ...makeUserGame().game, steam_tags: null } })
    renderModal(game)
    expect(screen.queryByText("Souls-like")).not.toBeInTheDocument()
  })

  describe("Available On", () => {
    it("renders nothing when igdb_platforms is null or empty", () => {
      const game = makeUserGame({ game: { ...makeUserGame().game, igdb_platforms: null } })
      renderModal(game)
      expect(screen.queryByText("Available On")).not.toBeInTheDocument()
    })

    it("shows a badge per raw IGDB platform name, verbatim", () => {
      const game = makeUserGame({
        game: { ...makeUserGame().game, igdb_platforms: ["PC (Microsoft Windows)", "PlayStation 5", "Xbox Series X|S"] },
      })
      renderModal(game)
      selectTab("About")
      expect(screen.getByText("Available On")).toBeInTheDocument()
      expect(screen.getByTitle("Available on PC (Microsoft Windows)")).toBeInTheDocument()
      expect(screen.getByTitle("Available on PlayStation 5")).toBeInTheDocument()
      expect(screen.getByTitle("Available on Xbox Series X|S")).toBeInTheDocument()
    })

    it("shows an exclusive badge, not a list, when only one platform is present", () => {
      const game = makeUserGame({
        game: { ...makeUserGame().game, igdb_platforms: ["PC (Microsoft Windows)"] },
      })
      renderModal(game)
      selectTab("About")
      expect(screen.getByText("PC (Microsoft Windows) Exclusive")).toBeInTheDocument()
      expect(screen.queryByTitle("Available on PC (Microsoft Windows)")).not.toBeInTheDocument()
    })

    it("shows a plain list, not an exclusive badge, when the same platform family has multiple entries", () => {
      const game = makeUserGame({
        game: { ...makeUserGame().game, igdb_platforms: ["PlayStation 4", "PlayStation 5"] },
      })
      renderModal(game)
      selectTab("About")
      expect(screen.queryByText(/Exclusive/)).not.toBeInTheDocument()
      expect(screen.getByTitle("Available on PlayStation 4")).toBeInTheDocument()
      expect(screen.getByTitle("Available on PlayStation 5")).toBeInTheDocument()
    })
  })

  it("renders all five status selector buttons", () => {
    renderModal(makeUserGame())
    for (const label of ["Backlog", "Playing", "Played", "Paused", "Abandoned"]) {
      expect(screen.getByRole("button", { name: label })).toBeInTheDocument()
    }
  })

  it("renders game description when present", () => {
    renderModal(makeUserGame())
    selectTab("About")
    expect(screen.getByText("A great game.")).toBeInTheDocument()
  })

  it("shows developer and release year in meta section", () => {
    renderModal(makeUserGame())
    selectTab("About")
    expect(screen.getByText("Valve")).toBeInTheDocument()
    expect(screen.getByText("2013")).toBeInTheDocument()
  })

  it("shows platform-native achievement strip when achievement detail loads", async () => {
    const { getGameAchievements } = await import("@/lib/api")
    vi.mocked(getGameAchievements).mockResolvedValueOnce({
      game_id: 1,
      has_achievement_system: true,
      is_switch_only: false,
      platforms: [
        {
          source_id: 10,
          platform: "steam",
          console_platform: null,
          achievements_unlocked: 5,
          achievements_total: 10,
          completion_pct: 50,
          points_earned: null,
          points_total: null,
          mythic_unlocked: false,
          mythic_unlocked_at: null,
          platinum: 0,
          gold: 0,
          silver: 0,
          bronze: 0,
          rare_count: 1,
          base_unlocked: 0,
          base_total: 0,
          dlc_unlocked: 0,
          dlc_total: 0,
          dlc_sets_count: 0,
          dlc_sets_done: 0,
          base_100: false,
          latest_achievement: null,
          rarest_achievement: null,
          has_set_grouping: false,
          sets: [],
          achievements: [],
        },
      ],
    })
    renderModal(makeUserGame({ achievement_count: 10, achievement_unlocked: 5 }))
    expect(await screen.findByText("Sets / Completion")).toBeInTheDocument()
    expect(screen.getByText("5 / 10")).toBeInTheDocument()
    expect(screen.getByText("50%")).toBeInTheDocument()
  })

  it("clears stale achievement detail and ignores late responses on rapid game switch", async () => {
    const { getGameAchievements } = await import("@/lib/api")
    let resolveGame1!: (val: import("@/types").GameAchievementsDetailResponse) => void
    let resolveGame2!: (val: import("@/types").GameAchievementsDetailResponse) => void
    vi.mocked(getGameAchievements)
      .mockImplementationOnce(() => new Promise((r) => { resolveGame1 = r }))
      .mockImplementationOnce(() => new Promise((r) => { resolveGame2 = r }))

    const game1 = makeUserGame({ id: 1, game: { ...makeUserGame().game, id: 1, name: "Game One" }, achievement_count: 10 })
    const game2 = makeUserGame({ id: 2, game: { ...makeUserGame().game, id: 2, name: "Game Two" }, achievement_count: 5 })

    const { rerender } = render(<GameDetailModal userGame={game1} open={true} onOpenChange={vi.fn()} />)
    rerender(<GameDetailModal userGame={game2} open={true} onOpenChange={vi.fn()} />)

    await act(async () => {
      resolveGame2({
        game_id: 2,
        has_achievement_system: true,
        is_switch_only: false,
        platforms: [
          {
            source_id: 20,
            platform: "xbox",
            console_platform: null,
            achievements_unlocked: 5,
            achievements_total: 5,
            completion_pct: 100,
            points_earned: 1000,
            points_total: 1000,
            mythic_unlocked: true,
            mythic_unlocked_at: "2026-01-10T00:00:00Z",
            platinum: 0,
            gold: 0,
            silver: 0,
            bronze: 0,
            rare_count: 0,
            base_unlocked: 5,
            base_total: 5,
            dlc_unlocked: 0,
            dlc_total: 0,
            dlc_sets_count: 0,
            dlc_sets_done: 0,
            base_100: true,
            latest_achievement: null,
            rarest_achievement: null,
            has_set_grouping: false,
            sets: [],
            achievements: [],
          },
        ],
      })
    })
    expect(await screen.findByText("Mythic Achievement")).toBeInTheDocument()

    await act(async () => {
      resolveGame1({
        game_id: 1,
        has_achievement_system: true,
        is_switch_only: false,
        platforms: [
          {
            source_id: 10,
            platform: "playstation",
            console_platform: "ps5",
            achievements_unlocked: 1,
            achievements_total: 10,
            completion_pct: 10,
            points_earned: null,
            points_total: null,
            mythic_unlocked: false,
            mythic_unlocked_at: null,
            platinum: 0,
            gold: 0,
            silver: 0,
            bronze: 1,
            rare_count: 0,
            base_unlocked: 1,
            base_total: 10,
            dlc_unlocked: 0,
            dlc_total: 0,
            dlc_sets_count: 0,
            dlc_sets_done: 0,
            base_100: false,
            latest_achievement: null,
            rarest_achievement: null,
            has_set_grouping: false,
            sets: [],
            achievements: [],
          },
        ],
      })
    })

    // Late Game 1 PlayStation response must NOT overwrite Game 2's Xbox strip.
    expect(screen.getByText("Mythic Achievement")).toBeInTheDocument()
    expect(screen.queryByText("Platinum Status")).not.toBeInTheDocument()
  })

  it("clicking a status button marks it as active (ring class applied)", async () => {
    renderModal(makeUserGame({ status: "backlog" }))
    const backlogBtn = screen.getByRole("button", { name: "Backlog" })
    await userEvent.click(backlogBtn)
    // After clicking, the Reset to auto button appears (indicating status_locked)
    expect(screen.getByText("Reset to auto")).toBeInTheDocument()
  })

  it("Reset to auto button appears after manually selecting a status", async () => {
    renderModal(makeUserGame({ status: "backlog", status_locked: false }))
    await userEvent.click(screen.getByRole("button", { name: "Played" }))
    expect(screen.getByText("Reset to auto")).toBeInTheDocument()
  })

  it("Reset to auto button clears status lock and auto-detects from playtime", async () => {
    renderModal(makeUserGame({ status: "paused", status_locked: false, playtime_minutes: 0 }))
    // Manually select a different status to trigger the lock
    await userEvent.click(screen.getByRole("button", { name: "Played" }))
    expect(screen.getByText("Reset to auto")).toBeInTheDocument()
    await userEvent.click(screen.getByText("Reset to auto"))
    // Auto-detect: playtime=0 → Backlog; lock disappears
    expect(screen.queryByText("Reset to auto")).not.toBeInTheDocument()
  })

  it("does not show a Save button — status/rating/favorite save automatically", async () => {
    renderModal(makeUserGame())
    expect(screen.queryByRole("button", { name: /^save$/i })).not.toBeInTheDocument()
  })

  it("auto-saves a status change shortly after clicking it, without a button click", async () => {
    const { updateUserGame } = await import("@/lib/api")

    renderModal(makeUserGame())
    await userEvent.click(screen.getByRole("button", { name: "Played" }))

    await waitFor(() => {
      expect(updateUserGame).toHaveBeenCalledWith(1, expect.objectContaining({ status: "played" }))
    }, { timeout: 2000 })
    expect(screen.getByText("Saved")).toBeInTheDocument()
  })

  it("auto-saving a manually selected status sends status_locked: true", async () => {
    const { updateUserGame } = await import("@/lib/api")

    renderModal(makeUserGame({ status: "playing", status_locked: true }))
    await userEvent.click(screen.getByRole("button", { name: "Paused" }))

    await waitFor(() => {
      expect(updateUserGame).toHaveBeenCalledWith(
        1,
        expect.objectContaining({ status: "paused", status_locked: true })
      )
    }, { timeout: 2000 })
  })

  it("auto-saving after Reset to auto sends status_locked: false", async () => {
    // The bug this guards: a save always locked the status server-side, even
    // right after Reset to auto set statusLocked to false locally — the
    // backend never found out, and silently re-locked it.
    const { updateUserGame } = await import("@/lib/api")

    renderModal(makeUserGame({ status: "paused", status_locked: true, playtime_minutes: 0 }))
    await userEvent.click(screen.getByText("Reset to auto"))

    await waitFor(() => {
      expect(updateUserGame).toHaveBeenCalledWith(
        1,
        expect.objectContaining({ status_locked: false })
      )
    }, { timeout: 2000 })
  })

  it("onUpdate callback is called with the result after a successful auto-save", async () => {
    const updatedGame = makeUserGame({ status: "played" })
    const { updateUserGame } = await import("@/lib/api")
    ;(updateUserGame as ReturnType<typeof vi.fn>).mockResolvedValue(updatedGame)

    const { onUpdate } = renderModal(makeUserGame())
    await userEvent.click(screen.getByRole("button", { name: "Played" }))

    await waitFor(() => expect(onUpdate).toHaveBeenCalledWith(updatedGame), { timeout: 2000 })
  })

  it("Favorite button toggles text between Favorite and Favorited", async () => {
    renderModal(makeUserGame({ is_favorite: false }))
    const favBtn = screen.getByTitle(/Mark as favorite/i)
    expect(screen.getByText("Favorite")).toBeInTheDocument()
    await userEvent.click(favBtn)
    expect(screen.getByText("Favorited")).toBeInTheDocument()
  })

  it("auto-saves a favorite toggle", async () => {
    const { updateUserGame } = await import("@/lib/api")

    renderModal(makeUserGame({ is_favorite: false }))
    await userEvent.click(screen.getByTitle(/Mark as favorite/i))

    await waitFor(() => {
      expect(updateUserGame).toHaveBeenCalledWith(1, expect.objectContaining({ is_favorite: true }))
    }, { timeout: 2000 })
  })

  it("Hide button calls updateUserGame with hidden: true and leaves the modal open", async () => {
    const { updateUserGame } = await import("@/lib/api")
    ;(updateUserGame as ReturnType<typeof vi.fn>).mockResolvedValue(makeUserGame({ hidden: true }))

    const { onOpenChange } = renderModal(makeUserGame({ hidden: false }))
    await userEvent.click(screen.getByTitle("Hide from library"))

    await waitFor(() => {
      expect(updateUserGame).toHaveBeenCalledWith(1,
        expect.objectContaining({ hidden: true })
      )
    })
    // Hiding is just another attribute change now — closing is a separate,
    // deliberate action (X / Escape / outside click), same as everything
    // else in this section.
    expect(onOpenChange).not.toHaveBeenCalled()
  })

  it("Unhide button calls updateUserGame with hidden: false", async () => {
    const { updateUserGame } = await import("@/lib/api")
    ;(updateUserGame as ReturnType<typeof vi.fn>).mockResolvedValue(makeUserGame({ hidden: false }))

    renderModal(makeUserGame({ hidden: true }))
    await userEvent.click(screen.getByTitle("Show in library"))

    await waitFor(() => {
      expect(updateUserGame).toHaveBeenCalledWith(1,
        expect.objectContaining({ hidden: false })
      )
    })
  })

  it("Hide button works for an Xbox/PlayStation game with no steam_appid", async () => {
    // steam_appid is null for every non-Steam game in this multi-platform
    // app — a guard that keys off it (rather than game.id, which the API
    // call actually uses) silently blocks the action for all of them.
    const { updateUserGame } = await import("@/lib/api")
    const xboxGame = makeUserGame({
      hidden: false,
      game: { ...makeUserGame().game, steam_appid: null },
    })
    ;(updateUserGame as ReturnType<typeof vi.fn>).mockResolvedValue(makeUserGame({ hidden: true }))

    renderModal(xboxGame)
    await userEvent.click(screen.getByTitle("Hide from library"))

    await waitFor(() => {
      expect(updateUserGame).toHaveBeenCalledWith(1, expect.objectContaining({ hidden: true }))
    })
  })

  it("shows an error toast when hiding fails", async () => {
    const { updateUserGame } = await import("@/lib/api")
    ;(updateUserGame as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("network error"))
    const { toast } = await import("sonner")

    renderModal(makeUserGame({ hidden: false }))
    await userEvent.click(screen.getByTitle("Hide from library"))

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith("Failed to hide game")
    })
  })

  it("auto-save works for an Xbox/PlayStation game with no steam_appid", async () => {
    // Identified by game.id, not steam_appid — Xbox/PlayStation games have
    // no steam_appid at all and must not be blocked from saving.
    const { updateUserGame } = await import("@/lib/api")
    const xboxGame = makeUserGame({
      game: { ...makeUserGame().game, steam_appid: null },
    })
    ;(updateUserGame as ReturnType<typeof vi.fn>).mockResolvedValue(xboxGame)

    renderModal(xboxGame)
    await userEvent.click(screen.getByTitle(/Mark as favorite/i))

    await waitFor(() => {
      expect(updateUserGame).toHaveBeenCalled()
    }, { timeout: 2000 })
  })

  it("clicking a rating star shows the /10 label", async () => {
    renderModal(makeUserGame({ personal_rating: null }))
    // 10 star buttons (★) are rendered
    const stars = screen.getAllByText("★")
    await userEvent.click(stars[6]) // click 7th star → rating = 7
    expect(screen.getByText("7/10")).toBeInTheDocument()
  })

  it("clicking the same star twice resets rating to 0 (toggle off)", async () => {
    // No achievements and no IGDB rating so there's no "/10" text in the DOM other than the star label
    const game = makeUserGame({
      personal_rating: 5,
      achievement_count: 0,
    })
    game.game.igdb_rating = null
    renderModal(game)
    expect(screen.getByText("5/10")).toBeInTheDocument()
    const stars = screen.getAllByText("★")
    await userEvent.click(stars[4]) // 5th star is already 5 → toggles back to 0
    expect(screen.queryByText("5/10")).not.toBeInTheDocument()
  })

  it("auto-saving a deselected rating sends an explicit null, not undefined", async () => {
    // JSON.stringify drops undefined keys entirely — the backend would then
    // see the field as "never sent" and leave the old rating untouched,
    // which is exactly why a cleared rating didn't used to persist.
    const { updateUserGame } = await import("@/lib/api")
    const game = makeUserGame({ personal_rating: 5, achievement_count: 0 })
    game.game.igdb_rating = null
    ;(updateUserGame as ReturnType<typeof vi.fn>).mockResolvedValue(makeUserGame({ personal_rating: null }))

    renderModal(game)
    const stars = screen.getAllByText("★")
    await userEvent.click(stars[4]) // 5th star already selected → deselects to 0

    await waitFor(() => {
      expect(updateUserGame).toHaveBeenCalledWith(
        1,
        expect.objectContaining({ personal_rating: null })
      )
    }, { timeout: 2000 })
    const sentBody = (updateUserGame as ReturnType<typeof vi.fn>).mock.calls[0][1]
    expect("personal_rating" in sentBody).toBe(true)
    expect(sentBody.personal_rating).not.toBeUndefined()
  })

  it("does not render the dialog when open is false", () => {
    renderModal(makeUserGame(), false)
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
  })

  describe("details that do not finish loading", () => {
    // A game whose lookups never answer used to sit on grey placeholders
    // until the modal was closed, however long that took, and never said why.
    afterEach(() => {
      vi.useRealTimers()
    })

    // Library rows say "pending" until both lookups ran.
    const pending = () => makeUserGame({ details_state: "pending" })

    async function neverAnswering() {
      const { apiFetch } = await import("@/lib/api")
      ;(apiFetch as ReturnType<typeof vi.fn>).mockReturnValue(new Promise(() => {}))
    }

    it("shows the loading placeholders at first, with no note", async () => {
      await neverAnswering()
      renderModal(pending())
      expect(screen.getAllByText("Details loading").length).toBeGreaterThan(0)
      expect(screen.queryByText(/taking longer than usual/i)).not.toBeInTheDocument()
    })

    it("after 20 seconds replaces the placeholders with a plain note and a Try again button", async () => {
      vi.useFakeTimers()
      await neverAnswering()
      renderModal(pending())
      selectTab("About")

      await act(async () => {
        vi.advanceTimersByTime(19_000)
      })
      expect(screen.queryByText(/taking longer than usual/i)).not.toBeInTheDocument()

      await act(async () => {
        vi.advanceTimersByTime(1_500)
      })
      expect(screen.getByText(/taking longer than usual/i)).toBeInTheDocument()
      expect(screen.getByRole("button", { name: /try again/i })).toBeInTheDocument()
      expect(screen.queryByText("Details loading")).not.toBeInTheDocument()
    })

    it("does not show the note for a game whose details arrive in time", async () => {
      vi.useFakeTimers()
      const { apiFetch } = await import("@/lib/api")
      const settled = {
        ...makeUserGame().game,
        igdb_enriched_at: new Date().toISOString(),
        hltb_enriched_at: new Date().toISOString(),
      }
      ;(apiFetch as ReturnType<typeof vi.fn>).mockResolvedValue({ game: settled })
      renderModal(pending())
      selectTab("About")

      await act(async () => {
        vi.advanceTimersByTime(30_000)
      })
      expect(screen.queryByText(/taking longer than usual/i)).not.toBeInTheDocument()
    })

    it("stops the placeholders at once when the lookup request itself fails", async () => {
      const { apiFetch } = await import("@/lib/api")
      ;(apiFetch as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("network"))
      renderModal(pending())
      selectTab("About")

      expect(await screen.findByText(/taking longer than usual/i)).toBeInTheDocument()
    })

    it("says plainly that the app gave up when the game's lookup stopped after repeated failures", async () => {
      const base = makeUserGame()
      renderModal(
        makeUserGame({
          details_state: "unavailable",
          game: {
            ...base.game,
            genres: [],
            igdb_enriched_at: new Date().toISOString(),
            hltb_enriched_at: new Date().toISOString(),
            enrichment_state: "gave_up",
          },
        }),
      )
      selectTab("About")
      expect(screen.getByText(/couldn.t load details for this game/i)).toBeInTheDocument()
      expect(screen.getByRole("button", { name: /try again/i })).toBeInTheDocument()
    })

    it("Try again starts the game over and asks for its details again", async () => {
      const { apiFetch, retryEnrichment } = await import("@/lib/api")
      const user = userEvent.setup()
      const base = makeUserGame()
      // First ask fails; the second is still waiting for an answer.
      ;(apiFetch as ReturnType<typeof vi.fn>)
        .mockRejectedValueOnce(new Error("network"))
        .mockReturnValue(new Promise(() => {}))
      ;(retryEnrichment as ReturnType<typeof vi.fn>).mockResolvedValue({
        game_id: 1,
        game: { ...base.game, enrichment_state: "ok" },
      })
      renderModal(pending())
      selectTab("About")

      await user.click(await screen.findByRole("button", { name: /try again/i }))

      await waitFor(() => expect(retryEnrichment).toHaveBeenCalledWith(1))
      await waitFor(() => expect(apiFetch).toHaveBeenCalledTimes(2))
      expect(screen.queryByText(/taking longer than usual/i)).not.toBeInTheDocument()
    })
  })

  describe("background enrichment trigger", () => {
    it("fires when igdb_enriched_at is null even though steam_appid is already set", async () => {
      const { apiFetch } = await import("@/lib/api")
      // makeUserGame()'s default already has steam_appid: 570 and
      // igdb_enriched_at: null — the exact case that was broken before:
      // the old guard only checked steam_appid and never asked for anything else.
      renderModal(makeUserGame())

      await waitFor(() => {
        expect(apiFetch).toHaveBeenCalledWith("/api/catalog/enrich/1", { method: "POST" })
      })
    })

    it("does not fire once all four signals are already populated and fresh", async () => {
      const { apiFetch } = await import("@/lib/api")
      renderModal(
        makeUserGame({
          game: {
            ...makeUserGame().game,
            steam_appid: 570,
            igdb_enriched_at: new Date().toISOString(),
            hltb_enriched_at: new Date().toISOString(),
            steam_tags: ["Souls-like"],
          },
        })
      )

      // Give any effect a chance to run before asserting it didn't.
      await new Promise((r) => setTimeout(r, 0))
      expect(apiFetch).not.toHaveBeenCalled()
    })

    it("does not fire when steam_tags is an empty array (checked, found nothing)", async () => {
      const { apiFetch } = await import("@/lib/api")
      renderModal(
        makeUserGame({
          game: {
            ...makeUserGame().game,
            steam_appid: 570,
            igdb_enriched_at: new Date().toISOString(),
            hltb_enriched_at: new Date().toISOString(),
            steam_tags: [],
          },
        })
      )

      await new Promise((r) => setTimeout(r, 0))
      expect(apiFetch).not.toHaveBeenCalled()
    })

    it("fires again once igdb_enriched_at is older than IGDB_METADATA_STALENESS_DAYS, even with everything else populated", async () => {
      // Mirrors the backend's own periodic refresh (IGDB_METADATA_
      // STALENESS_DAYS, tasks/sync_tasks.py) — a game already fully
      // enriched isn't exempt from this trigger forever, since IGDB's own
      // entry can be edited/expanded after the game was first checked.
      const { apiFetch } = await import("@/lib/api")
      const staleDate = new Date()
      staleDate.setDate(staleDate.getDate() - 91)
      renderModal(
        makeUserGame({
          game: {
            ...makeUserGame().game,
            steam_appid: 570,
            igdb_enriched_at: staleDate.toISOString(),
            hltb_enriched_at: new Date().toISOString(),
            steam_tags: ["Souls-like"],
          },
        })
      )

      await waitFor(() => {
        expect(apiFetch).toHaveBeenCalledWith("/api/catalog/enrich/1", { method: "POST" })
      })
    })

    it("merges the whole returned game into state, not just steam_appid", async () => {
      const { apiFetch } = await import("@/lib/api")
      ;(apiFetch as ReturnType<typeof vi.fn>).mockResolvedValue({
        game: {
          ...makeUserGame().game,
          igdb_enriched_at: "2026-01-01T00:00:00Z",
          hltb_enriched_at: "2026-01-01T00:00:00Z",
          steam_tags: ["Souls-like", "Difficult"],
        },
      })

      renderModal(makeUserGame())

      await waitFor(() => {
        expect(screen.getByText("Souls-like")).toBeInTheDocument()
      })
    })

    it("propagates an enrichment update to the parent's list via onUpdate", async () => {
      // Regression test for a real bug: an update applied only to this
      // modal's own local state looked correct while the modal was open,
      // but the library page's card list never heard about it — closing
      // and reopening the modal re-synced `game` from the still-stale
      // `userGame` prop, making a successful enrichment appear to have
      // "not persisted" even though it was saved server-side.
      const { apiFetch } = await import("@/lib/api")
      ;(apiFetch as ReturnType<typeof vi.fn>).mockResolvedValue({
        game: { ...makeUserGame().game, igdb_enriched_at: "2026-01-01T00:00:00Z" },
      })

      const { onUpdate } = renderModal(makeUserGame())

      await waitFor(() => {
        expect(onUpdate).toHaveBeenCalledWith(
          expect.objectContaining({
            id: 1,
            game: expect.objectContaining({ igdb_enriched_at: "2026-01-01T00:00:00Z" }),
          })
        )
      })
    })

    it("does not fire when only steam_appid is missing and everything else is populated", async () => {
      // Regression test for a live infinite loop: a game IGDB has no Steam
      // mapping for never gets a steam_appid, however many times it's
      // retried — gating the trigger on it kept firing forever. Confirmed
      // live via dozens of repeated POSTs to the same endpoint in server logs.
      const { apiFetch } = await import("@/lib/api")
      renderModal(
        makeUserGame({
          game: {
            ...makeUserGame().game,
            steam_appid: null,
            igdb_id: 220508,
            igdb_enriched_at: new Date().toISOString(),
            hltb_enriched_at: new Date().toISOString(),
            steam_tags: [],
          },
        })
      )

      await new Promise((r) => setTimeout(r, 0))
      expect(apiFetch).not.toHaveBeenCalled()
    })

    it("does not keep refiring when a response's steam_tags array is a fresh reference each time", async () => {
      // The other half of the same regression: even for a game that DOES
      // need enrichment, once a response fully populates all three gated
      // signals, the effect must not re-fire just because the merged
      // `game` object (and its nested steam_tags array) is a new reference.
      const { apiFetch } = await import("@/lib/api")
      ;(apiFetch as ReturnType<typeof vi.fn>).mockResolvedValue({
        game: {
          ...makeUserGame().game,
          igdb_enriched_at: new Date().toISOString(),
          hltb_enriched_at: new Date().toISOString(),
          steam_tags: [], // a fresh [] instance every time this mock resolves
        },
      })

      renderModal(makeUserGame())

      await waitFor(() => {
        expect(apiFetch).toHaveBeenCalledTimes(1)
      })
      // Give any further (incorrect) effect re-run a chance to fire.
      await new Promise((r) => setTimeout(r, 50))
      expect(apiFetch).toHaveBeenCalledTimes(1)
    })

    it("a slow response for a game the user has since navigated away from does not overwrite the currently open game", async () => {
      const { apiFetch } = await import("@/lib/api")
      let resolveFirst: (value: unknown) => void
      ;(apiFetch as ReturnType<typeof vi.fn>).mockImplementationOnce(
        () => new Promise((resolve) => { resolveFirst = resolve })
      )

      const gameA = makeUserGame({ id: 1, game: { ...makeUserGame().game, id: 1, name: "Game A" } })
      const gameB = makeUserGame({
        id: 2,
        game: {
          ...makeUserGame().game,
          id: 2,
          name: "Game B",
          igdb_enriched_at: "2026-01-01T00:00:00Z",
          hltb_enriched_at: "2026-01-01T00:00:00Z",
          steam_tags: ["Already enriched"],
        },
      })

      const { rerender } = render(
        <GameDetailModal userGame={gameA} open={true} onOpenChange={vi.fn()} />
      )
      await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/api/catalog/enrich/1", { method: "POST" }))

      // User switches to a different, already-enriched game before Game A's
      // request resolves.
      rerender(<GameDetailModal userGame={gameB} open={true} onOpenChange={vi.fn()} />)
      expect(screen.getByText("Game B")).toBeInTheDocument()

      // Game A's slow response finally arrives.
      resolveFirst!({ game: { ...gameA.game, name: "Game A (enriched)" } })
      await new Promise((r) => setTimeout(r, 0))

      // Game B must still be what's displayed — not overwritten by Game A's stale response.
      expect(screen.getByText("Game B")).toBeInTheDocument()
      expect(screen.queryByText("Game A (enriched)")).not.toBeInTheDocument()
    })

    it("shows a toast when IGDB genuinely has no match for the game", async () => {
      const { apiFetch } = await import("@/lib/api")
      const { toast } = await import("sonner")
      ;(apiFetch as ReturnType<typeof vi.fn>).mockResolvedValue({
        igdb_status: "no_match",
        game: { ...makeUserGame().game, igdb_enriched_at: "2026-01-01T00:00:00Z" },
      })

      renderModal(makeUserGame({ game: { ...makeUserGame().game, name: "Obscure Game" } }))

      await waitFor(() => {
        expect(toast).toHaveBeenCalledWith(expect.stringContaining("Obscure Game"))
      })
    })

    it("does not toast when IGDB finds a match", async () => {
      const { apiFetch } = await import("@/lib/api")
      const { toast } = await import("sonner")
      ;(apiFetch as ReturnType<typeof vi.fn>).mockResolvedValue({
        igdb_status: "matched",
        game: { ...makeUserGame().game, igdb_enriched_at: "2026-01-01T00:00:00Z" },
      })

      renderModal(makeUserGame())

      await waitFor(() => expect(apiFetch).toHaveBeenCalled())
      await new Promise((r) => setTimeout(r, 0))
      expect(toast).not.toHaveBeenCalled()
    })

    it("shows an error toast when the enrichment request itself fails", async () => {
      const { apiFetch } = await import("@/lib/api")
      const { toast } = await import("sonner")
      ;(apiFetch as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("network error"))

      renderModal(makeUserGame({ game: { ...makeUserGame().game, name: "Flaky Game" } }))

      await waitFor(() => {
        expect(toast.error).toHaveBeenCalledWith(expect.stringContaining("Flaky Game"))
      })
    })
  })

  describe("HowLongToBeat not-found message", () => {
    it("shows a message when HLTB was checked and found nothing", () => {
      renderModal(
        makeUserGame({
          game: {
            ...makeUserGame().game,
            hltb_enriched_at: "2026-01-01T00:00:00Z",
            hltb_main: null,
            hltb_extra: null,
            hltb_completionist: null,
          },
        })
      )
      selectTab("About")

      expect(screen.getByText(/not found on howlongtobeat/i)).toBeInTheDocument()
    })

    it("does not show the message when HLTB times are present", () => {
      renderModal(
        makeUserGame({
          game: {
            ...makeUserGame().game,
            hltb_enriched_at: "2026-01-01T00:00:00Z",
            hltb_main: 12.5,
          },
        })
      )
      selectTab("About")

      expect(screen.queryByText(/not found on howlongtobeat/i)).not.toBeInTheDocument()
    })

    it("does not show the message when HLTB has not been checked yet", () => {
      renderModal(
        makeUserGame({
          game: {
            ...makeUserGame().game,
            hltb_enriched_at: null,
            hltb_main: null,
            hltb_extra: null,
            hltb_completionist: null,
          },
        })
      )
      selectTab("About")

      expect(screen.queryByText(/not found on howlongtobeat/i)).not.toBeInTheDocument()
    })

    it("shows a distinct message when HLTB has the game but no submitted times", () => {
      // A game can be listed on HLTB (a confident title match) with no
      // completion times submitted yet — "Not found on HowLongToBeat"
      // reads as "this game isn't on HLTB at all", which would be wrong
      // here.
      renderModal(
        makeUserGame({
          game: {
            ...makeUserGame().game,
            hltb_enriched_at: "2026-01-01T00:00:00Z",
            hltb_main: null,
            hltb_extra: null,
            hltb_completionist: null,
            hltb_listed_no_data: true,
          },
        })
      )
      selectTab("About")

      expect(screen.getByText(/listed on howlongtobeat, but no completion times/i)).toBeInTheDocument()
      expect(screen.queryByText(/^not found on howlongtobeat/i)).not.toBeInTheDocument()
    })
  })

  describe("Co-Op HLTB stat", () => {
    // A co-op/multiplayer game (an MMO, say) can have a real 56h under
    // HLTB's "Co-Op" category, with every single-player field (Main
    // Story, Main + Extra, Completionist) empty.
    it("shows the Co-Op time in the Main Story slot when there's no single-player time", () => {
      renderModal(
        makeUserGame({
          game: {
            ...makeUserGame().game,
            hltb_enriched_at: "2026-01-01T00:00:00Z",
            hltb_main: null,
            hltb_extra: null,
            hltb_completionist: null,
            hltb_coop: 56.13,
          },
        })
      )
      selectTab("About")

      expect(screen.getByText("Co-Op")).toBeInTheDocument()
      expect(screen.getByText("56.1h")).toBeInTheDocument()
      expect(screen.queryByText("Main Story")).not.toBeInTheDocument()
    })

    it("prefers Main Story over Co-Op when both are present", () => {
      renderModal(
        makeUserGame({
          game: { ...makeUserGame().game, hltb_main: 20.0, hltb_coop: 56.13 },
        })
      )
      selectTab("About")

      expect(screen.getByText("Main Story")).toBeInTheDocument()
      expect(screen.queryByText("Co-Op")).not.toBeInTheDocument()
    })

    it("does not show the not-found caption when only Co-Op time is present", () => {
      renderModal(
        makeUserGame({
          game: {
            ...makeUserGame().game,
            hltb_enriched_at: "2026-01-01T00:00:00Z",
            hltb_main: null,
            hltb_extra: null,
            hltb_completionist: null,
            hltb_coop: 56.13,
          },
        })
      )
      selectTab("About")

      expect(screen.queryByText(/not found on howlongtobeat/i)).not.toBeInTheDocument()
      expect(screen.queryByText(/listed on howlongtobeat, but no completion times/i)).not.toBeInTheDocument()
    })
  })

  describe("Recheck HLTB link", () => {
    function makeStuckGame(overrides: Partial<UserGame> = {}) {
      return makeUserGame({
        game: {
          ...makeUserGame().game,
          igdb_enriched_at: "2026-01-01T00:00:00Z",
          hltb_enriched_at: "2026-01-01T00:00:00Z",
          hltb_main: null,
          hltb_extra: null,
          hltb_completionist: null,
          steam_tags: [],
        },
        ...overrides,
      })
    }

    it("shows a Recheck link next to the not-found message", () => {
      renderModal(makeStuckGame())
      selectTab("About")
      expect(screen.getByRole("button", { name: /recheck/i })).toBeInTheDocument()
    })

    it("does not show a Recheck link when HLTB has not been checked yet", () => {
      renderModal(
        makeUserGame({
          game: { ...makeUserGame().game, hltb_enriched_at: null, steam_tags: [] },
        })
      )
      selectTab("About")
      expect(screen.queryByRole("button", { name: /recheck/i })).not.toBeInTheDocument()
    })

    it("clicking Recheck calls recheckHltb with the game id and updates the stat boxes on success", async () => {
      const { recheckHltb } = await import("@/lib/api")
      ;(recheckHltb as ReturnType<typeof vi.fn>).mockResolvedValue({
        status: "matched",
        game_id: 1,
        game: { ...makeStuckGame().game, hltb_main: 12.5 },
      })

      renderModal(makeStuckGame())
      selectTab("About")
      await userEvent.click(screen.getByRole("button", { name: /recheck/i }))

      await waitFor(() => {
        expect(recheckHltb).toHaveBeenCalledWith(1)
        expect(screen.queryByText(/not found on howlongtobeat/i)).not.toBeInTheDocument()
      })
    })

    it("propagates a successful recheck to the parent's list via onUpdate", async () => {
      // Regression test for a real bug: recheckHltb updated this modal's
      // own local state only — the library card and a future reopen both
      // kept showing the pre-recheck (empty) HLTB data, because nothing
      // told the parent's list this game had changed.
      const { recheckHltb } = await import("@/lib/api")
      ;(recheckHltb as ReturnType<typeof vi.fn>).mockResolvedValue({
        status: "matched",
        game_id: 1,
        game: { ...makeStuckGame().game, hltb_main: 12.5 },
      })

      const { onUpdate } = renderModal(makeStuckGame())
      selectTab("About")
      await userEvent.click(screen.getByRole("button", { name: /recheck/i }))

      await waitFor(() => {
        expect(onUpdate).toHaveBeenCalledWith(
          expect.objectContaining({
            id: 1,
            game: expect.objectContaining({ hltb_main: 12.5 }),
          })
        )
      })
    })

    it("shows a success toast when a recheck finds times", async () => {
      const { recheckHltb } = await import("@/lib/api")
      const { toast } = await import("sonner")
      ;(recheckHltb as ReturnType<typeof vi.fn>).mockResolvedValue({
        status: "matched",
        game_id: 1,
        game: { ...makeStuckGame().game, hltb_main: 12.5 },
      })

      renderModal(makeStuckGame({ game: { ...makeStuckGame().game, name: "Stray" } }))
      selectTab("About")
      await userEvent.click(screen.getByRole("button", { name: /recheck/i }))

      await waitFor(() => {
        expect(toast.success).toHaveBeenCalledWith(expect.stringContaining("Stray"))
      })
    })

    it("keeps the not-found message and informs the user when a recheck still finds nothing", async () => {
      const { recheckHltb } = await import("@/lib/api")
      const { toast } = await import("sonner")
      ;(recheckHltb as ReturnType<typeof vi.fn>).mockResolvedValue({
        status: "no_match",
        game_id: 1,
        game: { ...makeStuckGame().game },
      })

      renderModal(makeStuckGame())
      selectTab("About")
      await userEvent.click(screen.getByRole("button", { name: /recheck/i }))

      await waitFor(() => {
        expect(toast).toHaveBeenCalledWith(expect.stringContaining("Still nothing"))
        expect(screen.getByText(/not found on howlongtobeat/i)).toBeInTheDocument()
      })
    })

    it("shows a distinct toast and caption when a recheck finds the game listed but with no times", async () => {
      // A "listed_no_data" result must not be told to the user the same
      // way as a genuine no_match — HLTB can have the game listed, just
      // nothing submitted yet.
      const { recheckHltb } = await import("@/lib/api")
      const { toast } = await import("sonner")
      ;(recheckHltb as ReturnType<typeof vi.fn>).mockResolvedValue({
        status: "listed_no_data",
        game_id: 1,
        game: { ...makeStuckGame().game, hltb_listed_no_data: true },
      })

      renderModal(makeStuckGame({ game: { ...makeStuckGame().game, name: "MUDANG: Two Hearts" } }))
      selectTab("About")
      await userEvent.click(screen.getByRole("button", { name: /recheck/i }))

      await waitFor(() => {
        expect(toast).toHaveBeenCalledWith(expect.stringContaining("no completion times have been submitted"))
        expect(screen.getByText(/listed on howlongtobeat, but no completion times/i)).toBeInTheDocument()
      })
    })

    it("shows an error toast when the recheck request itself fails", async () => {
      const { recheckHltb } = await import("@/lib/api")
      const { toast } = await import("sonner")
      ;(recheckHltb as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("network error"))

      renderModal(makeStuckGame())
      selectTab("About")
      await userEvent.click(screen.getByRole("button", { name: /recheck/i }))

      await waitFor(() => {
        expect(toast.error).toHaveBeenCalledWith(expect.stringContaining("Couldn't recheck"))
      })
    })
  })

  describe("Manual HLTB match", () => {
    function makeStuckGame(overrides: Partial<UserGame> = {}) {
      return makeUserGame({
        game: {
          ...makeUserGame().game,
          igdb_enriched_at: "2026-01-01T00:00:00Z",
          hltb_enriched_at: "2026-01-01T00:00:00Z",
          hltb_main: null,
          hltb_extra: null,
          hltb_completionist: null,
          hltb_listed_no_data: false,
          steam_tags: [],
        },
        ...overrides,
      })
    }

    it("shows a 'Paste a link instead' option next to the not-found message", () => {
      renderModal(makeStuckGame())
      selectTab("About")
      expect(screen.getByRole("button", { name: /paste a link instead/i })).toBeInTheDocument()
    })

    it("does not offer a manual link when HLTB is already correctly matched with nothing submitted yet", () => {
      // A manual match wouldn't help here — the automatic search already
      // found the right listing, it just has no hours yet.
      renderModal(makeStuckGame({ game: { ...makeStuckGame().game, hltb_listed_no_data: true } }))
      selectTab("About")
      expect(screen.queryByRole("button", { name: /paste a link instead/i })).not.toBeInTheDocument()
    })

    it("reveals a link input when clicked", async () => {
      renderModal(makeStuckGame())
      selectTab("About")
      await userEvent.click(screen.getByRole("button", { name: /paste a link instead/i }))
      expect(screen.getByPlaceholderText(/howlongtobeat\.com/i)).toBeInTheDocument()
    })

    it("submitting a link calls manualHltbMatch and updates the stat boxes on success", async () => {
      // The escape hatch for a game HLTB lists under a genuinely
      // different title: a search can find the real listing, but only at
      // too low a similarity to accept automatically without risking a
      // match to a different numbered entry in the same series.
      const { manualHltbMatch } = await import("@/lib/api")
      ;(manualHltbMatch as ReturnType<typeof vi.fn>).mockResolvedValue({
        game: { ...makeStuckGame().game, hltb_main: 21.36, hltb_extra: 28.34, hltb_completionist: 35.96 },
      })

      renderModal(makeStuckGame())
      selectTab("About")
      await userEvent.click(screen.getByRole("button", { name: /paste a link instead/i }))
      await userEvent.type(screen.getByPlaceholderText(/howlongtobeat\.com/i), "https://howlongtobeat.com/game/99305")
      await userEvent.click(screen.getByRole("button", { name: /^match$/i }))

      await waitFor(() => {
        expect(manualHltbMatch).toHaveBeenCalledWith(1, "https://howlongtobeat.com/game/99305")
        expect(screen.getByText("21.4h")).toBeInTheDocument()
        expect(screen.queryByText(/not found on howlongtobeat/i)).not.toBeInTheDocument()
      })
    })

    it("propagates a successful match to the parent's list via onUpdate", async () => {
      const { manualHltbMatch } = await import("@/lib/api")
      ;(manualHltbMatch as ReturnType<typeof vi.fn>).mockResolvedValue({
        game: { ...makeStuckGame().game, hltb_main: 21.36 },
      })

      const { onUpdate } = renderModal(makeStuckGame())
      selectTab("About")
      await userEvent.click(screen.getByRole("button", { name: /paste a link instead/i }))
      await userEvent.type(screen.getByPlaceholderText(/howlongtobeat\.com/i), "https://howlongtobeat.com/game/99305")
      await userEvent.click(screen.getByRole("button", { name: /^match$/i }))

      await waitFor(() => {
        expect(onUpdate).toHaveBeenCalledWith(
          expect.objectContaining({ id: 1, game: expect.objectContaining({ hltb_main: 21.36 }) })
        )
      })
    })

    it("submits on Enter without clicking Match", async () => {
      const { manualHltbMatch } = await import("@/lib/api")
      ;(manualHltbMatch as ReturnType<typeof vi.fn>).mockResolvedValue({
        game: { ...makeStuckGame().game, hltb_main: 21.36 },
      })

      renderModal(makeStuckGame())
      selectTab("About")
      await userEvent.click(screen.getByRole("button", { name: /paste a link instead/i }))
      await userEvent.type(screen.getByPlaceholderText(/howlongtobeat\.com/i), "https://howlongtobeat.com/game/99305{Enter}")

      await waitFor(() => {
        expect(manualHltbMatch).toHaveBeenCalledWith(1, "https://howlongtobeat.com/game/99305")
      })
    })

    it("shows an error toast when the link doesn't resolve", async () => {
      const { manualHltbMatch } = await import("@/lib/api")
      const { toast } = await import("sonner")
      ;(manualHltbMatch as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("bad link"))

      renderModal(makeStuckGame())
      selectTab("About")
      await userEvent.click(screen.getByRole("button", { name: /paste a link instead/i }))
      await userEvent.type(screen.getByPlaceholderText(/howlongtobeat\.com/i), "not a real link")
      await userEvent.click(screen.getByRole("button", { name: /^match$/i }))

      await waitFor(() => {
        expect(toast.error).toHaveBeenCalledWith(expect.stringContaining("Couldn't match that link"))
      })
    })

    it("Cancel hides the input without submitting", async () => {
      const { manualHltbMatch } = await import("@/lib/api")

      renderModal(makeStuckGame())
      selectTab("About")
      await userEvent.click(screen.getByRole("button", { name: /paste a link instead/i }))
      await userEvent.type(screen.getByPlaceholderText(/howlongtobeat\.com/i), "https://howlongtobeat.com/game/99305")
      await userEvent.click(screen.getByRole("button", { name: /cancel/i }))

      expect(screen.queryByPlaceholderText(/howlongtobeat\.com/i)).not.toBeInTheDocument()
      expect(manualHltbMatch).not.toHaveBeenCalled()
    })
  })

  describe("Recheck IGDB match", () => {
    function makeUnratedGame(overrides: Partial<UserGame> = {}) {
      return makeUserGame({
        game: {
          ...makeUserGame().game,
          igdb_enriched_at: "2026-01-01T00:00:00Z",
          igdb_rating: null,
          igdb_aggregated_rating: null, // a critic score alone also counts as "rated" now
          hltb_enriched_at: "2026-01-01T00:00:00Z",
          hltb_main: 12.5, // keeps the HLTB caption from also appearing in these tests
        },
        ...overrides,
      })
    }

    it("shows a Recheck match link when IGDB has no rating", () => {
      renderModal(makeUnratedGame())
      selectTab("About")
      expect(screen.getByRole("button", { name: /recheck match/i })).toBeInTheDocument()
    })

    it("does not show the link when IGDB has not been checked yet", () => {
      renderModal(makeUnratedGame({ game: { ...makeUnratedGame().game, igdb_enriched_at: null } }))
      selectTab("About")
      expect(screen.queryByRole("button", { name: /recheck match/i })).not.toBeInTheDocument()
    })

    it("does not show the link once a rating is present", () => {
      renderModal(makeUnratedGame({ game: { ...makeUnratedGame().game, igdb_rating: 85 } }))
      selectTab("About")
      expect(screen.queryByRole("button", { name: /recheck match/i })).not.toBeInTheDocument()
    })

    it("clicking Recheck match calls recheckIgdb and updates the rating on success", async () => {
      const { recheckIgdb } = await import("@/lib/api")
      ;(recheckIgdb as ReturnType<typeof vi.fn>).mockResolvedValue({
        status: "matched",
        game_id: 1,
        game: { ...makeUnratedGame().game, igdb_rating: 89.78 },
      })

      renderModal(makeUnratedGame())
      selectTab("About")
      await userEvent.click(screen.getByRole("button", { name: /recheck match/i }))

      await waitFor(() => {
        expect(recheckIgdb).toHaveBeenCalledWith(1)
        expect(screen.getByText("90/100")).toBeInTheDocument()
      })
    })

    it("does not claim success when the recheck confirms the same match and it's still unrated", async () => {
      // A game can be confidently matched (igdb_id present, genres/tags/
      // developer all correct) but IGDB simply has no rating for it —
      // clicking Recheck re-confirms the exact same match, so wording
      // like "Refreshed IGDB match" would wrongly imply something had
      // been fixed, when nothing had changed at all.
      const { recheckIgdb } = await import("@/lib/api")
      const { toast } = await import("sonner")
      ;(recheckIgdb as ReturnType<typeof vi.fn>).mockResolvedValue({
        status: "matched",
        game_id: 1,
        game: { ...makeUnratedGame().game, igdb_id: 291150 },
      })

      renderModal(makeUnratedGame({ game: { ...makeUnratedGame().game, igdb_id: 291150 } }))
      selectTab("About")
      await userEvent.click(screen.getByRole("button", { name: /recheck match/i }))

      await waitFor(() => {
        expect(toast).toHaveBeenCalledWith(expect.stringContaining("still matched the same way"))
      })
      expect(toast.success).not.toHaveBeenCalled()
    })

    it("propagates a successful recheck to the parent's list via onUpdate", async () => {
      // A game can match via steam_appid to an IGDB placeholder entry
      // with no rating — the same "update never reaches the library
      // list" gap the HLTB Recheck link had (see the applyGameUpdate
      // tests above).
      const { recheckIgdb } = await import("@/lib/api")
      ;(recheckIgdb as ReturnType<typeof vi.fn>).mockResolvedValue({
        status: "matched",
        game_id: 1,
        game: { ...makeUnratedGame().game, igdb_rating: 89.78 },
      })

      const { onUpdate } = renderModal(makeUnratedGame())
      selectTab("About")
      await userEvent.click(screen.getByRole("button", { name: /recheck match/i }))

      await waitFor(() => {
        expect(onUpdate).toHaveBeenCalledWith(
          expect.objectContaining({
            id: 1,
            game: expect.objectContaining({ igdb_rating: 89.78 }),
          })
        )
      })
    })

    it("shows a toast when there's still no confident match", async () => {
      const { recheckIgdb } = await import("@/lib/api")
      const { toast } = await import("sonner")
      ;(recheckIgdb as ReturnType<typeof vi.fn>).mockResolvedValue({
        status: "no_match",
        game_id: 1,
        game: { ...makeUnratedGame().game },
      })

      renderModal(makeUnratedGame({ game: { ...makeUnratedGame().game, name: "Obscure Title" } }))
      selectTab("About")
      await userEvent.click(screen.getByRole("button", { name: /recheck match/i }))

      await waitFor(() => {
        expect(toast).toHaveBeenCalledWith(expect.stringContaining("No confident IGDB match"))
      })
    })

    it("shows an error toast when the recheck request itself fails", async () => {
      const { recheckIgdb } = await import("@/lib/api")
      const { toast } = await import("sonner")
      ;(recheckIgdb as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("network error"))

      renderModal(makeUnratedGame())
      selectTab("About")
      await userEvent.click(screen.getByRole("button", { name: /recheck match/i }))

      await waitFor(() => {
        expect(toast.error).toHaveBeenCalledWith(expect.stringContaining("Couldn't recheck"))
      })
    })

    it("falls back to the critic score when IGDB has no user rating yet", () => {
      // Real case: a small/newer title (e.g. Ballionaire on IGDB) can carry
      // a critic ("aggregated") rating well before it accumulates enough
      // IGDB user votes for a community rating — that's not "unrated".
      renderModal(makeUnratedGame({ game: { ...makeUnratedGame().game, igdb_aggregated_rating: 76.6 } }))
      selectTab("About")

      expect(screen.getByText("77/100")).toBeInTheDocument()
      expect(screen.getByText("IGDB Crit.")).toBeInTheDocument()
      expect(screen.queryByRole("button", { name: /recheck match/i })).not.toBeInTheDocument()
    })
  })

  describe("Ownership format toggle", () => {
    // No sync provider can report digital vs physical on its own — this is
    // a manual correction, available for any owned game on any platform.
    it("shows a pill per source with its platform and format", () => {
      renderModal(makeUserGame({
        sources: [
          { id: 11, platform: "ps5", format: "digital" },
          { id: 12, platform: "steam", format: "digital" },
        ],
      }))

      expect(screen.getByRole("button", { name: "PS5 · Digital" })).toBeInTheDocument()
      expect(screen.getByRole("button", { name: "Steam · Digital" })).toBeInTheDocument()
    })

    it("does not show the ownership row for a catalog-only game", () => {
      // gameOnly-mode games have no userGame/sources at all.
      const onOpenChange = vi.fn()
      render(
        <GameDetailModal
          game={makeUserGame().game}
          open={true}
          onOpenChange={onOpenChange}
        />
      )

      expect(screen.queryByText(/Digital/i)).not.toBeInTheDocument()
      expect(screen.queryByText(/Physical/i)).not.toBeInTheDocument()
    })

    it("clicking a digital pill marks it physical", async () => {
      const { updateSourceFormat } = await import("@/lib/api")
      ;(updateSourceFormat as ReturnType<typeof vi.fn>).mockResolvedValue({
        ...makeUserGame(),
        sources: [{ id: 11, platform: "ps5", format: "physical" }],
      })

      renderModal(makeUserGame({ sources: [{ id: 11, platform: "ps5", format: "digital" }] }))
      await userEvent.click(screen.getByRole("button", { name: /PS5.*Digital/i }))

      expect(updateSourceFormat).toHaveBeenCalledWith(11, "physical")
      await waitFor(() => {
        expect(screen.getByRole("button", { name: /PS5.*Physical/i })).toBeInTheDocument()
      })
    })

    it("clicking a physical pill marks it digital", async () => {
      const { updateSourceFormat } = await import("@/lib/api")
      ;(updateSourceFormat as ReturnType<typeof vi.fn>).mockResolvedValue({
        ...makeUserGame(),
        sources: [{ id: 11, platform: "ps4", format: "digital" }],
      })

      renderModal(makeUserGame({ sources: [{ id: 11, platform: "ps4", format: "physical" }] }))
      await userEvent.click(screen.getByRole("button", { name: /PS4.*Physical/i }))

      expect(updateSourceFormat).toHaveBeenCalledWith(11, "digital")
      await waitFor(() => {
        expect(screen.getByRole("button", { name: /PS4.*Digital/i })).toBeInTheDocument()
      })
    })

    it("propagates the update to the parent's list via onUpdate", async () => {
      const { updateSourceFormat } = await import("@/lib/api")
      const updated = { ...makeUserGame(), sources: [{ id: 11, platform: "ps5", format: "physical" }] }
      ;(updateSourceFormat as ReturnType<typeof vi.fn>).mockResolvedValue(updated)

      const { onUpdate } = renderModal(makeUserGame({ sources: [{ id: 11, platform: "ps5", format: "digital" }] }))
      await userEvent.click(screen.getByRole("button", { name: /PS5.*Digital/i }))

      await waitFor(() => {
        expect(onUpdate).toHaveBeenCalledWith(updated)
      })
    })

    it("shows an error toast when the update fails", async () => {
      const { updateSourceFormat } = await import("@/lib/api")
      const { toast } = await import("sonner")
      ;(updateSourceFormat as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("conflict"))

      renderModal(makeUserGame({ sources: [{ id: 11, platform: "ps5", format: "digital" }] }))
      await userEvent.click(screen.getByRole("button", { name: /PS5.*Digital/i }))

      await waitFor(() => {
        expect(toast.error).toHaveBeenCalledWith(expect.stringContaining("PS5"))
      })
      // The pill stays in its original state — the failed request must not
      // have been applied optimistically.
      expect(screen.getByRole("button", { name: /PS5.*Digital/i })).toBeInTheDocument()
    })
  })

  describe("Add another copy", () => {
    // A title can genuinely be owned three separate ways at once (Steam
    // digital, PS4 physical, PS4 digital) — the format toggle alone can
    // only flip an existing pill, it can't create a new one.
    it("shows an Add another copy button for a library game", () => {
      renderModal(makeUserGame({ sources: [{ id: 11, platform: "steam", format: "digital" }] }))

      expect(screen.getByRole("button", { name: /add another copy/i })).toBeInTheDocument()
    })

    it("does not show it for a catalog-only game", () => {
      render(
        <GameDetailModal
          game={makeUserGame().game}
          open={true}
          onOpenChange={vi.fn()}
        />
      )

      expect(screen.queryByRole("button", { name: /add another copy/i })).not.toBeInTheDocument()
    })

    it("reveals a platform/format form when clicked", async () => {
      renderModal(makeUserGame({ sources: [] }))

      await userEvent.click(screen.getByRole("button", { name: /add another copy/i }))

      expect(screen.getByRole("button", { name: /^add$/i })).toBeInTheDocument()
      expect(screen.getByRole("button", { name: /cancel/i })).toBeInTheDocument()
    })

    it("does not offer generic PlayStation as a platform to add — only specific consoles", async () => {
      // Regression coverage: picking generic "PlayStation" here is what
      // produced a confusing "PlayStation · Physical" pill sitting
      // alongside "PS5 · Physical" — the console breakdown exists
      // precisely so a manual entry never has to fall back to the vague
      // account-level bucket.
      renderModal(makeUserGame({ sources: [] }))

      await userEvent.click(screen.getByRole("button", { name: /add another copy/i }))

      const options = screen.getAllByRole("option").map((o) => o.textContent)
      expect(options).not.toContain("PlayStation")
      expect(options).toEqual(expect.arrayContaining(["PS5", "PS4", "PS3", "PS2", "PS1"]))
    })

    it("cancel hides the form without submitting anything", async () => {
      const { addSource } = await import("@/lib/api")
      renderModal(makeUserGame({ sources: [] }))

      await userEvent.click(screen.getByRole("button", { name: /add another copy/i }))
      await userEvent.click(screen.getByRole("button", { name: /cancel/i }))

      expect(screen.queryByRole("button", { name: /^add$/i })).not.toBeInTheDocument()
      expect(addSource).not.toHaveBeenCalled()
    })

    it("submitting calls addSource with the game id, chosen platform and format", async () => {
      const { addSource } = await import("@/lib/api")
      const ug = makeUserGame({ sources: [] })
      ;(addSource as ReturnType<typeof vi.fn>).mockResolvedValue({
        ...ug,
        sources: [{ id: 21, platform: "ps4", format: "physical" }],
      })

      renderModal(ug)
      await userEvent.click(screen.getByRole("button", { name: /add another copy/i }))
      await userEvent.selectOptions(screen.getByDisplayValue("Steam"), "ps4")
      await userEvent.click(screen.getByRole("button", { name: /^add$/i }))

      await waitFor(() => {
        expect(addSource).toHaveBeenCalledWith(1, "ps4", "physical")
      })
    })

    it("adds a new pill and closes the form on success", async () => {
      const { addSource } = await import("@/lib/api")
      const ug = makeUserGame({ sources: [{ id: 11, platform: "steam", format: "digital" }] })
      ;(addSource as ReturnType<typeof vi.fn>).mockResolvedValue({
        ...ug,
        sources: [
          { id: 11, platform: "steam", format: "digital" },
          { id: 22, platform: "ps4", format: "physical" },
        ],
      })

      renderModal(ug)
      await userEvent.click(screen.getByRole("button", { name: /add another copy/i }))
      await userEvent.click(screen.getByRole("button", { name: /^add$/i }))

      await waitFor(() => {
        expect(screen.getByRole("button", { name: "PS4 · Physical" })).toBeInTheDocument()
        expect(screen.getByRole("button", { name: "Steam · Digital" })).toBeInTheDocument()
        expect(screen.queryByRole("button", { name: /^add$/i })).not.toBeInTheDocument()
      })
    })

    it("propagates the update to the parent's list via onUpdate", async () => {
      const { addSource } = await import("@/lib/api")
      const ug = makeUserGame({ sources: [] })
      const updated = { ...ug, sources: [{ id: 22, platform: "ps5", format: "digital" }] }
      ;(addSource as ReturnType<typeof vi.fn>).mockResolvedValue(updated)

      const { onUpdate } = renderModal(ug)
      await userEvent.click(screen.getByRole("button", { name: /add another copy/i }))
      await userEvent.click(screen.getByRole("button", { name: /^add$/i }))

      await waitFor(() => {
        expect(onUpdate).toHaveBeenCalledWith(updated)
      })
    })

    it("shows an error toast and keeps the form open when the request fails", async () => {
      const { addSource } = await import("@/lib/api")
      const { toast } = await import("sonner")
      ;(addSource as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("conflict"))

      renderModal(makeUserGame({ sources: [] }))
      await userEvent.click(screen.getByRole("button", { name: /add another copy/i }))
      await userEvent.click(screen.getByRole("button", { name: /^add$/i }))

      await waitFor(() => {
        expect(toast.error).toHaveBeenCalledWith(expect.stringContaining("Couldn't add"))
      })
      expect(screen.getByRole("button", { name: /^add$/i })).toBeInTheDocument()
    })
  })

  describe("Remove a copy", () => {
    // Toggling a source's format (PATCH) fails with a collision error
    // when the target format already exists as its own source — the
    // actual intent can be to remove the copy no longer owned, which
    // nothing supported until now.
    it("does not show a remove control when it is the game's only source", () => {
      renderModal(makeUserGame({ sources: [{ id: 11, platform: "steam", format: "digital" }] }))

      expect(screen.queryByRole("button", { name: /remove steam digital copy/i })).not.toBeInTheDocument()
    })

    it("shows a remove control on every pill once there are two or more sources", () => {
      renderModal(makeUserGame({
        sources: [
          { id: 11, platform: "steam", format: "digital" },
          { id: 12, platform: "ps4", format: "physical" },
        ],
      }))

      expect(screen.getByRole("button", { name: /remove steam digital copy/i })).toBeInTheDocument()
      expect(screen.getByRole("button", { name: /remove ps4 physical copy/i })).toBeInTheDocument()
    })

    it("opens an in-app confirm dialog instead of the browser's native one", async () => {
      const confirmSpy = vi.spyOn(window, "confirm")
      renderModal(makeUserGame({
        sources: [
          { id: 11, platform: "steam", format: "digital" },
          { id: 12, platform: "ps4", format: "physical" },
        ],
      }))

      await userEvent.click(screen.getByRole("button", { name: /remove ps4 physical copy/i }))

      expect(confirmSpy).not.toHaveBeenCalled()
      expect(screen.getByText(/remove ps4 · physical from/i)).toBeInTheDocument()
      expect(screen.getByRole("button", { name: "Remove" })).toBeInTheDocument()
    })

    it("does nothing if the user cancels the confirm dialog", async () => {
      const { removeSource } = await import("@/lib/api")
      renderModal(makeUserGame({
        sources: [
          { id: 11, platform: "steam", format: "digital" },
          { id: 12, platform: "ps4", format: "physical" },
        ],
      }))

      await userEvent.click(screen.getByRole("button", { name: /remove ps4 physical copy/i }))
      await userEvent.click(screen.getByRole("button", { name: "Cancel" }))

      expect(removeSource).not.toHaveBeenCalled()
      expect(screen.queryByRole("button", { name: "Remove" })).not.toBeInTheDocument()
    })

    it("calls removeSource with the source id once confirmed", async () => {
      const { removeSource } = await import("@/lib/api")
      const ug = makeUserGame({
        sources: [
          { id: 11, platform: "steam", format: "digital" },
          { id: 12, platform: "ps4", format: "physical" },
        ],
      })
      ;(removeSource as ReturnType<typeof vi.fn>).mockResolvedValue({
        ...ug,
        sources: [{ id: 11, platform: "steam", format: "digital" }],
      })

      renderModal(ug)
      await userEvent.click(screen.getByRole("button", { name: /remove ps4 physical copy/i }))
      await userEvent.click(screen.getByRole("button", { name: "Remove" }))

      await waitFor(() => {
        expect(removeSource).toHaveBeenCalledWith(12)
      })
    })

    it("drops the pill and shows a confirmation toast on success", async () => {
      const { removeSource } = await import("@/lib/api")
      const { toast } = await import("sonner")
      const ug = makeUserGame({
        sources: [
          { id: 11, platform: "steam", format: "digital" },
          { id: 12, platform: "ps4", format: "physical" },
        ],
      })
      ;(removeSource as ReturnType<typeof vi.fn>).mockResolvedValue({
        ...ug,
        sources: [{ id: 11, platform: "steam", format: "digital" }],
      })

      renderModal(ug)
      await userEvent.click(screen.getByRole("button", { name: /remove ps4 physical copy/i }))
      await userEvent.click(screen.getByRole("button", { name: "Remove" }))

      await waitFor(() => {
        expect(screen.queryByRole("button", { name: "PS4 · Physical" })).not.toBeInTheDocument()
        expect(toast.success).toHaveBeenCalledWith(expect.stringContaining("Removed"))
      })
    })

    it("propagates the update to the parent's list via onUpdate", async () => {
      const { removeSource } = await import("@/lib/api")
      const ug = makeUserGame({
        sources: [
          { id: 11, platform: "steam", format: "digital" },
          { id: 12, platform: "ps4", format: "physical" },
        ],
      })
      const updated = { ...ug, sources: [{ id: 11, platform: "steam", format: "digital" }] }
      ;(removeSource as ReturnType<typeof vi.fn>).mockResolvedValue(updated)

      const { onUpdate } = renderModal(ug)
      await userEvent.click(screen.getByRole("button", { name: /remove ps4 physical copy/i }))
      await userEvent.click(screen.getByRole("button", { name: "Remove" }))

      await waitFor(() => {
        expect(onUpdate).toHaveBeenCalledWith(updated)
      })
    })

    it("shows an error toast and keeps the pill when the request fails", async () => {
      const { removeSource } = await import("@/lib/api")
      const { toast } = await import("sonner")
      ;(removeSource as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("network"))

      renderModal(makeUserGame({
        sources: [
          { id: 11, platform: "steam", format: "digital" },
          { id: 12, platform: "ps4", format: "physical" },
        ],
      }))
      await userEvent.click(screen.getByRole("button", { name: /remove ps4 physical copy/i }))
      await userEvent.click(screen.getByRole("button", { name: "Remove" }))

      await waitFor(() => {
        expect(toast.error).toHaveBeenCalledWith(expect.stringContaining("Couldn't remove"))
      })
      expect(screen.getByRole("button", { name: "PS4 · Physical" })).toBeInTheDocument()
    })
  })

  describe("Pill highlighting", () => {
    // A physical/digital pill background would make every physical copy
    // look "highlighted" regardless of whether it was actually being
    // played — the prominent highlight should track "playing here", not
    // format.
    it("highlights the current pill, not the physical one, when they differ", () => {
      renderModal(makeUserGame({
        sources: [
          { id: 11, platform: "steam", format: "digital", is_current: true },
          { id: 12, platform: "ps5", format: "physical" },
        ],
      }))

      const currentPill = screen.getByRole("button", { name: /Steam · Digital/ }).parentElement
      const physicalPill = screen.getByRole("button", { name: "PS5 · Physical" }).parentElement
      expect(currentPill).toHaveClass("bg-purple-500/20")
      expect(physicalPill).not.toHaveClass("bg-purple-500/20")
      expect(physicalPill).not.toHaveClass("bg-warning-500/15")
    })

    it("highlights a current pill even when it's the physical one", () => {
      renderModal(makeUserGame({
        sources: [
          { id: 11, platform: "steam", format: "digital" },
          { id: 12, platform: "ps5", format: "physical", is_current: true },
        ],
      }))

      const currentPill = screen.getByRole("button", { name: /PS5 · Physical/ }).parentElement
      expect(currentPill).toHaveClass("bg-purple-500/20")
    })
  })

  describe("Ownership breakdown", () => {
    // The totals shown elsewhere in the modal (Played, achievements) are a
    // sum across every source — this is where a user with data from more
    // than one platform can see which platform contributed what.
    it("does not show a breakdown control with only one source", () => {
      renderModal(makeUserGame({ sources: [{ id: 11, platform: "steam", format: "digital" }] }))

      expect(screen.queryByRole("button", { name: /where these totals come from/i })).not.toBeInTheDocument()
    })

    it("shows a breakdown control once there are two or more sources", () => {
      renderModal(makeUserGame({
        sources: [
          { id: 11, platform: "steam", format: "digital", last_played: "2026-08-20T00:00:00" },
          { id: 12, platform: "ps4", format: "physical", last_played: "2026-08-25T00:00:00" },
        ],
      }))

      expect(screen.getByRole("button", { name: /where these totals come from/i })).toBeInTheDocument()
    })

    it("marks the source with the most recent last_played as playing here", () => {
      renderModal(makeUserGame({
        sources: [
          { id: 11, platform: "steam", format: "digital", last_played: "2026-08-20T00:00:00" },
          { id: 12, platform: "ps4", format: "physical", last_played: "2026-08-25T00:00:00" },
        ],
      }))

      const ps4Pill = screen.getByRole("button", { name: /PS4 · Physical/ })
      expect(ps4Pill).toHaveTextContent(/playing here/i)
      const steamPill = screen.getByRole("button", { name: "Steam · Digital" })
      expect(steamPill).not.toHaveTextContent(/playing here/i)
    })
  })

  describe("Manually marking a source as playing here", () => {
    // A physical-only copy has no last_played at all (nothing synced
    // it), so auto-detection alone can never mark it as being played —
    // there needs to be a way to say "I'm playing this one" for a
    // manually recorded copy.
    it("is_current overrides which pill auto-detection would have picked", () => {
      renderModal(makeUserGame({
        sources: [
          { id: 11, platform: "steam", format: "digital", last_played: "2026-08-25T00:00:00" },
          { id: 12, platform: "ps5", format: "physical", is_current: true },
        ],
      }))

      expect(screen.getByRole("button", { name: /PS5 · Physical/ })).toHaveTextContent(/playing here/i)
      expect(screen.getByRole("button", { name: "Steam · Digital" })).not.toHaveTextContent(/playing here/i)
    })

    it("shows the marker even for a game with only one source", async () => {
      // A physical-only copy — one source total — needs a way to be
      // marked as being played, even though the remove control and the
      // breakdown info icon are both correctly gated behind having 2+
      // sources. Unlike those two, marking "playing here" is meaningful
      // even with a single source.
      const { setSourceCurrent } = await import("@/lib/api")
      renderModal(makeUserGame({
        sources: [{ id: 11, platform: "ps5", format: "physical" }],
      }))

      const marker = screen.getByRole("button", { name: "Mark PS5 as playing here" })
      expect(marker).toBeInTheDocument()

      await userEvent.click(marker)

      await waitFor(() => {
        expect(setSourceCurrent).toHaveBeenCalledWith(11, true)
      })
    })

    it("calls setSourceCurrent(id, true) when marking a pill as playing here", async () => {
      const { setSourceCurrent } = await import("@/lib/api")
      renderModal(makeUserGame({
        sources: [
          { id: 11, platform: "steam", format: "digital" },
          { id: 12, platform: "ps5", format: "physical" },
        ],
      }))

      await userEvent.click(screen.getByRole("button", { name: "Mark PS5 as playing here" }))

      await waitFor(() => {
        expect(setSourceCurrent).toHaveBeenCalledWith(12, true)
      })
    })

    it("calls setSourceCurrent(id, false) when unmarking the current pill", async () => {
      const { setSourceCurrent } = await import("@/lib/api")
      renderModal(makeUserGame({
        sources: [
          { id: 11, platform: "steam", format: "digital" },
          { id: 12, platform: "ps5", format: "physical", is_current: true },
        ],
      }))

      await userEvent.click(screen.getByRole("button", { name: "Stop marking PS5 as playing here" }))

      await waitFor(() => {
        expect(setSourceCurrent).toHaveBeenCalledWith(12, false)
      })
    })

    it("updates the pills and propagates onUpdate on success", async () => {
      const { setSourceCurrent } = await import("@/lib/api")
      const ug = makeUserGame({
        sources: [
          { id: 11, platform: "steam", format: "digital" },
          { id: 12, platform: "ps5", format: "physical" },
        ],
      })
      const updated = {
        ...ug,
        sources: [
          { id: 11, platform: "steam", format: "digital" },
          { id: 12, platform: "ps5", format: "physical", is_current: true },
        ],
      }
      ;(setSourceCurrent as ReturnType<typeof vi.fn>).mockResolvedValue(updated)

      const { onUpdate } = renderModal(ug)
      await userEvent.click(screen.getByRole("button", { name: "Mark PS5 as playing here" }))

      await waitFor(() => {
        expect(screen.getByRole("button", { name: /PS5 · Physical/ })).toHaveTextContent(/playing here/i)
        expect(onUpdate).toHaveBeenCalledWith(updated)
      })
    })

    it("shows an error toast when the request fails", async () => {
      const { setSourceCurrent } = await import("@/lib/api")
      const { toast } = await import("sonner")
      ;(setSourceCurrent as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("network"))

      renderModal(makeUserGame({
        sources: [
          { id: 11, platform: "steam", format: "digital" },
          { id: 12, platform: "ps5", format: "physical" },
        ],
      }))
      await userEvent.click(screen.getByRole("button", { name: "Mark PS5 as playing here" }))

      await waitFor(() => {
        expect(toast.error).toHaveBeenCalledWith(expect.stringContaining("Couldn't update"))
      })
    })
  })

  describe("Correcting a generic PlayStation source", () => {
    // A real PSN-synced source, with real playtime/trophies attached,
    // can land on generic "playstation" because its trophy data had
    // nothing console-specific — there needs to be a way to fix it to a
    // specific console without deleting it and losing everything already
    // synced onto it.
    it("shows the fix-console control only on a generic playstation pill", () => {
      renderModal(makeUserGame({
        sources: [
          { id: 11, platform: "steam", format: "digital" },
          { id: 12, platform: "playstation", format: "physical" },
        ],
      }))

      expect(screen.getByRole("button", { name: /which playstation console/i })).toBeInTheDocument()
    })

    it("does not show it on a pill that already names a specific console", () => {
      renderModal(makeUserGame({ sources: [{ id: 11, platform: "ps5", format: "physical" }] }))

      expect(screen.queryByRole("button", { name: /which playstation console/i })).not.toBeInTheDocument()
    })

    it("reveals a console picker when clicked", async () => {
      renderModal(makeUserGame({ sources: [{ id: 11, platform: "playstation", format: "physical" }] }))

      await userEvent.click(screen.getByRole("button", { name: /which playstation console/i }))

      expect(screen.getByRole("combobox", { name: "Which console?" })).toBeInTheDocument()
    })

    it("calls correctSourcePlatform with the chosen console", async () => {
      const { correctSourcePlatform } = await import("@/lib/api")
      renderModal(makeUserGame({ sources: [{ id: 11, platform: "playstation", format: "physical" }] }))

      await userEvent.click(screen.getByRole("button", { name: /which playstation console/i }))
      await userEvent.selectOptions(screen.getByRole("combobox", { name: "Which console?" }), "ps5")

      await waitFor(() => {
        expect(correctSourcePlatform).toHaveBeenCalledWith(11, "ps5")
      })
    })

    it("updates the pill, propagates onUpdate, and shows a toast on success", async () => {
      const { correctSourcePlatform } = await import("@/lib/api")
      const { toast } = await import("sonner")
      const ug = makeUserGame({ sources: [{ id: 11, platform: "playstation", format: "physical" }] })
      const updated = { ...ug, sources: [{ id: 11, platform: "ps5", format: "physical" }] }
      ;(correctSourcePlatform as ReturnType<typeof vi.fn>).mockResolvedValue(updated)

      const { onUpdate } = renderModal(ug)
      await userEvent.click(screen.getByRole("button", { name: /which playstation console/i }))
      await userEvent.selectOptions(screen.getByRole("combobox", { name: "Which console?" }), "ps5")

      await waitFor(() => {
        expect(screen.getByRole("button", { name: "PS5 · Physical" })).toBeInTheDocument()
        expect(screen.queryByRole("button", { name: /which playstation console/i })).not.toBeInTheDocument()
        expect(onUpdate).toHaveBeenCalledWith(updated)
        expect(toast.success).toHaveBeenCalledWith(expect.stringContaining("PS5"))
      })
    })

    it("shows an error toast and keeps the picker open when the request fails", async () => {
      const { correctSourcePlatform } = await import("@/lib/api")
      const { toast } = await import("sonner")
      ;(correctSourcePlatform as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("conflict"))

      renderModal(makeUserGame({ sources: [{ id: 11, platform: "playstation", format: "physical" }] }))
      await userEvent.click(screen.getByRole("button", { name: /which playstation console/i }))
      await userEvent.selectOptions(screen.getByRole("combobox", { name: "Which console?" }), "ps5")

      await waitFor(() => {
        expect(toast.error).toHaveBeenCalledWith(expect.stringContaining("Couldn't update"))
      })
      expect(screen.getByRole("combobox", { name: "Which console?" })).toBeInTheDocument()
    })
  })

  describe("A catalog game not yet owned", () => {
    // The catalog page always passes a userGame object, even for a row the
    // user doesn't own (in_library: false) — status/rating/hide/favorite/
    // Save assume a real UserGame row exists server-side and would 404,
    // so they must not render for one. Ownership still should, since
    // add_source now creates the library entry on demand.
    it("does not show the status selector", () => {
      renderModal(makeUserGame({ in_library: false, sources: [] }))

      expect(screen.queryByText("Status")).not.toBeInTheDocument()
    })

    it("does not show rating, favorite, hide, or Save", () => {
      renderModal(makeUserGame({ in_library: false, sources: [] }))

      expect(screen.queryByRole("button", { name: /save/i })).not.toBeInTheDocument()
      expect(screen.queryByRole("button", { name: /favorite/i })).not.toBeInTheDocument()
      expect(screen.queryByRole("button", { name: /hide/i })).not.toBeInTheDocument()
    })

    it("does not show the review form", () => {
      renderModal(makeUserGame({ in_library: false, sources: [] }))

      expect(screen.queryByText(/Review for/i)).not.toBeInTheDocument()
    })

    it("does not show the Played/achievements stat boxes", () => {
      renderModal(makeUserGame({ in_library: false, sources: [], achievement_count: 5, achievement_unlocked: 2 }))

      expect(screen.queryByText("Played")).not.toBeInTheDocument()
      expect(screen.queryByText("Achievements")).not.toBeInTheDocument()
    })

    it("still shows the Ownership section with a hint to add a copy", () => {
      renderModal(makeUserGame({ in_library: false, sources: [] }))

      expect(screen.getByText(/not in your library yet/i)).toBeInTheDocument()
      expect(screen.getByRole("button", { name: /add another copy/i })).toBeInTheDocument()
    })

    it("shows the full library UI once in_library is not explicitly false", () => {
      renderModal(makeUserGame({ sources: [] }))

      expect(screen.getByText("Status")).toBeInTheDocument()
      expect(screen.getByTitle(/Mark as favorite/i)).toBeInTheDocument()
    })

    it("propagates a source add without an in_library: false flag, so the parent can flip it into the library", async () => {
      // add_source's response is UserGameRead-shaped and never carries
      // in_library at all — its absence (not false) is what the parent
      // (e.g. the catalog page, via onUpdate) reads as "now genuinely
      // owned" once it feeds this back in as the next userGame prop.
      const { addSource } = await import("@/lib/api")
      const ug = makeUserGame({ in_library: false, sources: [] })
      const updated = { ...ug, sources: [{ id: 1, platform: "steam", format: "digital" }] }
      delete (updated as { in_library?: boolean }).in_library
      ;(addSource as ReturnType<typeof vi.fn>).mockResolvedValue(updated)

      const { onUpdate } = renderModal(ug)
      await userEvent.click(screen.getByRole("button", { name: /add another copy/i }))
      await userEvent.click(screen.getByRole("button", { name: /^add$/i }))

      await waitFor(() => {
        expect(onUpdate).toHaveBeenCalledWith(updated)
      })
      expect(onUpdate.mock.calls[0][0]).not.toHaveProperty("in_library", false)
    })
  })

  describe("Review form", () => {
    it("shows the review form, below the rating, for an owned game", async () => {
      renderModal(makeUserGame())
      selectTab("Review")

      await waitFor(() => {
        expect(screen.getByText(/Review for Dota 2/i)).toBeInTheDocument()
      })
    })

    it("loads and pre-fills an existing review", async () => {
      const { getReviewForGame } = await import("@/lib/api")
      ;(getReviewForGame as ReturnType<typeof vi.fn>).mockResolvedValue({
        id: 1, user_id: 1, game_id: 1,
        review_text: "One of the best MOBAs out there.",
        rating: 9, would_recommend: true,
        created_at: "2024-01-01T00:00:00Z", updated_at: "2024-01-01T00:00:00Z",
      })

      renderModal(makeUserGame())
      selectTab("Review")

      await waitFor(() => {
        expect(screen.getByText(/Review for Dota 2/i)).toBeInTheDocument()
      })
      expect(screen.getByDisplayValue("One of the best MOBAs out there.")).toBeInTheDocument()
    })
  })
  describe("details state", () => {
    const withState = (details_state: UserGame["details_state"], game: Partial<UserGame["game"]> = {}) => {
      const ug = makeUserGame({ details_state })
      return { ...ug, game: { ...ug.game, ...game } } as UserGame
    }
    const pendingGame = { genres: [], igdb_rating: null, igdb_aggregated_rating: null }

    it("shows a loading placeholder for genres and play-time while pending", () => {
      renderModal(withState("pending", pendingGame))
      expect(screen.getByText("Details loading")).toHaveClass("sr-only")
      expect(document.querySelectorAll(".skeleton-shimmer").length).toBeGreaterThan(0)
      expect(screen.queryByText("No extra details found for this game.")).not.toBeInTheDocument()
    })

    it("hides the 'not found' recheck notes while pending", () => {
      renderModal(withState("pending", { ...pendingGame, hltb_enriched_at: "2026-01-01T00:00:00" }))
      expect(screen.queryByText(/Not found on HowLongToBeat/)).not.toBeInTheDocument()
    })

    it("shows the content with no placeholder when ready", () => {
      renderModal(withState("ready"))
      expect(screen.getByText("Strategy")).toBeInTheDocument()
      expect(screen.queryByText("Details loading")).not.toBeInTheDocument()
      expect(document.querySelectorAll(".skeleton-shimmer").length).toBe(0)
    })

    it("shows a plain message when unavailable", () => {
      renderModal(withState("unavailable", { ...pendingGame, igdb_enriched_at: "2026-01-01T00:00:00", hltb_enriched_at: "2026-01-01T00:00:00" }))
      expect(screen.getByText("No extra details found for this game.")).toBeInTheDocument()
      expect(screen.queryByText("Details loading")).not.toBeInTheDocument()
      expect(document.querySelectorAll(".skeleton-shimmer").length).toBe(0)
    })

    it("leaves rows without a state (catalog / recommendations) unchanged", () => {
      renderModal(withState(undefined, { genres: [] }))
      expect(screen.queryByText("Details loading")).not.toBeInTheDocument()
      expect(screen.queryByText("No extra details found for this game.")).not.toBeInTheDocument()
    })

    it("settles the placeholder once the modal's own lookup returns details", async () => {
      const { apiFetch } = await import("@/lib/api")
      const game = { ...makeUserGame().game, ...pendingGame }
      vi.mocked(apiFetch).mockResolvedValueOnce({
        game: { ...game, genres: ["Strategy"], igdb_enriched_at: "2026-01-01T00:00:00", hltb_enriched_at: "2026-01-01T00:00:00" },
      })
      renderModal(withState("pending", pendingGame))
      expect(screen.getByText("Details loading")).toBeInTheDocument()
      await waitFor(() => expect(screen.queryByText("Details loading")).not.toBeInTheDocument())
      expect(screen.getByText("Strategy")).toBeInTheDocument()
    })
  })

  describe("Wrong IGDB match fix", () => {
    it("shows Wrong match? even when IGDB rating exists and submits pasted URL", async () => {
      const { manualIgdbMatch } = await import("@/lib/api")
      const base = makeUserGame()
      const updatedGame = { ...base.game, name: "Mass Effect Legendary Edition", release_year: 2021 }
      vi.mocked(manualIgdbMatch).mockResolvedValueOnce({ game: updatedGame })

      renderModal({
        ...base,
        game: {
          ...base.game,
          name: "Mass Effect",
          igdb_id: 73,
          igdb_rating: 86,
          igdb_enriched_at: "2026-01-01T00:00:00",
          hltb_enriched_at: "2026-01-01T00:00:00",
        },
      })

      await userEvent.click(screen.getByRole("button", { name: "Wrong match?" }))
      await userEvent.type(
        screen.getByLabelText("IGDB game URL"),
        "https://www.igdb.com/games/mass-effect-legendary-edition"
      )
      await userEvent.click(screen.getByRole("button", { name: "Match" }))

      await waitFor(() => {
        expect(manualIgdbMatch).toHaveBeenCalledWith(
          base.game.id,
          "https://www.igdb.com/games/mass-effect-legendary-edition"
        )
      })
    })
  })

  describe("Split / Unlink duplicate platform refs", () => {
    const freshGame = () =>
      makeUserGame({
        game: {
          ...makeUserGame().game,
          igdb_enriched_at: "2026-01-01T00:00:00",
          hltb_enriched_at: "2026-01-01T00:00:00",
          steam_tags: [],
        },
      })

    it("hides the Split / Unlink section when every platform has at most one ref", async () => {
      const { getGamePlatformRefs } = await import("@/lib/api")
      vi.mocked(getGamePlatformRefs).mockResolvedValueOnce([
        { id: 1, platform: "playstation", platform_game_id: "CUSA-111" },
        { id: 2, platform: "xbox", platform_game_id: "XBOX-222" },
      ])

      renderModal(freshGame())

      await waitFor(() => expect(getGamePlatformRefs).toHaveBeenCalledWith(1))
      expect(screen.queryByText(/Split \/ Unlink/i)).not.toBeInTheDocument()
      expect(screen.queryByRole("button", { name: /Unlink/i })).not.toBeInTheDocument()
    })

    it("shows the Split / Unlink section when a platform has more than one ref", async () => {
      const { getGamePlatformRefs } = await import("@/lib/api")
      vi.mocked(getGamePlatformRefs).mockResolvedValueOnce([
        { id: 10, platform: "playstation", platform_game_id: "CUSA-111" },
        { id: 11, platform: "playstation", platform_game_id: "NPWR-222" },
        { id: 12, platform: "xbox", platform_game_id: "XBOX-333" },
      ])

      renderModal(freshGame())

      expect(await screen.findByText(/Split \/ Unlink/i)).toBeInTheDocument()
      expect(screen.getByText("CUSA-111")).toBeInTheDocument()
      expect(screen.getByText("NPWR-222")).toBeInTheDocument()
      expect(screen.queryByText("XBOX-333")).not.toBeInTheDocument()
    })

    it("opens confirmation copy explaining sync recreation and that notes/ratings are not restored", async () => {
      const { getGamePlatformRefs } = await import("@/lib/api")
      vi.mocked(getGamePlatformRefs).mockResolvedValueOnce([
        { id: 10, platform: "playstation", platform_game_id: "CUSA-111" },
        { id: 11, platform: "playstation", platform_game_id: "NPWR-222" },
      ])

      renderModal(freshGame())

      await userEvent.click(await screen.findByRole("button", { name: "Unlink NPWR-222" }))

      expect(screen.getByText(/next platform sync/i)).toBeInTheDocument()
      expect(screen.getByText(/separate card/i)).toBeInTheDocument()
      expect(screen.getByText(/does not restore manual notes, ratings, or review text/i)).toBeInTheDocument()
    })

    it("calls unlinkPlatformRef on confirm, updates displayed refs, hides section when back to 1 ref, and shows sync toast", async () => {
      const { getGamePlatformRefs, unlinkPlatformRef } = await import("@/lib/api")
      const { toast } = await import("sonner")
      vi.mocked(getGamePlatformRefs).mockResolvedValueOnce([
        { id: 10, platform: "playstation", platform_game_id: "CUSA-111" },
        { id: 11, platform: "playstation", platform_game_id: "NPWR-222" },
      ])
      vi.mocked(unlinkPlatformRef).mockResolvedValueOnce({
        removed_ref_id: 11,
        platform: "playstation",
        platform_game_id: "NPWR-222",
        message: "Unlinked NPWR-222. Run a platform sync to recreate it as its own library entry.",
        remaining_refs: [{ id: 10, platform: "playstation", platform_game_id: "CUSA-111" }],
      })

      renderModal(freshGame())

      await userEvent.click(await screen.findByRole("button", { name: "Unlink NPWR-222" }))
      await userEvent.click(screen.getByRole("button", { name: "Unlink" }))

      await waitFor(() => expect(unlinkPlatformRef).toHaveBeenCalledWith(1, 11))
      await waitFor(() => expect(screen.queryByText(/Split \/ Unlink/i)).not.toBeInTheDocument())
      expect(toast.success).toHaveBeenCalledWith(expect.stringMatching(/sync/i))
    })

    it("does not fetch or show the Split / Unlink section when in_library is false", async () => {
      const { getGamePlatformRefs } = await import("@/lib/api")

      renderModal({ ...freshGame(), in_library: false })

      expect(screen.queryByText(/Split \/ Unlink/i)).not.toBeInTheDocument()
      expect(screen.queryByRole("button", { name: /Unlink/i })).not.toBeInTheDocument()
      expect(getGamePlatformRefs).not.toHaveBeenCalled()
    })

    it("keeps duplicate IDs visible and does not call unlinkPlatformRef when cancel is clicked", async () => {
      const { getGamePlatformRefs, unlinkPlatformRef } = await import("@/lib/api")
      vi.mocked(getGamePlatformRefs).mockResolvedValueOnce([
        { id: 10, platform: "playstation", platform_game_id: "CUSA-111" },
        { id: 11, platform: "playstation", platform_game_id: "NPWR-222" },
      ])

      renderModal(freshGame())

      await userEvent.click(await screen.findByRole("button", { name: "Unlink NPWR-222" }))
      await userEvent.click(screen.getByRole("button", { name: "Cancel" }))

      expect(unlinkPlatformRef).not.toHaveBeenCalled()
      expect(screen.getByText(/Split \/ Unlink/i)).toBeInTheDocument()
      expect(screen.getByText("CUSA-111")).toBeInTheDocument()
      expect(screen.getByText("NPWR-222")).toBeInTheDocument()
    })

    it("shows a specific error toast and refreshes refs when unlinkPlatformRef rejects with 409", async () => {
      const { ApiError, getGamePlatformRefs, unlinkPlatformRef } = await import("@/lib/api")
      const { toast } = await import("sonner")
      vi.mocked(getGamePlatformRefs)
        .mockResolvedValueOnce([
          { id: 10, platform: "playstation", platform_game_id: "CUSA-111" },
          { id: 11, platform: "playstation", platform_game_id: "NPWR-222" },
        ])
        .mockResolvedValueOnce([
          { id: 10, platform: "playstation", platform_game_id: "CUSA-111" },
        ])
      vi.mocked(unlinkPlatformRef).mockRejectedValueOnce(new ApiError(409, "last ref"))

      renderModal(freshGame())

      await userEvent.click(await screen.findByRole("button", { name: "Unlink NPWR-222" }))
      await userEvent.click(screen.getByRole("button", { name: "Unlink" }))

      await waitFor(() =>
        expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/last platform id/i))
      )
      await waitFor(() => expect(getGamePlatformRefs).toHaveBeenCalledTimes(2))
      await waitFor(() => expect(screen.queryByText(/Split \/ Unlink/i)).not.toBeInTheDocument())
    })

    it("immediately clears duplicate refs and any open unlink dialog when switching games", async () => {
      const { getGamePlatformRefs } = await import("@/lib/api")
      let resolveGameB!: (refs: { id: number; platform: string; platform_game_id: string }[]) => void
      const gameBPending = new Promise<{ id: number; platform: string; platform_game_id: string }[]>(
        (resolve) => {
          resolveGameB = resolve
        }
      )

      vi.mocked(getGamePlatformRefs)
        .mockResolvedValueOnce([
          { id: 10, platform: "playstation", platform_game_id: "CUSA-111" },
          { id: 11, platform: "playstation", platform_game_id: "NPWR-222" },
        ])
        .mockReturnValueOnce(gameBPending)

      const gameA = freshGame()
      const gameB = makeUserGame({
        id: 2,
        game: {
          ...freshGame().game,
          id: 2,
          name: "Game B",
        },
      })

      const { rerender } = render(
        <GameDetailModal userGame={gameA} open={true} onOpenChange={vi.fn()} onUpdate={vi.fn()} />
      )

      await userEvent.click(await screen.findByRole("button", { name: "Unlink NPWR-222" }))
      expect(screen.getByText(/Unlink platform ID\?/i)).toBeInTheDocument()

      rerender(
        <GameDetailModal userGame={gameB} open={true} onOpenChange={vi.fn()} onUpdate={vi.fn()} />
      )

      await waitFor(() => expect(screen.queryByText("CUSA-111")).not.toBeInTheDocument())
      expect(screen.queryByText("NPWR-222")).not.toBeInTheDocument()
      expect(screen.queryByText(/Unlink platform ID\?/i)).not.toBeInTheDocument()

      await act(async () => {
        resolveGameB([])
        await gameBPending
      })
    })
  })

  describe("Persistent Undo merge inside GameDetailModal", () => {
    const freshGame = () =>
      makeUserGame({
        id: 1,
        game: {
          ...makeUserGame().game,
          id: 1,
          name: "Merged Winner",
          igdb_enriched_at: "2026-01-01T00:00:00",
          hltb_enriched_at: "2026-01-01T00:00:00",
          steam_tags: [],
        },
      })

    const reversibleMerge = {
      id: 42,
      winner_game_id: 1,
      loser_game_id: 2,
      winner_name: "Merged Winner",
      loser_name: "Duplicate Copy",
      merge_source: "manual" as const,
      created_at: "2026-12-30T10:00:00Z",
      undone_at: null,
      can_undo: true,
    }

    it("hides the merge undo block when there are no reversible merges and no duplicate refs", async () => {
      const { getRecentMerges, getGamePlatformRefs } = await import("@/lib/api")
      vi.mocked(getGamePlatformRefs).mockResolvedValueOnce([
        { id: 10, platform: "playstation", platform_game_id: "CUSA-111" },
      ])
      vi.mocked(getRecentMerges).mockResolvedValueOnce([])

      render(
        <GameDetailModal userGame={freshGame()} open={true} onOpenChange={vi.fn()} onUpdate={vi.fn()} />
      )

      await waitFor(() =>
        expect(getRecentMerges).toHaveBeenCalledWith({
          winnerGameId: 1,
          includeUndone: false,
          limit: 5,
        })
      )
      expect(screen.queryByRole("button", { name: /undo merge/i })).not.toBeInTheDocument()
      expect(screen.queryByText(/Split \/ Unlink/i)).not.toBeInTheDocument()
    })

    it("shows Undo merge even when there are no duplicate platform refs", async () => {
      const { getRecentMerges, getGamePlatformRefs } = await import("@/lib/api")
      vi.mocked(getGamePlatformRefs).mockResolvedValueOnce([
        { id: 10, platform: "steam", platform_game_id: "123" },
        { id: 11, platform: "playstation", platform_game_id: "CUSA-111" },
      ])
      vi.mocked(getRecentMerges).mockResolvedValueOnce([reversibleMerge])

      render(
        <GameDetailModal userGame={freshGame()} open={true} onOpenChange={vi.fn()} onUpdate={vi.fn()} />
      )

      expect(await screen.findByText("Duplicate Copy")).toBeInTheDocument()
      expect(screen.getByText(/Merged with/i)).toHaveTextContent(/Merged with Duplicate Copy/i)
      expect(
        screen.getByRole("button", { name: "Undo merge with Duplicate Copy" })
      ).toBeInTheDocument()
      expect(screen.queryByText(/Split \/ Unlink/i)).not.toBeInTheDocument()
    })

    it("shows both Undo merge and Split / Unlink when both exist", async () => {
      const { getRecentMerges, getGamePlatformRefs } = await import("@/lib/api")
      vi.mocked(getGamePlatformRefs).mockResolvedValueOnce([
        { id: 10, platform: "playstation", platform_game_id: "CUSA-111" },
        { id: 11, platform: "playstation", platform_game_id: "NPWR-222" },
      ])
      vi.mocked(getRecentMerges).mockResolvedValueOnce([reversibleMerge])

      render(
        <GameDetailModal userGame={freshGame()} open={true} onOpenChange={vi.fn()} onUpdate={vi.fn()} />
      )

      expect(await screen.findByText("Duplicate Copy")).toBeInTheDocument()
      expect(screen.getByText(/Merged with/i)).toHaveTextContent(/Merged with Duplicate Copy/i)
      expect(screen.getByRole("button", { name: /undo merge/i })).toBeInTheDocument()
      expect(screen.getByText(/Split \/ Unlink/i)).toBeInTheDocument()
    })

    it("calls undoLibraryMerge, refreshes refs and merges, notifies parent, and shows toast", async () => {
      const { getRecentMerges, getGamePlatformRefs, undoLibraryMerge } = await import("@/lib/api")
      const { toast } = await import("sonner")
      const onUpdate = vi.fn()
      const onLibraryChanged = vi.fn()
      const winner = freshGame()
      const restored = makeUserGame({
        id: 2,
        game: { ...freshGame().game, id: 2, name: "Duplicate Copy" },
      })

      vi.mocked(getGamePlatformRefs)
        .mockResolvedValueOnce([
          { id: 10, platform: "playstation", platform_game_id: "CUSA-111" },
          { id: 11, platform: "playstation", platform_game_id: "NPWR-222" },
        ])
        .mockResolvedValueOnce([
          { id: 10, platform: "playstation", platform_game_id: "CUSA-111" },
        ])
      vi.mocked(getRecentMerges)
        .mockResolvedValueOnce([reversibleMerge])
        .mockResolvedValueOnce([])
      vi.mocked(undoLibraryMerge).mockResolvedValueOnce({
        merge_id: 42,
        undone_at: "2026-12-30T11:00:00Z",
        winner,
        restored,
      })

      render(
        <GameDetailModal
          userGame={winner}
          open={true}
          onOpenChange={vi.fn()}
          onUpdate={onUpdate}
          onLibraryChanged={onLibraryChanged}
        />
      )

      await userEvent.click(await screen.findByRole("button", { name: /undo merge/i }))

      await waitFor(() => expect(undoLibraryMerge).toHaveBeenCalledWith(42))
      await waitFor(() => expect(getRecentMerges).toHaveBeenCalledTimes(2))
      await waitFor(() => expect(getGamePlatformRefs).toHaveBeenCalledTimes(2))
      expect(onUpdate).toHaveBeenCalledWith(winner)
      expect(onLibraryChanged).toHaveBeenCalledTimes(1)
      expect(toast.success).toHaveBeenCalledWith(expect.stringMatching(/restored/i))
      await waitFor(() =>
        expect(screen.queryByRole("button", { name: /undo merge/i })).not.toBeInTheDocument()
      )
    })

    it("surfaces backend detail.message via toast on 409 undo conflict", async () => {
      const { ApiError, getRecentMerges, undoLibraryMerge } = await import("@/lib/api")
      const { toast } = await import("sonner")
      vi.mocked(getRecentMerges).mockResolvedValueOnce([reversibleMerge])
      vi.mocked(undoLibraryMerge).mockRejectedValueOnce(
        new ApiError(
          409,
          'API error 409: {"detail":{"code":"newer_merge_exists","message":"Undo the newer merge involving this game first."}}'
        )
      )

      render(
        <GameDetailModal userGame={freshGame()} open={true} onOpenChange={vi.fn()} onUpdate={vi.fn()} />
      )

      await userEvent.click(await screen.findByRole("button", { name: /undo merge/i }))

      await waitFor(() =>
        expect(toast.error).toHaveBeenCalledWith("Undo the newer merge involving this game first.")
      )
    })

    it("clears stale merge entries immediately when switching games and ignores late responses", async () => {
      const { getRecentMerges } = await import("@/lib/api")
      let resolveGameA!: (rows: (typeof reversibleMerge)[]) => void
      const gameAPending = new Promise<(typeof reversibleMerge)[]>((resolve) => {
        resolveGameA = resolve
      })

      vi.mocked(getRecentMerges)
        .mockReturnValueOnce(gameAPending)
        .mockResolvedValueOnce([])

      const gameA = freshGame()
      const gameB = makeUserGame({
        id: 2,
        game: { ...freshGame().game, id: 2, name: "Game B" },
      })

      const { rerender } = render(
        <GameDetailModal userGame={gameA} open={true} onOpenChange={vi.fn()} onUpdate={vi.fn()} />
      )

      rerender(
        <GameDetailModal userGame={gameB} open={true} onOpenChange={vi.fn()} onUpdate={vi.fn()} />
      )

      await waitFor(() =>
        expect(getRecentMerges).toHaveBeenCalledWith({
          winnerGameId: 2,
          includeUndone: false,
          limit: 5,
        })
      )

      await act(async () => {
        resolveGameA([reversibleMerge])
        await gameAPending
      })
      expect(screen.queryByText("Duplicate Copy")).not.toBeInTheDocument()
    })
  })

  describe("Trophy Hunt toggle and goal selector", () => {
    it("toggling Trophy Hunt ON defaults to full goal and saves without sending status or status_locked", async () => {
      const { updateUserGame } = await import("@/lib/api")
      ;(updateUserGame as ReturnType<typeof vi.fn>).mockResolvedValue(
        makeUserGame({ status: "played", status_locked: true, trophy_hunting: true, trophy_hunt_goal: "full" })
      )

      const { onLibraryChanged } = renderModal(
        makeUserGame({ status: "played", status_locked: true, trophy_hunting: false, trophy_hunt_goal: null })
      )

      const toggle = screen.getByRole("button", { name: /Trophy Hunt/i })
      expect(toggle).toHaveAttribute("aria-pressed", "false")
      expect(screen.queryByRole("button", { name: "Base Game" })).not.toBeInTheDocument()

      await userEvent.click(toggle)
      expect(toggle).toHaveAttribute("aria-pressed", "true")
      expect(screen.getByRole("button", { name: "Full 100%" })).toHaveAttribute("aria-pressed", "true")
      expect(screen.getByRole("button", { name: "Base Game" })).toHaveAttribute("aria-pressed", "false")

      await waitFor(() => {
        expect(updateUserGame).toHaveBeenCalledWith(1, {
          trophy_hunting: true,
          trophy_hunt_goal: "full",
        })
        expect(onLibraryChanged).toHaveBeenCalledTimes(1)
      }, { timeout: 2000 })
    })

    it("switching goal from Full 100% to Base Game saves trophy_hunt_goal: base without touching status", async () => {
      const { updateUserGame } = await import("@/lib/api")
      ;(updateUserGame as ReturnType<typeof vi.fn>).mockResolvedValue(
        makeUserGame({ status: "played", trophy_hunting: true, trophy_hunt_goal: "base" })
      )

      const { onLibraryChanged } = renderModal(
        makeUserGame({ status: "played", trophy_hunting: true, trophy_hunt_goal: "full" })
      )

      await userEvent.click(screen.getByRole("button", { name: "Base Game" }))
      expect(screen.getByRole("button", { name: "Base Game" })).toHaveAttribute("aria-pressed", "true")

      await waitFor(() => {
        expect(updateUserGame).toHaveBeenCalledWith(1, {
          trophy_hunting: true,
          trophy_hunt_goal: "base",
        })
        expect(onLibraryChanged).toHaveBeenCalledTimes(1)
      }, { timeout: 2000 })
    })

    it("toggling Trophy Hunt OFF hides goal selector and clears trophy_hunt_goal to null", async () => {
      const { updateUserGame } = await import("@/lib/api")
      ;(updateUserGame as ReturnType<typeof vi.fn>).mockResolvedValue(
        makeUserGame({ status: "played", trophy_hunting: false, trophy_hunt_goal: null })
      )

      const { onLibraryChanged } = renderModal(
        makeUserGame({ status: "played", trophy_hunting: true, trophy_hunt_goal: "base" })
      )

      const toggle = screen.getByRole("button", { name: /Trophy Hunt/i })
      expect(toggle).toHaveAttribute("aria-pressed", "true")
      await userEvent.click(toggle)

      expect(toggle).toHaveAttribute("aria-pressed", "false")
      expect(screen.queryByRole("button", { name: "Base Game" })).not.toBeInTheDocument()

      await waitFor(() => {
        expect(updateUserGame).toHaveBeenCalledWith(1, {
          trophy_hunting: false,
          trophy_hunt_goal: null,
        })
        expect(onLibraryChanged).toHaveBeenCalledTimes(1)
      }, { timeout: 2000 })
    })

    it("calls onLibraryChanged when unmounting within the debounce window after toggling Trophy Hunt", async () => {
      const { updateUserGame } = await import("@/lib/api")
      ;(updateUserGame as ReturnType<typeof vi.fn>).mockResolvedValue(
        makeUserGame({ status: "played", trophy_hunting: true, trophy_hunt_goal: "full" })
      )

      const { onLibraryChanged, unmount } = renderModal(
        makeUserGame({ status: "played", trophy_hunting: false, trophy_hunt_goal: null })
      )

      await userEvent.click(screen.getByRole("button", { name: /Trophy Hunt/i }))
      expect(updateUserGame).not.toHaveBeenCalled()

      unmount()

      await waitFor(() => {
        expect(updateUserGame).toHaveBeenCalledWith(1, {
          trophy_hunting: true,
          trophy_hunt_goal: "full",
        })
        expect(onLibraryChanged).toHaveBeenCalledTimes(1)
      })
    })
  })

  describe("Layout and catalog separation", () => {
    it("renders a single sr-only dialog description", () => {
      renderModal(makeUserGame())
      const descriptions = screen.getAllByText(/Library details for Dota 2:/i)
      expect(descriptions).toHaveLength(1)
      expect(descriptions[0]).toHaveClass("sr-only")
    })

    it("renders a balanced 4-up IGDB & HLTB catalog strip with no orphan Playtime box", () => {
      renderModal(
        makeUserGame({
          playtime_minutes: 7272,
          game: {
            ...makeUserGame().game,
            hltb_main: 12,
            hltb_extra: 25,
            hltb_completionist: 40,
            igdb_rating: 88,
            igdb_rating_count: 100,
          },
        })
      )
      selectTab("About")
      const catalogSection = screen.getByRole("region", { name: "IGDB & HLTB" })
      expect(catalogSection).toBeInTheDocument()
      expect(catalogSection).toHaveTextContent("Main Story")
      expect(catalogSection).toHaveTextContent("Main + Extra")
      expect(catalogSection).toHaveTextContent("Completionist")
      expect(catalogSection).toHaveTextContent("IGDB")
      expect(catalogSection).not.toHaveTextContent("played")

      const grid = catalogSection.querySelector(".sm\\:grid-cols-4")
      expect(grid?.children).toHaveLength(4)
    })

    it("places the Your game action bar above tabs and About content for owned games and hides them when unowned", () => {
      const { unmount } = renderModal(makeUserGame({ playtime_minutes: 7272 }))
      const yourGameSection = screen.getByRole("region", { name: "Your game" })
      const tablist = screen.getByRole("tablist", { name: "Game details" })
      expect(yourGameSection).toHaveTextContent("121h 12m played")
      expect(
        yourGameSection.compareDocumentPosition(tablist) & Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy()
      selectTab("About")
      const catalogSection = screen.getByRole("region", { name: "IGDB & HLTB" })
      expect(
        yourGameSection.compareDocumentPosition(catalogSection) & Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy()
      unmount()

      renderModal(makeUserGame({ in_library: false, sources: [] }))
      expect(screen.queryByRole("region", { name: "Your game" })).not.toBeInTheDocument()
      expect(screen.queryByRole("tablist")).not.toBeInTheDocument()
      expect(screen.getByRole("region", { name: "IGDB & HLTB" })).toBeInTheDocument()
    })

    it("caps Available On at 6 platforms with a +N more toggle and aria-expanded", async () => {
      const platforms = [
        "PC (Microsoft Windows)",
        "PlayStation 5",
        "PlayStation 4",
        "Xbox Series X|S",
        "Xbox One",
        "Nintendo Switch",
        "Linux",
        "Mac",
      ]
      renderModal(makeUserGame({ game: { ...makeUserGame().game, igdb_platforms: platforms } }))
      selectTab("About")

      expect(screen.getByTitle("Available on PC (Microsoft Windows)")).toBeInTheDocument()
      expect(screen.getByTitle("Available on Nintendo Switch")).toBeInTheDocument()
      expect(screen.queryByTitle("Available on Linux")).not.toBeInTheDocument()
      expect(screen.queryByTitle("Available on Mac")).not.toBeInTheDocument()

      const expandBtn = screen.getByRole("button", { name: "+2 more" })
      expect(expandBtn).toHaveAttribute("aria-expanded", "false")
      await userEvent.click(expandBtn)

      expect(screen.getByTitle("Available on Linux")).toBeInTheDocument()
      expect(screen.getByTitle("Available on Mac")).toBeInTheDocument()

      const collapseBtn = screen.getByRole("button", { name: "Show less" })
      expect(collapseBtn).toHaveAttribute("aria-expanded", "true")
      await userEvent.click(collapseBtn)
      expect(screen.queryByTitle("Available on Linux")).not.toBeInTheDocument()
    })

    it("truncates long synopses with a Show more / Show less toggle and aria-expanded", async () => {
      const longDescription = "A ".repeat(200).trim()
      renderModal(makeUserGame({ game: { ...makeUserGame().game, description: longDescription } }))
      selectTab("About")

      const paragraph = screen.getByText(longDescription)
      expect(paragraph).toHaveClass("line-clamp-4")

      const showMoreBtn = screen.getByRole("button", { name: "Show more" })
      expect(showMoreBtn).toHaveAttribute("aria-expanded", "false")
      await userEvent.click(showMoreBtn)
      expect(paragraph).not.toHaveClass("line-clamp-4")

      const showLessBtn = screen.getByRole("button", { name: "Show less" })
      expect(showLessBtn).toHaveAttribute("aria-expanded", "true")
      await userEvent.click(showLessBtn)
      expect(paragraph).toHaveClass("line-clamp-4")
    })
  })

  describe("Tabs and Manage row", () => {
    it("defaults to My Progress tab with progress count and always-visible Manage row", () => {
      const currentGame = makeUserGame({
        achievement_unlocked: 357,
        achievement_count: 501,
        status_locked: true,
        game: { ...makeUserGame().game, igdb_id: 12345 },
      })
      render(
        <GameDetailModal
          userGame={currentGame}
          open={true}
          onOpenChange={vi.fn()}
          libraryGames={[
            currentGame,
            makeUserGame({ id: 2, game: { ...makeUserGame().game, id: 2, name: "Other" } }),
          ]}
          onMerge={vi.fn()}
        />
      )

      const progressTab = screen.getByRole("tab", { name: /My Progress/i })
      expect(progressTab).toHaveAttribute("aria-selected", "true")
      expect(progressTab).toHaveTextContent("(357/501)")

      expect(screen.getByText("Manage:")).toBeInTheDocument()
      expect(screen.getByRole("button", { name: "Merge duplicate" })).toBeInTheDocument()
      expect(screen.getByRole("button", { name: "Reset to auto" })).toBeInTheDocument()
      expect(screen.getByRole("button", { name: "Hide" })).toBeInTheDocument()
      expect(screen.getByRole("button", { name: "Wrong match?" })).toBeInTheDocument()
      expect(screen.queryByRole("region", { name: "IGDB & HLTB" })).not.toBeInTheDocument()
    })

    it("switches to About and Review tabs and shows a dot indicator when a review exists", async () => {
      const { getReviewForGame } = await import("@/lib/api")
      ;(getReviewForGame as ReturnType<typeof vi.fn>).mockResolvedValue({
        id: 1,
        user_id: 1,
        game_id: 1,
        review_text: "Loved it.",
        rating: 9,
        would_recommend: true,
        created_at: "2024-01-01T00:00:00Z",
        updated_at: "2024-01-01T00:00:00Z",
      })

      renderModal(
        makeUserGame({
          game: {
            ...makeUserGame().game,
            steam_appid: 570,
            igdb_id: 12345,
          },
        })
      )

      await waitFor(() => {
        expect(screen.getByLabelText("Has saved review")).toBeInTheDocument()
      })

      await userEvent.click(screen.getByRole("tab", { name: "About" }))
      expect(screen.getByRole("region", { name: "IGDB & HLTB" })).toBeInTheDocument()
      expect(screen.getByRole("link", { name: /View on Steam/i })).toBeInTheDocument()
      expect(screen.getByRole("link", { name: /View on IGDB/i })).toBeInTheDocument()

      await userEvent.click(screen.getByRole("tab", { name: /Review/i }))
      expect(await screen.findByText(/Review for Dota 2/i)).toBeInTheDocument()
    })

    it("navigates across tabs with ArrowRight and ArrowLeft keys", async () => {
      const user = userEvent.setup()
      renderModal(makeUserGame())

      const progressTab = screen.getByRole("tab", { name: /My Progress/i })
      const aboutTab = screen.getByRole("tab", { name: "About" })
      const reviewTab = screen.getByRole("tab", { name: /Review/i })

      progressTab.focus()
      await user.keyboard("{ArrowRight}")
      expect(aboutTab).toHaveAttribute("aria-selected", "true")
      expect(aboutTab).toHaveFocus()

      await user.keyboard("{ArrowRight}")
      expect(reviewTab).toHaveAttribute("aria-selected", "true")
      expect(reviewTab).toHaveFocus()

      await user.keyboard("{ArrowLeft}")
      expect(aboutTab).toHaveAttribute("aria-selected", "true")
      expect(aboutTab).toHaveFocus()
    })

    it("resets active tab back to My Progress when switching games", async () => {
      const user = userEvent.setup()
      const gameA = makeUserGame({ id: 1, game: { ...makeUserGame().game, id: 1, name: "Game A" } })
      const gameB = makeUserGame({ id: 2, game: { ...makeUserGame().game, id: 2, name: "Game B" } })

      const { rerender } = render(
        <GameDetailModal userGame={gameA} open={true} onOpenChange={vi.fn()} />
      )

      await user.click(screen.getByRole("tab", { name: "About" }))
      expect(screen.getByRole("tab", { name: "About" })).toHaveAttribute("aria-selected", "true")

      rerender(<GameDetailModal userGame={gameB} open={true} onOpenChange={vi.fn()} />)
      expect(screen.getByRole("tab", { name: /My Progress/i })).toHaveAttribute("aria-selected", "true")
    })

    it("sets accessible group and pressed states on status pills and rating stars", () => {
      renderModal(makeUserGame({ status: "playing", personal_rating: 7 }))

      expect(screen.getByRole("button", { name: "Playing" })).toHaveAttribute("aria-pressed", "true")
      expect(screen.getByRole("button", { name: "Backlog" })).toHaveAttribute("aria-pressed", "false")

      expect(screen.getByRole("group", { name: "Rating" })).toBeInTheDocument()
      expect(screen.getByRole("button", { name: "Rate 7 out of 10" })).toHaveAttribute("aria-pressed", "true")
      expect(screen.getByRole("button", { name: "Rate 8 out of 10" })).toHaveAttribute("aria-pressed", "false")
    })

    it("hides tabs and Manage row for unowned games and renders catalog metadata directly", () => {
      renderModal(
        makeUserGame({
          in_library: false,
          sources: [],
          game: {
            ...makeUserGame().game,
            igdb_platforms: ["Nintendo Switch"],
          },
        })
      )

      expect(screen.queryByRole("tablist")).not.toBeInTheDocument()
      expect(screen.queryByText("Manage:")).not.toBeInTheDocument()
      expect(screen.getByRole("region", { name: "IGDB & HLTB" })).toBeInTheDocument()
      expect(screen.getByText("Nintendo Switch Exclusive")).toBeInTheDocument()
    })
  })
})
