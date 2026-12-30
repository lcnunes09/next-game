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
      userGame,
    }: {
      open: boolean
      onMerge?: (survivor: LibraryMergeResponse, loserName?: string) => void
      userGame: UserGame | null
    }) {
      if (!open || !userGame || !onMerge) return null
      return (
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
    undoLibraryMerge: vi.fn(),
  }
})

import { ApiError, getLibrary, getStats, undoLibraryMerge } from "@/lib/api"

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

describe("LibraryPage post-merge undo banner", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(getLibrary).mockResolvedValue([makeGame(1, "Surviving Game")])
    vi.mocked(getStats).mockResolvedValue(stats)
    vi.mocked(undoLibraryMerge).mockResolvedValue({
      merge_id: 42,
      undone_at: "2026-12-30T11:00:00Z",
      winner: makeGame(1, "Surviving Game"),
      restored: makeGame(2, "Duplicate Entry"),
    })
  })

  it("shows dismissible undo banner above the game grid after manual merge and restores both entries on Undo", async () => {
    render(<LibraryPage />)
    const user = userEvent.setup()

    await waitFor(() => {
      expect(screen.getByText("Surviving Game")).toBeInTheDocument()
    })

    await user.click(screen.getByText("Surviving Game"))
    await user.click(await screen.findByRole("button", { name: "Trigger merge" }))

    const banner = await screen.findByRole("status")
    expect(banner).toHaveTextContent(/Duplicate Entry/i)
    expect(banner).toHaveTextContent(/Surviving Game/i)

    const gameCard = screen.getByRole("heading", { name: "Surviving Game" })
    expect(
      banner.compareDocumentPosition(gameCard) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy()

    await user.click(screen.getByRole("button", { name: /^undo$/i }))

    await waitFor(() => {
      expect(undoLibraryMerge).toHaveBeenCalledWith(42)
      expect(toast.success).toHaveBeenCalledWith(expect.stringMatching(/restored/i))
    })
    expect(screen.queryByRole("status")).not.toBeInTheDocument()
  })

  it("dismisses the undo banner when clicking the dismiss button", async () => {
    render(<LibraryPage />)
    const user = userEvent.setup()

    await waitFor(() => {
      expect(screen.getByText("Surviving Game")).toBeInTheDocument()
    })

    await user.click(screen.getByText("Surviving Game"))
    await user.click(await screen.findByRole("button", { name: "Trigger merge" }))

    expect(await screen.findByRole("status")).toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: /dismiss merge notice/i }))
    expect(screen.queryByRole("status")).not.toBeInTheDocument()
  })

  it("surfaces backend detail.message on 409 undo conflict", async () => {
    vi.mocked(undoLibraryMerge).mockRejectedValueOnce(
      new ApiError(
        409,
        'API error 409: {"detail":{"code":"newer_merge_exists","message":"Undo the newer merge involving this game first."}}',
      ),
    )

    render(<LibraryPage />)
    const user = userEvent.setup()

    await waitFor(() => {
      expect(screen.getByText("Surviving Game")).toBeInTheDocument()
    })

    await user.click(screen.getByText("Surviving Game"))
    await user.click(await screen.findByRole("button", { name: "Trigger merge" }))

    await user.click(await screen.findByRole("button", { name: /^undo$/i }))

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith("Undo the newer merge involving this game first.")
    })
  })
})
