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
    rating_scale: {
      status: "found",
      headline: "63% of your ratings are a 10 — a 9 from you is a real reservation.",
      note: "Based on 49 personal ratings on a 1-10 scale.",
      rated: 49,
      modal_score: 10,
      modal_share_pct: 63,
      median: 10,
      histogram: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((score) => ({ score, count: score === 10 ? 31 : score >= 8 ? 7 : 0 })),
      vs_critics: {
        status: "found",
        headline: "You mostly agree with critics (correlation 0.69 across 39 games) — the biggest gaps are Forspoken (you 10/10, IGDB 59) and Overhyped (you 5/10, IGDB 90).",
        note: "Your 1-10 rating scaled to 100 against IGDB's community score.",
        pairs: 39,
        correlation: 0.69,
        disagreements: [
          { game_id: 11, name: "Forspoken", personal_rating: 10, igdb_rating: 59, delta: 41 },
          { game_id: 12, name: "Overhyped", personal_rating: 5, igdb_rating: 90, delta: -40 },
        ],
      },
    },
    hours_vs_love: {
      status: "found",
      headline: "Hours barely predict how much you love a game (correlation 0.23) — 12 of your top-rated games took under 15h.",
      note: "Your rating against hours (log scale) over 49 rated games you've played.",
      rated_played: 49,
      correlation: 0.23,
      median_rating: 10,
      median_hours: 15,
      groups: [
        { key: "loved_and_played", label: "Loved and played", count: 3, examples: [{ game_id: 21, name: "NieR: Automata", hours: 94, personal_rating: 10 }] },
        { key: "quick_loves", label: "Quick loves", count: 12, examples: [{ game_id: 22, name: "GRIS", hours: 6, personal_rating: 10 }] },
        { key: "long_hours_cooler", label: "Long hours, cooler rating", count: 2, examples: [{ game_id: 23, name: "Biomutant", hours: 75, personal_rating: 8 }] },
      ],
      run_based: [{ game_id: 24, name: "Pesticide Not Required", hours: 41, personal_rating: 6 }],
    },
    ...overrides,
  }
}

const NO_DATA: PatternsRead = {
  length_vs_finishing: { status: "no_data", headline: "Not enough played games with a known length yet.", note: "Play at least 20 games that HowLongToBeat has a time for (3 so far).", buckets: [] },
  shelved_playing: { status: "no_data", headline: "Not enough games marked Playing yet.", note: "Mark at least 5 games as Playing (2 now).", total_playing: 2, buckets: [], top_shelved: [] },
  never_played: { status: "no_data", headline: "Your library is still small.", note: "With at least 20 games (4 now) the share that sits unopened becomes meaningful.", owned: 4, untouched: 2, untouched_pct: null, by_genre: [] },
  rating_scale: {
    status: "no_data", headline: "Not enough ratings yet to see how you use the scale.", note: "Rate at least 10 games (2 so far).",
    rated: 2, modal_score: null, modal_share_pct: null, median: null, histogram: [],
    vs_critics: { status: "no_data", headline: "Not enough rated games with an IGDB score yet.", note: "Rate at least 10 games that have an IGDB rating (2 so far).", pairs: 2, correlation: null, disagreements: [] },
  },
  hours_vs_love: { status: "no_data", headline: "Not enough rated games with playtime yet.", note: "Rate at least 10 games you've played (2 so far).", rated_played: 2, correlation: null, median_rating: null, median_hours: null, groups: [], run_based: [] },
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

  it("draws the rating histogram with every count as text and names critic disagreements with their direction", async () => {
    render(<PatternsTab />)
    await waitFor(() => {
      expect(screen.getByText("Your rating scale")).toBeInTheDocument()
    })
    expect(screen.getByRole("img", { name: /Ratings given — 8: 7, 9: 7, 10: 31/ })).toBeInTheDocument()
    expect(screen.getByTitle("31 rated 10/10")).toBeInTheDocument()
    expect(screen.getByText("You vs. critics")).toBeInTheDocument()
    expect(screen.getByText(/mostly agree with critics/)).toBeInTheDocument()
    expect(screen.getByTitle("Forspoken")).toBeInTheDocument()
    expect(screen.getByText("you 10/10 · IGDB 59")).toBeInTheDocument()
    expect(screen.getByText("+41")).toBeInTheDocument()
    expect(screen.getByText("-40")).toBeInTheDocument()
  })

  it("shows the three hours-vs-love groups with counts and lists run-based games as not counted", async () => {
    render(<PatternsTab />)
    await waitFor(() => {
      expect(screen.getByText("Hours vs. love")).toBeInTheDocument()
    })
    expect(screen.getByText("Loved and played")).toBeInTheDocument()
    expect(screen.getByText("Quick loves")).toBeInTheDocument()
    expect(screen.getByText("Long hours, cooler rating")).toBeInTheDocument()
    expect(screen.getByText("12")).toBeInTheDocument()
    expect(screen.getByTitle("Biomutant")).toBeInTheDocument()
    expect(screen.getByText("75h · 8/10")).toBeInTheDocument()
    expect(screen.getByText(/not counted above/)).toBeInTheDocument()
    expect(screen.getByText("Pesticide Not Required")).toBeInTheDocument()
  })

  it("renders no_data findings as their note-style headline with no evidence bars", async () => {
    mockGetPatterns.mockResolvedValue(NO_DATA)
    render(<PatternsTab />)
    await waitFor(() => {
      expect(screen.getByText("Not enough played games with a known length yet.")).toBeInTheDocument()
    })
    expect(screen.getByText("Your library is still small.")).toBeInTheDocument()
    expect(screen.getByText(/Mark at least 5 games as Playing/)).toBeInTheDocument()
    expect(screen.getByText("Not enough ratings yet to see how you use the scale.")).toBeInTheDocument()
    expect(screen.getByText("Not enough rated games with playtime yet.")).toBeInTheDocument()
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument()
    expect(screen.queryByRole("img")).not.toBeInTheDocument()
    expect(screen.queryByText("You vs. critics")).not.toBeInTheDocument()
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
