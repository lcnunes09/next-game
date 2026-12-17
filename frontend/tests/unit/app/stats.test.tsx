import { describe, it, expect, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import type { LibraryStats } from "@/types"

const stats: LibraryStats = {
  total_games: 3,
  total_playtime_hours: 26,
  avg_playtime_hours: 8.7,
  library_since_year: 2019,
  recently_active_count: 1,
  played_count: 1,
  playing_count: 1,
  backlog_count: 1,
  paused_count: 0,
  abandoned_count: 0,
  total_achievements_unlocked: 15,
  total_achievements_possible: 20,
  perfect_games: 0,
  perfect_games_achievement_count: 0,
  games_with_achievements: 2,
  games_no_achievement_system: 1,
  avg_achievement_completion: 75,
  avg_rarity_score: 19.34,
  top_played: [],
  top_played_this_year: [],
  top_genres: [],
}

vi.mock("@/lib/api", () => ({ getStats: vi.fn().mockResolvedValue(stats) }))

const StatsPage = (await import("@/app/(app)/stats/page")).default

describe("StatsPage", () => {
  it("says what the rarity score's scale means under the number", async () => {
    render(<StatsPage />)
    expect(await screen.findByText("19.3")).toBeInTheDocument()
    expect(screen.getByText("Out of 100 · higher means rarer")).toBeInTheDocument()
  })
})
