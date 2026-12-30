import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MergeGameDialog } from "@/components/MergeGameDialog"
import { ApiError, mergeLibraryGames } from "@/lib/api"
import type { UserGame } from "@/types"

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api")
  return {
    ...actual,
    mergeLibraryGames: vi.fn(),
  }
})

function makeUg(id: number, name: string, overrides: Partial<UserGame> = {}): UserGame {
  return {
    id,
    playtime_minutes: 120,
    playtime_2weeks: 0,
    achievement_count: 10,
    achievement_unlocked: 2,
    achievement_score: 20,
    status: "playing",
    status_locked: false,
    is_favorite: false,
    hidden: false,
    personal_rating: null,
    notes: null,
    last_played: "2026-12-29T00:00:00Z",
    platforms: ["ps4"],
    sources: [],
    game: {
      id,
      steam_appid: null,
      igdb_id: null,
      name,
      header_image: null,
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
    ...overrides,
  }
}

describe("MergeGameDialog", () => {
  const current = makeUg(1, "Mass Effect", { playtime_minutes: 1200, achievement_unlocked: 1, achievement_count: 11 })
  const dup = makeUg(2, "Legendary Edition: Mass Effect", { playtime_minutes: 0, achievement_unlocked: 12, achievement_count: 35 })
  const unrelated = makeUg(3, "Hades")

  beforeEach(() => {
    vi.clearAllMocks()
  })

  it("filters candidates, swaps keep/merge direction, and submits the merge", async () => {
    const user = userEvent.setup()
    const onMerged = vi.fn()
    const onOpenChange = vi.fn()
    vi.mocked(mergeLibraryGames).mockResolvedValue(dup)

    render(
      <MergeGameDialog
        open
        onOpenChange={onOpenChange}
        currentGame={current}
        libraryGames={[current, dup, unrelated]}
        onMerged={onMerged}
      />
    )

    await user.type(screen.getByLabelText(/search another game/i), "legendary")
    expect(screen.queryByRole("button", { name: /Hades/i })).not.toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: /Legendary Edition: Mass Effect/i }))
    await user.click(screen.getByRole("button", { name: /swap keep \/ merge/i }))
    await user.click(screen.getByRole("button", { name: "Merge games" }))

    await waitFor(() => {
      expect(mergeLibraryGames).toHaveBeenCalledWith({
        winner_game_id: 2,
        loser_game_id: 1,
        allow_same_platform_conflict: false,
      })
    })
    expect(onMerged).toHaveBeenCalledWith(dup)
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it("shows conflict alert on 409 and retries with allow_same_platform_conflict=true", async () => {
    const user = userEvent.setup()
    const onMerged = vi.fn()
    vi.mocked(mergeLibraryGames)
      .mockRejectedValueOnce(
        new ApiError(
          409,
          'API error 409: {"detail":{"code":"same_platform_conflict","message":"These entries appear to be separate purchases (owned separately on ps4). Confirm if you want to merge them anyway."}}'
        )
      )
      .mockResolvedValueOnce(current)

    render(
      <MergeGameDialog
        open
        onOpenChange={vi.fn()}
        currentGame={current}
        libraryGames={[current, dup]}
        onMerged={onMerged}
      />
    )

    await user.click(screen.getByRole("button", { name: /Legendary Edition: Mass Effect/i }))
    await user.click(screen.getByRole("button", { name: "Merge games" }))

    const alert = await screen.findByRole("alert")
    expect(alert).toHaveTextContent(
      "These entries appear to be separate purchases (owned separately on ps4). Confirm if you want to merge them anyway."
    )
    expect(alert).not.toHaveTextContent('{"detail"')

    await user.click(screen.getByRole("button", { name: "Merge anyway" }))

    await waitFor(() => {
      expect(mergeLibraryGames).toHaveBeenLastCalledWith({
        winner_game_id: 1,
        loser_game_id: 2,
        allow_same_platform_conflict: true,
      })
    })
    expect(onMerged).toHaveBeenCalledWith(current)
  })
})
