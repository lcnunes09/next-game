/**
 * Unit tests for components/StatsOverview.tsx
 *
 * Covers:
 * - Renders all four stat cards
 * - Displays correct numeric values
 * - Shows "since {year}" when library_since_year is set
 * - Falls back to avg playtime subtitle when library_since_year is null
 */
import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { StatsOverview } from "@/components/StatsOverview"
import type { LibraryStats } from "@/types"

function makeStats(overrides: Partial<LibraryStats> = {}): LibraryStats {
  return {
    total_games: 120,
    played_count: 40,
    backlog_count: 75,
    playing_count: 5,
    paused_count: 2,
    abandoned_count: 3,
    total_playtime_hours: 1500,
    avg_playtime_hours: 12.5,
    library_since_year: 2018,
    recently_active_count: 10,
    avg_achievement_completion: 42.7,
    perfect_games: 8,
    perfect_games_achievement_count: 2,
    games_with_achievements: 30,
    games_no_achievement_system: 90,
    total_achievements_unlocked: 150,
    total_achievements_possible: 300,
    avg_rarity_score: 0.5,
    top_played: [],
    top_played_this_year: [],
    top_genres: [],
    ...overrides,
  }
}

describe("StatsOverview", () => {
  it("renders the Total Games card with the correct count", () => {
    render(<StatsOverview stats={makeStats()} />)
    expect(screen.getByText("Total Games")).toBeInTheDocument()
    expect(screen.getByText("120")).toBeInTheDocument()
  })

  it("renders the played and backlog sub-counts", () => {
    render(<StatsOverview stats={makeStats()} />)
    expect(screen.getByText(/40 played/)).toBeInTheDocument()
    expect(screen.getByText(/75 backlog/)).toBeInTheDocument()
  })

  it("renders the Hours Played card", () => {
    render(<StatsOverview stats={makeStats()} />)
    expect(screen.getByText("Hours Played")).toBeInTheDocument()
    expect(screen.getByText("1,500h")).toBeInTheDocument()
  })

  it("shows 'since {year}' subtitle when library_since_year is set", () => {
    render(<StatsOverview stats={makeStats({ library_since_year: 2018 })} />)
    expect(screen.getByText("since 2018")).toBeInTheDocument()
  })

  it("shows avg playtime subtitle when library_since_year is null", () => {
    render(<StatsOverview stats={makeStats({ library_since_year: null })} />)
    expect(screen.getByText(/12\.5h avg\/game/)).toBeInTheDocument()
  })

  it("renders the In Progress card showing the playing count", () => {
    render(<StatsOverview stats={makeStats({ playing_count: 5, paused_count: 2, abandoned_count: 3 })} />)
    expect(screen.getByText("In Progress")).toBeInTheDocument()
    expect(screen.getByText("5")).toBeInTheDocument()
    // paused_count + abandoned_count = 5
    expect(screen.getByText(/5 paused \/ abandoned/)).toBeInTheDocument()
  })

  it("renders the Completion Rate card with rounded percentage", () => {
    render(<StatsOverview stats={makeStats({ avg_achievement_completion: 42.7, perfect_games: 8 })} />)
    expect(screen.getByText("Completion Rate")).toBeInTheDocument()
    expect(screen.getByText("43%")).toBeInTheDocument()
    expect(screen.getByText("8 perfect · avg over played games")).toBeInTheDocument()
  })
})
