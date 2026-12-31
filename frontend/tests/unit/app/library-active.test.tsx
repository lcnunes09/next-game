import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import LibraryPage from "@/app/(app)/library/page"
import type { LibraryStats, UserGame } from "@/types"

vi.mock("next/dynamic", () => ({ default: () => () => null }))
vi.mock("@tanstack/react-virtual", () => ({
  useWindowVirtualizer: ({ count }: { count: number }) => ({
    getTotalSize: () => count * 268,
    getVirtualItems: () =>
      Array.from({ length: count }, (_, index) => ({ key: index, index, start: index * 268 })),
    measureElement: () => {},
  }),
}))
vi.mock("@/components/SessionProvider", () => ({
  useSession: () => ({ steamId: "76561198000000001", name: "Tester", avatar: "" }),
}))
vi.mock("@/lib/hooks/useSyncStatus", () => ({
  useSyncStatus: () => ({ status: null, refresh: vi.fn() }),
}))
vi.mock("@/lib/hooks/useSourcesVisibility", () => ({
  useSourcesVisibility: () => ({ visible: false, dot: "none", toggle: vi.fn() }),
}))
vi.mock("@/lib/hooks/useReadyNotice", () => ({
  useReadyNotice: () => ({ notice: null, dismiss: vi.fn() }),
}))
vi.mock("@/lib/hooks/useNow", () => ({
  useNow: () => Date.now(),
}))
vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api")
  return {
    ...actual,
    getLibrary: vi.fn(),
    getStats: vi.fn(),
    getPlatforms: vi.fn().mockResolvedValue([]),
  }
})

import { getLibrary, getStats } from "@/lib/api"

function makeGame(id: number, name: string, overrides: Partial<UserGame> = {}): UserGame {
  return {
    id,
    playtime_minutes: 120,
    playtime_2weeks: 0,
    achievement_count: 10,
    achievement_unlocked: 5,
    achievement_score: 50,
    status: "playing",
    status_locked: false,
    is_favorite: false,
    hidden: false,
    personal_rating: null,
    notes: null,
    last_played: "2026-12-28T00:00:00Z",
    platforms: ["steam"],
    sources: [],
    active: false,
    auto_pause_skipped_no_date: false,
    game: {
      id,
      steam_appid: id,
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

const baseStats: LibraryStats = {
  total_games: 3,
  total_playtime_hours: 10,
  avg_playtime_hours: 3.3,
  library_since_year: 2020,
  recently_active_count: 1,
  active_count: 1,
  active_window_days: 7,
  played_count: 1,
  playing_count: 2,
  backlog_count: 0,
  paused_count: 0,
  abandoned_count: 0,
  total_achievements_unlocked: 5,
  total_achievements_possible: 10,
  perfect_games: 0,
  perfect_games_achievement_count: 0,
  games_with_achievements: 1,
  games_no_achievement_system: 0,
  avg_achievement_completion: 50,
  avg_rarity_score: 0,
  top_played: [],
  top_played_this_year: [],
  top_genres: [],
}

describe("LibraryPage — Actively Playing and undated Playing triage", () => {
  beforeEach(() => {
    localStorage.clear()
    vi.clearAllMocks()
    vi.mocked(getStats).mockResolvedValue(baseStats)
  })

  it("hides the Actively Playing shelf when no game is active", async () => {
    vi.mocked(getLibrary).mockResolvedValue([
      makeGame(1, "Older Playing", { status: "playing", active: false }),
    ])

    render(<LibraryPage />)
    await screen.findByRole("heading", { name: "Older Playing" })
    expect(screen.queryByRole("region", { name: "Actively Playing" })).not.toBeInTheDocument()
  })

  it("shows the Actively Playing shelf and filters by active flag across statuses", async () => {
    vi.mocked(getLibrary).mockResolvedValue([
      makeGame(1, "Replayed Classic", { status: "played", active: true, game: { ...makeGame(1, "Replayed Classic").game, genres: ["RPG"] } }),
      makeGame(2, "Stale Playing", { status: "playing", active: false }),
      makeGame(3, "Undated PSN Title", {
        status: "playing",
        active: false,
        last_played: null,
        auto_pause_skipped_no_date: true,
      }),
    ])

    render(<LibraryPage />)

    const shelf = await screen.findByRole("region", { name: "Actively Playing" })
    expect(within(shelf).getByRole("heading", { name: "Replayed Classic" })).toBeInTheDocument()
    expect(within(shelf).queryByRole("heading", { name: "Stale Playing" })).not.toBeInTheDocument()
    expect(within(shelf).queryByText("Playing")).not.toBeInTheDocument()
    expect(within(shelf).queryByText("RPG")).not.toBeInTheDocument()

    // Actively Playing tab includes the replayed `played` game.
    await userEvent.click(screen.getByRole("button", { name: /Actively Playing/i }))
    await waitFor(() => expect(screen.getByText("1 games")).toBeInTheDocument())

    // Playing tab shows the undated warning banner and "Show only these" narrows the grid.
    await userEvent.click(screen.getByRole("button", { name: "Playing" }))
    const banner = await screen.findByRole("status")
    expect(banner).toHaveTextContent(/1 Playing game has no last-played date/i)
    await userEvent.click(within(banner).getByRole("button", { name: "Show only these" }))
    await waitFor(() => expect(screen.getByText("1 games")).toBeInTheDocument())
    expect(screen.getByRole("heading", { name: "Undated PSN Title" })).toBeInTheDocument()
    expect(screen.queryByRole("heading", { name: "Stale Playing" })).not.toBeInTheDocument()
  })

  it("filters library games with the Trophy Hunt pill and shows accurate count", async () => {
    vi.mocked(getLibrary).mockResolvedValue([
      makeGame(1, "Hunted Classic", { status: "played", trophy_hunting: true, trophy_hunt_goal: "full" }),
      makeGame(2, "Normal Game", { status: "playing", trophy_hunting: false }),
      makeGame(3, "Hunted Backlog", { status: "backlog", trophy_hunting: true, trophy_hunt_goal: "base" }),
    ])

    render(<LibraryPage />)

    await screen.findByRole("heading", { name: "Hunted Classic" })
    const huntBtn = screen.getByRole("button", { name: /Trophy Hunt/i })
    expect(huntBtn).toHaveTextContent("2")

    await userEvent.click(huntBtn)
    await waitFor(() => expect(screen.getByText("2 games")).toBeInTheDocument())
    expect(screen.getByRole("heading", { name: "Hunted Classic" })).toBeInTheDocument()
    expect(screen.getByRole("heading", { name: "Hunted Backlog" })).toBeInTheDocument()
    expect(screen.queryByRole("heading", { name: "Normal Game" })).not.toBeInTheDocument()
  })

  it("shows filter empty-state copy when Trophy Hunt filter matches zero games", async () => {
    vi.mocked(getLibrary).mockResolvedValue([
      makeGame(1, "Normal Game", { status: "playing", trophy_hunting: false }),
    ])

    render(<LibraryPage />)

    await screen.findByRole("heading", { name: "Normal Game" })
    await userEvent.click(screen.getByRole("button", { name: /Trophy Hunt/i }))

    expect(await screen.findByText("Try adjusting your filters.")).toBeInTheDocument()
    expect(screen.queryByText(/Your library is empty/i)).not.toBeInTheDocument()
  })
})
