/**
 * Unit tests for PatternsTab — the Insights "Patterns" tab. A finding is a
 * backend-generated headline first and evidence second; these tests confirm
 * the headline is always rendered verbatim (found / no_pattern / no_data),
 * that evidence only appears when there is data behind it, and that the tab
 * shares the loading/error/retry discipline of the other Insights tabs.
 */
import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import PatternsTab from "@/components/PatternsTab"
import type { PatternsRead } from "@/types"

const mockGetPatterns = vi.fn()

vi.mock("@/lib/api", () => ({
  getPatterns: (...args: unknown[]) => mockGetPatterns(...args),
}))

function makePatterns(overrides: Partial<PatternsRead> = {}): PatternsRead {
  return {
    length_vs_finishing: {
      status: "found",
      headline: "You finish 71% of games under 5h, but only 11% of games over 60h.",
      note: "Finish rate = games marked Played, across 155 played games with a HowLongToBeat main-story time.",
      buckets: [
        { label: "<5h", games: 28, hours: 180, finished: 20, finished_pct: 71, avg_rating: 8.5 },
        { label: "60h+", games: 9, hours: 340, finished: 1, finished_pct: 11, avg_rating: null },
      ],
    },
    shelved_playing: {
      status: "found",
      headline: "92 games are marked Playing, but only 6 were touched in the last 30 days — 63 haven't been opened in over a year (671h played).",
      note: "Based on each game's last-played date. Untouched for over a year counts as shelved.",
      total_playing: 92,
      buckets: [
        { label: "active", games: 6, hours: 113, finished: 0, finished_pct: null, avg_rating: null },
        { label: "recent", games: 4, hours: 36, finished: 0, finished_pct: null, avg_rating: null },
        { label: "stale", games: 19, hours: 635, finished: 0, finished_pct: null, avg_rating: null },
        { label: "shelved", games: 63, hours: 671, finished: 0, finished_pct: null, avg_rating: null },
      ],
      top_shelved: [
        { game_id: 1, name: "Ghost of Tsushima", hours: 202.8, personal_rating: null },
        { game_id: 2, name: "Assassin's Creed Shadows", hours: 225.7, personal_rating: null },
      ],
    },
    never_played: {
      status: "found",
      headline: "139 of 299 games (46%) have never been opened — most often Visual Novel (78%) and Point-and-click (67%).",
      note: "Never opened = zero recorded playtime. Genres shown have at least 5 owned games.",
      owned: 299,
      untouched: 139,
      untouched_pct: 46,
      by_genre: [
        { genre: "Visual Novel", owned: 9, untouched: 7, untouched_pct: 78 },
        { genre: "Point-and-click", owned: 18, untouched: 12, untouched_pct: 67 },
      ],
    },
    ...overrides,
  }
}

const NO_DATA: PatternsRead = {
  length_vs_finishing: { status: "no_data", headline: "Not enough played games with a known length yet.", note: "Play at least 20 games that HowLongToBeat has a time for (3 so far).", buckets: [] },
  shelved_playing: { status: "no_data", headline: "Not enough games marked Playing yet.", note: "Mark at least 5 games as Playing (2 now).", total_playing: 2, buckets: [], top_shelved: [] },
  never_played: { status: "no_data", headline: "Your library is still small.", note: "With at least 20 games (4 now) the share that sits unopened becomes meaningful.", owned: 4, untouched: 2, untouched_pct: null, by_genre: [] },
}

describe("PatternsTab", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockGetPatterns.mockResolvedValue(makePatterns())
  })

  it("shows loading skeletons initially", () => {
    mockGetPatterns.mockReturnValue(new Promise(() => {}))
    const { container } = render(<PatternsTab />)
    expect(container.querySelectorAll(".skeleton-shimmer").length).toBeGreaterThan(0)
  })

  it("renders every finding's backend headline verbatim", async () => {
    render(<PatternsTab />)
    await waitFor(() => {
      expect(screen.getByText("You finish 71% of games under 5h, but only 11% of games over 60h.")).toBeInTheDocument()
    })
    expect(screen.getByText(/92 games are marked Playing/)).toBeInTheDocument()
    expect(screen.getByText(/139 of 299 games \(46%\)/)).toBeInTheDocument()
    expect(screen.getByText("Length vs. finishing")).toBeInTheDocument()
    expect(screen.getByText("Shelved, not playing")).toBeInTheDocument()
    expect(screen.getByText("Bought but never played")).toBeInTheDocument()
  })

  it("shows length bars with finished counts and the average rating where one exists", async () => {
    render(<PatternsTab />)
    await waitFor(() => {
      expect(screen.getByText("20/28 · ★8.5")).toBeInTheDocument()
    })
    expect(screen.getByText("1/9 finished")).toBeInTheDocument()
    expect(screen.getAllByRole("progressbar").length).toBeGreaterThan(0)
  })

  it("labels recency bands in plain words and names the longest-shelved games", async () => {
    render(<PatternsTab />)
    await waitFor(() => {
      expect(screen.getByText("Over a year")).toBeInTheDocument()
    })
    expect(screen.getByText("Last 30 days")).toBeInTheDocument()
    expect(screen.getByText("63 games · 671h")).toBeInTheDocument()
    expect(screen.getByText("Ghost of Tsushima")).toBeInTheDocument()
    expect(screen.getByText("202.8h")).toBeInTheDocument()
  })

  it("shows unopened share per genre", async () => {
    render(<PatternsTab />)
    await waitFor(() => {
      expect(screen.getByText("7/9 unopened")).toBeInTheDocument()
    })
    expect(screen.getByText("Visual Novel")).toBeInTheDocument()
  })

  it("renders no_data findings as their note-style headline with no evidence bars", async () => {
    mockGetPatterns.mockResolvedValue(NO_DATA)
    render(<PatternsTab />)
    await waitFor(() => {
      expect(screen.getByText("Not enough played games with a known length yet.")).toBeInTheDocument()
    })
    expect(screen.getByText("Your library is still small.")).toBeInTheDocument()
    expect(screen.getByText(/Mark at least 5 games as Playing/)).toBeInTheDocument()
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument()
  })

  it("still shows evidence for a no_pattern finding — an honest null result is still a result", async () => {
    mockGetPatterns.mockResolvedValue(makePatterns({
      shelved_playing: {
        ...makePatterns().shelved_playing,
        status: "no_pattern",
        headline: "Your Playing list is genuinely active — 8 of 10 touched in the last 30 days.",
      },
    }))
    render(<PatternsTab />)
    await waitFor(() => {
      expect(screen.getByText(/genuinely active/)).toBeInTheDocument()
    })
    expect(screen.getByText("Over a year")).toBeInTheDocument()
  })

  it("shows a distinct error state on a genuine fetch failure, not a no-data headline", async () => {
    mockGetPatterns.mockRejectedValue(new Error("API Error"))
    render(<PatternsTab />)
    await waitFor(() => {
      expect(screen.getByText("Couldn't load your patterns")).toBeInTheDocument()
    })
    expect(screen.queryByText(/still small/)).not.toBeInTheDocument()
  })

  it("retries the fetch when Try again is clicked on the error state", async () => {
    mockGetPatterns.mockRejectedValueOnce(new Error("API Error"))
    const user = userEvent.setup()
    render(<PatternsTab />)
    await waitFor(() => {
      expect(screen.getByText("Couldn't load your patterns")).toBeInTheDocument()
    })
    mockGetPatterns.mockResolvedValueOnce(makePatterns())
    await user.click(screen.getByRole("button", { name: /try again/i }))
    await waitFor(() => {
      expect(screen.getByText("Length vs. finishing")).toBeInTheDocument()
    })
  })
})
