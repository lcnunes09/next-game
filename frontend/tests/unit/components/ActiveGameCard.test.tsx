import { describe, it, expect, vi, afterEach } from "vitest"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { ActiveGameCard } from "@/components/ActiveGameCard"
import type { UserGame } from "@/types"

function makeUserGame(overrides: Partial<UserGame> = {}): UserGame {
  return {
    id: 1,
    playtime_minutes: 600,
    playtime_2weeks: 120,
    achievement_count: 20,
    achievement_unlocked: 10,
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
    active: true,
    auto_pause_skipped_no_date: false,
    game: {
      id: 1,
      steam_appid: 620,
      igdb_id: 72,
      name: "Portal 2",
      header_image: "https://example.com/header.jpg",
      capsule_image: null,
      igdb_cover_url: null,
      igdb_artwork_url: null,
      igdb_artwork_width: null,
      igdb_artwork_height: null,
      description: null,
      genres: ["Puzzle", "Platform"],
      themes: [],
      game_modes: [],
      player_perspectives: [],
      developer: null,
      publisher: null,
      release_year: null,
      igdb_rating: null,
      igdb_rating_count: null,
      igdb_aggregated_rating: null,
      hltb_main: 8.5,
      hltb_extra: null,
      hltb_completionist: null,
      igdb_enriched_at: null,
      hltb_enriched_at: null,
      steam_tags: null,
      igdb_platforms: ["PC", "PlayStation 3", "Xbox 360"],
    },
    ...overrides,
  }
}

describe("ActiveGameCard", () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  it("renders title with matching title attr, owned platform, stats, and achievement progress bar", () => {
    const ug = makeUserGame()
    render(<ActiveGameCard userGame={ug} priority />)

    const heading = screen.getByRole("heading", { name: "Portal 2" })
    expect(heading).toHaveAttribute("title", "Portal 2")
    expect(screen.getByTitle("In your Steam library")).toBeInTheDocument()
    expect(screen.getByText("10h")).toBeInTheDocument()
    expect(screen.getByText("HLTB 8.5h")).toBeInTheDocument()
    expect(screen.getByText("50%")).toBeInTheDocument()

    const bar = screen.getByRole("progressbar", { name: /achievement completion: 50%/i })
    expect(bar).toHaveAttribute("aria-valuenow", "50")
  })

  it("uses success color on the achievement bar when at 100%", () => {
    const ug = makeUserGame({ achievement_unlocked: 20, achievement_count: 20 })
    const { container } = render(<ActiveGameCard userGame={ug} />)

    expect(screen.getByRole("progressbar", { name: /achievement completion: 100%/i })).toBeInTheDocument()
    expect(container.querySelector(".bg-green-500")).toBeInTheDocument()
  })

  it("omits redundant Playing badge, genres, release platforms, and cover action buttons", () => {
    render(<ActiveGameCard userGame={makeUserGame()} />)

    expect(screen.queryByText("Playing")).not.toBeInTheDocument()
    expect(screen.queryByText("Puzzle")).not.toBeInTheDocument()
    expect(screen.queryByText("Platform")).not.toBeInTheDocument()
    expect(screen.queryByText("PlayStation 3")).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /favorite/i })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /wishlist/i })).not.toBeInTheDocument()
  })

  it("falls back to green HLTB story progress bar capped at 100% when there are no achievements", () => {
    const ug = makeUserGame({
      achievement_count: 0,
      achievement_unlocked: 0,
      playtime_minutes: 1200, // 20h vs 8.5h HLTB -> capped at 100%
    })
    const { container } = render(<ActiveGameCard userGame={ug} />)

    expect(screen.getByText("100% story")).toBeInTheDocument()
    expect(screen.getByRole("progressbar", { name: /story progress: 100% of hltb/i })).toBeInTheDocument()
    expect(container.querySelector(".bg-green-500")).toBeInTheDocument()
  })

  it("falls back to recency label with no progress bar when neither achievements nor HLTB exist", () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date("2026-12-29T12:00:00Z"))

    const ugToday = makeUserGame({
      achievement_count: 0,
      achievement_unlocked: 0,
      last_played: "2026-12-29T08:00:00Z",
      game: { ...makeUserGame().game, hltb_main: null },
    })
    const { rerender } = render(<ActiveGameCard userGame={ugToday} />)
    expect(screen.getByText("Played today")).toBeInTheDocument()
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument()

    const ugOlder = makeUserGame({
      achievement_count: 0,
      achievement_unlocked: 0,
      last_played: "2026-12-26T08:00:00Z",
      game: { ...makeUserGame().game, hltb_main: null },
    })
    rerender(<ActiveGameCard userGame={ugOlder} />)
    expect(screen.getByText("Played 3 days ago")).toBeInTheDocument()
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument()
  })

  it("calls onClick with the userGame when clicked", async () => {
    const user = userEvent.setup()
    const onClick = vi.fn()
    const ug = makeUserGame()
    render(<ActiveGameCard userGame={ug} onClick={onClick} />)

    await user.click(screen.getByRole("heading", { name: "Portal 2" }))
    expect(onClick).toHaveBeenCalledWith(ug)
  })
})
