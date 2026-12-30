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
    vi.mocked(mergeLibraryGames).mockReset()
  })

  it("filters candidates, swaps keep/merge direction, and submits the merge", async () => {
    const user = userEvent.setup()
    const onMerged = vi.fn()
    const onOpenChange = vi.fn()
    const dupMerged = { ...dup, merge_id: 101 }
    vi.mocked(mergeLibraryGames).mockResolvedValue(dupMerged)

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
    expect(onMerged).toHaveBeenCalledWith(dupMerged, current.game.name)
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it("parses 409 conflict details, requires acknowledgement checkbox, and retries with allow_same_platform_conflict=true", async () => {
    const user = userEvent.setup()
    const onMerged = vi.fn()
    vi.mocked(mergeLibraryGames)
      .mockRejectedValueOnce(
        new ApiError(
          409,
          'API error 409: {"detail":{"code":"same_platform_conflict","message":"These entries appear to be separate purchases (owned separately on ps4: [\'CUSA19500_00\'] and [\'NPWR20850_00\']). Confirm if you want to merge them anyway."}}'
        )
      )
      .mockResolvedValueOnce({ ...current, merge_id: 102 })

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
    expect(alert).toHaveTextContent("PS4")
    const listItems = alert.querySelectorAll("li")
    expect(listItems).toHaveLength(2)
    expect(listItems[0]).toHaveTextContent(/Keep \(Mass Effect\):/i)
    expect(listItems[0]).toHaveTextContent("NPWR20850_00")
    expect(listItems[0]).not.toHaveTextContent("CUSA19500_00")
    expect(listItems[1]).toHaveTextContent(/Merge into it \(Legendary Edition: Mass Effect\):/i)
    expect(listItems[1]).toHaveTextContent("CUSA19500_00")
    expect(listItems[1]).not.toHaveTextContent("NPWR20850_00")
    expect(alert).not.toHaveTextContent('{"detail"')

    const mergeAnyway = screen.getByRole("button", { name: "Merge anyway" })
    expect(mergeAnyway).toBeDisabled()

    const checkbox = screen.getByRole("checkbox", {
      name: /understand these are separate entries on PS4/i,
    })
    expect(checkbox).not.toBeChecked()

    await user.click(checkbox)
    expect(mergeAnyway).toBeEnabled()

    await user.click(mergeAnyway)

    await waitFor(() => {
      expect(mergeLibraryGames).toHaveBeenLastCalledWith({
        winner_game_id: 1,
        loser_game_id: 2,
        allow_same_platform_conflict: true,
      })
    })
    expect(onMerged).toHaveBeenCalledWith({ ...current, merge_id: 102 }, dup.game.name)
  })

  it("falls back to raw detail message when 409 message cannot be parsed", async () => {
    const user = userEvent.setup()
    vi.mocked(mergeLibraryGames).mockRejectedValueOnce(
      new ApiError(
        409,
        'API error 409: {"detail":{"code":"same_platform_conflict","message":"These entries conflict in an unexpected format."}}'
      )
    )

    render(
      <MergeGameDialog
        open
        onOpenChange={vi.fn()}
        currentGame={current}
        libraryGames={[current, dup]}
        onMerged={vi.fn()}
      />
    )

    await user.click(screen.getByRole("button", { name: /Legendary Edition: Mass Effect/i }))
    await user.click(screen.getByRole("button", { name: "Merge games" }))

    const alert = await screen.findByRole("alert")
    expect(alert).toHaveTextContent("These entries conflict in an unexpected format.")
    expect(alert).not.toHaveTextContent('{"detail"')
    expect(screen.getByRole("button", { name: "Merge anyway" })).toBeDisabled()
  })

  it("displays multiple platform IDs on their respective keep and merge lines", async () => {
    const user = userEvent.setup()
    vi.mocked(mergeLibraryGames).mockRejectedValueOnce(
      new ApiError(
        409,
        'API error 409: {"detail":{"code":"same_platform_conflict","message":"These entries appear to be separate purchases (owned separately on ps4: [\'CUSA1\', \'CUSA2\'] and [\'NPWR1\', \'NPWR2\']). Confirm if you want to merge them anyway."}}'
      )
    )

    render(
      <MergeGameDialog
        open
        onOpenChange={vi.fn()}
        currentGame={current}
        libraryGames={[current, dup]}
        onMerged={vi.fn()}
      />
    )

    await user.click(screen.getByRole("button", { name: /Legendary Edition: Mass Effect/i }))
    await user.click(screen.getByRole("button", { name: "Merge games" }))

    const alert = await screen.findByRole("alert")
    const listItems = alert.querySelectorAll("li")
    expect(listItems).toHaveLength(2)
    expect(listItems[0]).toHaveTextContent("NPWR1, NPWR2")
    expect(listItems[1]).toHaveTextContent("CUSA1, CUSA2")
  })

  it("falls back to the raw detail message when either conflict ID list is empty", async () => {
    const user = userEvent.setup()
    const rawDetail =
      "These entries appear to be separate purchases (owned separately on ps4: [] and ['NPWR20850_00']). Confirm if you want to merge them anyway."
    vi.mocked(mergeLibraryGames).mockRejectedValueOnce(
      new ApiError(
        409,
        `API error 409: {"detail":{"code":"same_platform_conflict","message":"${rawDetail}"}}`
      )
    )

    render(
      <MergeGameDialog
        open
        onOpenChange={vi.fn()}
        currentGame={current}
        libraryGames={[current, dup]}
        onMerged={vi.fn()}
      />
    )

    await user.click(screen.getByRole("button", { name: /Legendary Edition: Mass Effect/i }))
    await user.click(screen.getByRole("button", { name: "Merge games" }))

    const alert = await screen.findByRole("alert")
    expect(alert).toHaveTextContent(rawDetail)
    expect(alert.querySelectorAll("li")).toHaveLength(0)
  })

  it("falls back to a default message when the 409 response body is empty", async () => {
    const user = userEvent.setup()
    vi.mocked(mergeLibraryGames).mockRejectedValueOnce(
      new ApiError(409, "API error 409: ")
    )

    render(
      <MergeGameDialog
        open
        onOpenChange={vi.fn()}
        currentGame={current}
        libraryGames={[current, dup]}
        onMerged={vi.fn()}
      />
    )

    await user.click(screen.getByRole("button", { name: /Legendary Edition: Mass Effect/i }))
    await user.click(screen.getByRole("button", { name: "Merge games" }))

    const alert = await screen.findByRole("alert")
    expect(alert).toHaveTextContent(
      "Both entries appear to be separate purchases on the same platform. Confirm to merge them anyway."
    )
    expect(alert).not.toHaveTextContent("API error 409")
  })

  it("resets conflict warning and acknowledgement checkbox when swapping keep/merge", async () => {
    const user = userEvent.setup()
    vi.mocked(mergeLibraryGames)
      .mockRejectedValueOnce(
        new ApiError(
          409,
          'API error 409: {"detail":{"code":"same_platform_conflict","message":"These entries appear to be separate purchases (owned separately on steam: [\'100\'] and [\'200\']). Confirm if you want to merge them anyway."}}'
        )
      )
      .mockRejectedValueOnce(
        new ApiError(
          409,
          'API error 409: {"detail":{"code":"same_platform_conflict","message":"These entries appear to be separate purchases (owned separately on steam: [\'200\'] and [\'100\']). Confirm if you want to merge them anyway."}}'
        )
      )

    render(
      <MergeGameDialog
        open
        onOpenChange={vi.fn()}
        currentGame={current}
        libraryGames={[current, dup]}
        onMerged={vi.fn()}
      />
    )

    await user.click(screen.getByRole("button", { name: /Legendary Edition: Mass Effect/i }))
    await user.click(screen.getByRole("button", { name: "Merge games" }))
    await user.click(await screen.findByRole("checkbox", { name: /Steam/i }))
    expect(screen.getByRole("button", { name: "Merge anyway" })).toBeEnabled()

    await user.click(screen.getByRole("button", { name: /swap keep \/ merge/i }))
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: "Merge games" }))
    expect(await screen.findByRole("checkbox", { name: /Steam/i })).not.toBeChecked()
    expect(screen.getByRole("button", { name: "Merge anyway" })).toBeDisabled()
  })

  it("resets conflict warning and acknowledgement checkbox when selecting a different candidate", async () => {
    const user = userEvent.setup()
    vi.mocked(mergeLibraryGames)
      .mockRejectedValueOnce(
        new ApiError(
          409,
          'API error 409: {"detail":{"code":"same_platform_conflict","message":"These entries appear to be separate purchases (owned separately on ps4: [\'CUSA1\'] and [\'CUSA2\']). Confirm if you want to merge them anyway."}}'
        )
      )
      .mockRejectedValueOnce(
        new ApiError(
          409,
          'API error 409: {"detail":{"code":"same_platform_conflict","message":"These entries appear to be separate purchases (owned separately on ps4: [\'CUSA3\'] and [\'CUSA2\']). Confirm if you want to merge them anyway."}}'
        )
      )

    render(
      <MergeGameDialog
        open
        onOpenChange={vi.fn()}
        currentGame={current}
        libraryGames={[current, dup, unrelated]}
        onMerged={vi.fn()}
      />
    )

    await user.click(screen.getByRole("button", { name: /Legendary Edition: Mass Effect/i }))
    await user.click(screen.getByRole("button", { name: "Merge games" }))
    await user.click(await screen.findByRole("checkbox", { name: /PS4/i }))

    await user.click(screen.getByRole("button", { name: /Hades/i }))
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: "Merge games" }))
    expect(await screen.findByRole("checkbox", { name: /PS4/i })).not.toBeChecked()
    expect(screen.getByRole("button", { name: "Merge anyway" })).toBeDisabled()
  })

  it("resets conflict warning and acknowledgement checkbox when closing and reopening the dialog", async () => {
    const user = userEvent.setup()
    const onOpenChange = vi.fn()
    vi.mocked(mergeLibraryGames)
      .mockRejectedValueOnce(
        new ApiError(
          409,
          'API error 409: {"detail":{"code":"same_platform_conflict","message":"These entries appear to be separate purchases (owned separately on ps4: [\'CUSA1\'] and [\'CUSA2\']). Confirm if you want to merge them anyway."}}'
        )
      )
      .mockRejectedValueOnce(
        new ApiError(
          409,
          'API error 409: {"detail":{"code":"same_platform_conflict","message":"These entries appear to be separate purchases (owned separately on ps4: [\'CUSA1\'] and [\'CUSA2\']). Confirm if you want to merge them anyway."}}'
        )
      )

    const { rerender } = render(
      <MergeGameDialog
        open
        onOpenChange={onOpenChange}
        currentGame={current}
        libraryGames={[current, dup]}
        onMerged={vi.fn()}
      />
    )

    await user.click(screen.getByRole("button", { name: /Legendary Edition: Mass Effect/i }))
    await user.click(screen.getByRole("button", { name: "Merge games" }))
    await user.click(await screen.findByRole("checkbox", { name: /PS4/i }))

    await user.click(screen.getByRole("button", { name: "Cancel" }))
    expect(onOpenChange).toHaveBeenCalledWith(false)

    rerender(
      <MergeGameDialog
        open={false}
        onOpenChange={onOpenChange}
        currentGame={current}
        libraryGames={[current, dup]}
        onMerged={vi.fn()}
      />
    )
    rerender(
      <MergeGameDialog
        open
        onOpenChange={onOpenChange}
        currentGame={current}
        libraryGames={[current, dup]}
        onMerged={vi.fn()}
      />
    )

    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: /Legendary Edition: Mass Effect/i }))
    await user.click(screen.getByRole("button", { name: "Merge games" }))
    expect(await screen.findByRole("checkbox", { name: /PS4/i })).not.toBeChecked()
    expect(screen.getByRole("button", { name: "Merge anyway" })).toBeDisabled()
  })
})
