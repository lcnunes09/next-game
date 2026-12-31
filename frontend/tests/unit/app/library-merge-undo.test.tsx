import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { toast } from "sonner"
import LibraryPage from "@/app/(app)/library/page"
import type { LibraryMergeResponse, LibraryStats, UserGame } from "@/types"

vi.mock("sonner", () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}))

vi.mock("next/dynamic", () => ({
  default: () => {
    return function MockModal({
      open,
      onMerge,
      onUpdate,
      userGame,
    }: {
      open: boolean
      onMerge?: (survivor: LibraryMergeResponse, loserName?: string) => void
      onUpdate?: (updated: UserGame) => void
      userGame: UserGame | null
    }) {
      if (!open || !userGame) return null
      return (
        <div>
          <span data-testid="modal-playtime">{userGame.playtime_minutes}</span>
          {onMerge && (
            <button
              type="button"
              onClick={() =>
                onMerge(
                  { ...userGame, merge_id: 42 },
                  "Duplicate Entry",
                )
              }
            >
              Trigger merge
            </button>
          )}
          {onUpdate && (
            <button
              type="button"
              onClick={() =>
                onUpdate({
                  ...userGame,
                  playtime_minutes: 60,
                })
              }
            >
              Trigger undo update
            </button>
          )}
        </div>
      )
    }
  },
}))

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

function makeGame(id: number, name: string): UserGame {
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
  }
}

const stats: LibraryStats = {
  total_games: 1,
  total_playtime_hours: 2,
  avg_playtime_hours: 2,
  library_since_year: 2024,
  recently_active_count: 1,
  active_count: 1,
  active_window_days: 7,
  played_count: 0,
  playing_count: 1,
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

describe("LibraryPage post-merge feedback", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(getLibrary).mockResolvedValue([makeGame(1, "Surviving Game")])
    vi.mocked(getStats).mockResolvedValue(stats)
  })

  it("shows a toast pointing to game details and Settings instead of a top-of-page banner", async () => {
    render(<LibraryPage />)
    const user = userEvent.setup()

    await waitFor(() => {
      expect(screen.getByText("Surviving Game")).toBeInTheDocument()
    })

    await user.click(screen.getByText("Surviving Game"))
    await user.click(await screen.findByRole("button", { name: "Trigger merge" }))

    await waitFor(() => {
      expect(toast.success).toHaveBeenCalledWith(
        "Merged — undo anytime in this game's details or Settings."
      )
    })
    expect(screen.queryByRole("status")).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /^undo$/i })).not.toBeInTheDocument()
    expect(getLibrary).toHaveBeenCalledTimes(2)
  })

  it("updates the open modal's userGame prop when onUpdate fires for the selected game", async () => {
    render(<LibraryPage />)
    const user = userEvent.setup()

    await waitFor(() => {
      expect(screen.getByText("Surviving Game")).toBeInTheDocument()
    })

    await user.click(screen.getByText("Surviving Game"))
    expect(await screen.findByTestId("modal-playtime")).toHaveTextContent("120")

    await user.click(screen.getByRole("button", { name: "Trigger undo update" }))
    await waitFor(() => {
      expect(screen.getByTestId("modal-playtime")).toHaveTextContent("60")
    })
  })
})
