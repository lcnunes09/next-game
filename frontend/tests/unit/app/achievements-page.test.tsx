import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import AchievementsPage from "@/app/(app)/achievements/page"
import type { AchievementsHubResponse, UserGame } from "@/types"

const mockGetAchievementsHub = vi.fn()
const mockGetUserGame = vi.fn()
const mockToastError = vi.fn()

vi.mock("sonner", () => ({
  toast: {
    error: (...args: unknown[]) => mockToastError(...args),
  },
}))

vi.mock("@/lib/api", () => ({
  getAchievementsHub: (...args: unknown[]) => mockGetAchievementsHub(...args),
  getUserGame: (...args: unknown[]) => mockGetUserGame(...args),
  ApiError: class ApiError extends Error {
    constructor(public status: number, message: string) {
      super(message)
    }
  },
}))

vi.mock("@/components/GameDetailModal", () => ({
  GameDetailModal: ({
    open,
    userGame,
  }: {
    open: boolean
    userGame?: UserGame | null
  }) =>
    open && userGame ? (
      <div data-testid="game-detail-modal">{userGame.game.name}</div>
    ) : null,
}))

function makeHubFixture(
  overrides: Partial<AchievementsHubResponse> = {},
): AchievementsHubResponse {
  return {
    active_platform: null,
    summaries: {
      playstation: {
        trophy_level: 312,
        platinum: 14,
        gold: 48,
        silver: 120,
        bronze: 410,
        total_trophies: 592,
        dlc_sets_done: 3,
        game_count: 18,
      },
      xbox: {
        total_gamerscore: 18450,
        milestone_target: 20000,
        total_achievements: 620,
        mythic_count: 4,
        game_count: 15,
      },
      steam: {
        base_100_count: 9,
        dlc_sets_done: 2,
        sets_total: 24,
        rare_count: 37,
        total_achievements: 480,
        game_count: 22,
      },
    },
    highlights: {
      latest: {
        achievement_id: 1,
        game_id: 101,
        game_name: "Hades",
        platform: "steam",
        name: "Skelly's Prize",
        description: "Reveal all of Skelly's statues",
        rarity_pct: 8.4,
        points: null,
        trophy_type: null,
        unlocked_at: "2026-12-28T22:00:00Z",
        icon_url: null,
        header_image: "https://example.com/hades.jpg",
        igdb_cover_url: null,
      },
      rarest: {
        achievement_id: 2,
        game_id: 102,
        game_name: "Halo Infinite",
        platform: "xbox",
        name: "LASO Master",
        description: "Complete campaign on LASO",
        rarity_pct: 1.2,
        points: 100,
        trophy_type: null,
        unlocked_at: "2026-12-25T09:00:00Z",
        icon_url: null,
        header_image: "https://example.com/halo.jpg",
        igdb_cover_url: null,
      },
    },
    active_hunts: [],
    games: [
      {
        game_id: 101,
        user_game_id: 1,
        name: "Hades",
        steam_appid: 1145360,
        header_image: "https://example.com/hades.jpg",
        igdb_cover_url: null,
        igdb_artwork_url: null,
        igdb_artwork_width: null,
        igdb_artwork_height: null,
        platform: "steam",
        console_platform: null,
        achievements_unlocked: 49,
        achievements_total: 49,
        completion_pct: 100,
        base_unlocked: 49,
        base_total: 49,
        dlc_unlocked: 0,
        dlc_total: 0,
        dlc_sets_count: 0,
        points_earned: null,
        points_total: null,
        mythic_unlocked: false,
        platinum: 0,
        gold: 0,
        silver: 0,
        bronze: 0,
        rare_count: 4,
        base_100: true,
        dlc_sets_done: 0,
        latest_unlocked_at: "2026-12-28T22:00:00Z",
      },
      {
        game_id: 102,
        user_game_id: 2,
        name: "Halo Infinite",
        steam_appid: null,
        header_image: "https://example.com/halo.jpg",
        igdb_cover_url: null,
        igdb_artwork_url: null,
        igdb_artwork_width: null,
        igdb_artwork_height: null,
        platform: "xbox",
        console_platform: null,
        achievements_unlocked: 100,
        achievements_total: 120,
        completion_pct: 83.3,
        base_unlocked: 100,
        base_total: 100,
        dlc_unlocked: 0,
        dlc_total: 20,
        dlc_sets_count: 1,
        points_earned: 1500,
        points_total: 2000,
        mythic_unlocked: true,
        platinum: 0,
        gold: 0,
        silver: 0,
        bronze: 0,
        rare_count: 3,
        base_100: true,
        dlc_sets_done: 0,
        latest_unlocked_at: "2026-12-25T09:00:00Z",
      },
      {
        game_id: 103,
        user_game_id: 3,
        name: "Astro Bot",
        steam_appid: null,
        header_image: "https://example.com/astro.jpg",
        igdb_cover_url: null,
        igdb_artwork_url: null,
        igdb_artwork_width: null,
        igdb_artwork_height: null,
        platform: "playstation",
        console_platform: "ps5",
        achievements_unlocked: 42,
        achievements_total: 45,
        completion_pct: 93.3,
        base_unlocked: 40,
        base_total: 40,
        dlc_unlocked: 2,
        dlc_total: 5,
        dlc_sets_count: 1,
        points_earned: 1200,
        points_total: 1350,
        mythic_unlocked: false,
        platinum: 1,
        gold: 3,
        silver: 8,
        bronze: 30,
        rare_count: 2,
        base_100: true,
        dlc_sets_done: 0,
        latest_unlocked_at: "2026-12-20T10:00:00Z",
      },
    ],
    total_games: 3,
    page: 1,
    page_size: 60,
    ...overrides,
  }
}

describe("AchievementsPage", () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  it("renders 3 clickable summary cards all active by default", async () => {
    mockGetAchievementsHub.mockResolvedValueOnce(makeHubFixture())

    render(<AchievementsPage />)

    const summaries = await screen.findByRole("region", {
      name: /Platform achievement summaries/i,
    })
    const psCard = within(summaries).getByRole("button", { name: /PlayStation/i })
    const xbCard = within(summaries).getByRole("button", { name: /Xbox/i })
    const stCard = within(summaries).getByRole("button", { name: /Steam/i })

    expect(psCard).toHaveAttribute("aria-pressed", "true")
    expect(xbCard).toHaveAttribute("aria-pressed", "true")
    expect(stCard).toHaveAttribute("aria-pressed", "true")

    expect(within(xbCard).getByText("Total Gamerscore")).toBeInTheDocument()
    expect(within(xbCard).getByText("Total Achievements")).toBeInTheDocument()
    expect(within(xbCard).getByText("Mythic Achievements")).toBeInTheDocument()
    expect(within(psCard).getByText("312")).toBeInTheDocument()
    expect(within(stCard).getAllByText(/Base 100%/i).length).toBeGreaterThanOrEqual(1)
  })

  it("focuses Xbox on click, updates highlights, and resets to All on second click", async () => {
    const user = userEvent.setup()
    const allData = makeHubFixture()
    const xboxOnly = makeHubFixture({
      active_platform: "xbox",
      highlights: {
        latest: {
          achievement_id: 2,
          game_id: 102,
          game_name: "Halo Infinite",
          platform: "xbox",
          name: "LASO Master",
          description: "Complete campaign on LASO",
          rarity_pct: 1.2,
          points: 100,
          trophy_type: null,
          unlocked_at: "2026-12-25T09:00:00Z",
          icon_url: null,
          header_image: "https://example.com/halo.jpg",
          igdb_cover_url: null,
        },
        rarest: {
          achievement_id: 2,
          game_id: 102,
          game_name: "Halo Infinite",
          platform: "xbox",
          name: "LASO Master",
          description: "Complete campaign on LASO",
          rarity_pct: 1.2,
          points: 100,
          trophy_type: null,
          unlocked_at: "2026-12-25T09:00:00Z",
          icon_url: null,
          header_image: "https://example.com/halo.jpg",
          igdb_cover_url: null,
        },
      },
      games: allData.games.filter((g) => g.platform === "xbox"),
      total_games: 1,
    })

    mockGetAchievementsHub
      .mockResolvedValueOnce(allData)
      .mockResolvedValueOnce(xboxOnly)
      .mockResolvedValueOnce(allData)

    render(<AchievementsPage />)

    const summaries = await screen.findByRole("region", {
      name: /Platform achievement summaries/i,
    })
    const xbCard = within(summaries).getByRole("button", { name: /Xbox/i })
    expect(screen.getByText("Skelly's Prize")).toBeInTheDocument()

    await user.click(xbCard)

    await waitFor(() => {
      expect(mockGetAchievementsHub).toHaveBeenLastCalledWith({ platform: "xbox" })
    })
    expect(xbCard).toHaveAttribute("aria-pressed", "true")
    expect(within(summaries).getByRole("button", { name: /PlayStation/i })).toHaveAttribute("aria-pressed", "false")
    expect(within(summaries).getByRole("button", { name: /Steam/i })).toHaveAttribute("aria-pressed", "false")
    expect(screen.queryByText("Skelly's Prize")).not.toBeInTheDocument()
    expect(screen.getAllByText("LASO Master").length).toBeGreaterThanOrEqual(1)

    await user.click(xbCard)

    await waitFor(() => {
      expect(mockGetAchievementsHub).toHaveBeenLastCalledWith({ platform: null })
    })
    expect(within(summaries).getByRole("button", { name: /PlayStation/i })).toHaveAttribute("aria-pressed", "true")
    expect(within(summaries).getByRole("button", { name: /Steam/i })).toHaveAttribute("aria-pressed", "true")
  })

  it("renders Xbox Mythic badge outside overflow-hidden cover even when completion < 100%", async () => {
    mockGetAchievementsHub.mockResolvedValueOnce(makeHubFixture())

    render(<AchievementsPage />)

    const mythicBadge = await screen.findByTestId("mythic-badge-102")
    expect(mythicBadge).toBeInTheDocument()
    // Ensure the badge is not inside an overflow-hidden ancestor cover wrapper.
    expect(mythicBadge.closest(".overflow-hidden")).toBeNull()
    const haloCard = screen.getByTestId("achievement-game-card-102")
    expect(within(haloCard).getByText("83.3%")).toBeInTheDocument()
  })

  it("shows empty state when no achievements are synced", async () => {
    mockGetAchievementsHub.mockResolvedValueOnce(
      makeHubFixture({
        active_hunts: [],
        games: [],
        total_games: 0,
        highlights: { latest: null, rarest: null },
      }),
    )

    render(<AchievementsPage />)

    expect(
      await screen.findByText(/No trophies or achievements synced yet/i),
    ).toBeInTheDocument()
  })

  it("shows error state and retries on click", async () => {
    const user = userEvent.setup()
    mockGetAchievementsHub
      .mockRejectedValueOnce(new Error("boom"))
      .mockResolvedValueOnce(makeHubFixture())

    render(<AchievementsPage />)

    const retryBtn = await screen.findByRole("button", { name: /Retry/i })
    await user.click(retryBtn)

    expect(await screen.findByTestId("achievement-game-card-101")).toBeInTheDocument()
    expect(mockGetAchievementsHub).toHaveBeenCalledTimes(2)
  })

  it("opens GameDetailModal when a game card is clicked", async () => {
    const user = userEvent.setup()
    mockGetAchievementsHub.mockResolvedValueOnce(makeHubFixture())
    mockGetUserGame.mockResolvedValueOnce({
      id: 1,
      game: { id: 101, name: "Hades" },
    } as unknown as UserGame)

    render(<AchievementsPage />)

    const hadesCard = await screen.findByTestId("achievement-game-card-101")
    await user.click(within(hadesCard).getByRole("button"))

    await waitFor(() => {
      expect(mockGetUserGame).toHaveBeenCalledWith(101)
    })
    expect(await screen.findByTestId("game-detail-modal")).toHaveTextContent("Hades")
  })

  it("shows an error toast when loading game details fails", async () => {
    const user = userEvent.setup()
    mockGetAchievementsHub.mockResolvedValueOnce(makeHubFixture())
    mockGetUserGame.mockRejectedValueOnce(new Error("boom"))

    render(<AchievementsPage />)

    const hadesCard = await screen.findByTestId("achievement-game-card-101")
    await user.click(within(hadesCard).getByRole("button"))

    await waitFor(() => {
      expect(mockToastError).toHaveBeenCalledWith("Couldn't load game details")
    })
    expect(screen.queryByTestId("game-detail-modal")).not.toBeInTheDocument()
  })

  it("appends the next page when Load more is clicked", async () => {
    const user = userEvent.setup()
    const base = makeHubFixture()
    const page1 = makeHubFixture({
      games: base.games.slice(0, 2),
      total_games: 3,
      page: 1,
      page_size: 2,
    })
    const page2 = makeHubFixture({
      games: base.games.slice(2, 3),
      total_games: 3,
      page: 2,
      page_size: 2,
    })

    mockGetAchievementsHub
      .mockResolvedValueOnce(page1)
      .mockResolvedValueOnce(page2)

    render(<AchievementsPage />)

    expect(await screen.findByText("Showing 2 of 3")).toBeInTheDocument()
    const loadMoreBtn = screen.getByRole("button", { name: /Load more/i })
    await user.click(loadMoreBtn)

    await waitFor(() => {
      expect(mockGetAchievementsHub).toHaveBeenLastCalledWith({ platform: null, page: 2 })
    })
    expect(await screen.findByTestId("achievement-game-card-103")).toBeInTheDocument()
    expect(screen.getByTestId("achievement-game-card-101")).toBeInTheDocument()
    expect(screen.getByTestId("achievement-game-card-102")).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /Load more/i })).not.toBeInTheDocument()
  })

  it("shows platform-specific empty state when filtering to a platform with no games", async () => {
    const user = userEvent.setup()
    const allData = makeHubFixture()
    const emptyPs = makeHubFixture({
      active_platform: "playstation",
      active_hunts: [],
      games: [],
      total_games: 0,
      highlights: { latest: null, rarest: null },
    })

    mockGetAchievementsHub
      .mockResolvedValueOnce(allData)
      .mockResolvedValueOnce(emptyPs)

    render(<AchievementsPage />)

    const summaries = await screen.findByRole("region", {
      name: /Platform achievement summaries/i,
    })
    await user.click(within(summaries).getByRole("button", { name: /PlayStation/i }))

    expect(await screen.findByText("No games found for PlayStation")).toBeInTheDocument()
    expect(screen.queryByText(/No trophies or achievements synced yet/i)).not.toBeInTheDocument()
  })

  it("ignores stale responses when platform filters change rapidly", async () => {
    const user = userEvent.setup()
    const allData = makeHubFixture()

    let resolvePs!: (value: AchievementsHubResponse) => void
    const slowPsPromise = new Promise<AchievementsHubResponse>((resolve) => {
      resolvePs = resolve
    })

    const steamOnly = makeHubFixture({
      active_platform: "steam",
      games: allData.games.filter((g) => g.platform === "steam"),
      total_games: 1,
    })
    const psOnly = makeHubFixture({
      active_platform: "playstation",
      games: allData.games.filter((g) => g.platform === "playstation"),
      total_games: 1,
    })

    mockGetAchievementsHub
      .mockResolvedValueOnce(allData)
      .mockReturnValueOnce(slowPsPromise)
      .mockResolvedValueOnce(steamOnly)

    render(<AchievementsPage />)

    const summaries = await screen.findByRole("region", {
      name: /Platform achievement summaries/i,
    })

    await user.click(within(summaries).getByRole("button", { name: /PlayStation/i }))
    await user.click(within(summaries).getByRole("button", { name: /Steam/i }))

    await waitFor(() => {
      expect(mockGetAchievementsHub).toHaveBeenLastCalledWith({ platform: "steam" })
    })
    expect(await screen.findByTestId("achievement-game-card-101")).toBeInTheDocument()
    expect(screen.queryByTestId("achievement-game-card-103")).not.toBeInTheDocument()

    // Resolve the slower earlier PlayStation request — it must NOT overwrite Steam.
    resolvePs(psOnly)
    await waitFor(() => {
      expect(screen.getByTestId("achievement-game-card-101")).toBeInTheDocument()
      expect(screen.queryByTestId("achievement-game-card-103")).not.toBeInTheDocument()
    })
  })

  it("hides the Active Trophy Hunts shelf when active_hunts is empty", async () => {
    mockGetAchievementsHub.mockResolvedValueOnce(makeHubFixture({ active_hunts: [] }))

    render(<AchievementsPage />)

    await screen.findByTestId("achievement-game-card-101")
    expect(screen.queryByRole("region", { name: /Active Trophy Hunts/i })).not.toBeInTheDocument()
  })

  it("renders Active Trophy Hunts shelf above the game grid sorted in API order and opens GameDetailModal on click", async () => {
    const user = userEvent.setup()
    mockGetAchievementsHub.mockResolvedValueOnce(
      makeHubFixture({
        active_hunts: [
          {
            game_id: 103,
            user_game_id: 3,
            name: "Astro Bot",
            steam_appid: null,
            header_image: "https://example.com/astro.jpg",
            igdb_cover_url: null,
            platform: "playstation",
            console_platform: "ps5",
            trophy_hunt_goal: "full",
            achievements_unlocked: 42,
            achievements_total: 45,
            remaining_count: 3,
            completion_pct: 93.3,
            base_unlocked: 40,
            base_total: 40,
            dlc_unlocked: 2,
            dlc_total: 5,
          },
          {
            game_id: 102,
            user_game_id: 2,
            name: "Halo Infinite",
            steam_appid: null,
            header_image: "https://example.com/halo.jpg",
            igdb_cover_url: null,
            platform: "xbox",
            console_platform: null,
            trophy_hunt_goal: "base",
            achievements_unlocked: 80,
            achievements_total: 120,
            remaining_count: 20,
            completion_pct: 80.0,
            base_unlocked: 80,
            base_total: 100,
            dlc_unlocked: 0,
            dlc_total: 20,
          },
        ],
      }),
    )
    mockGetUserGame.mockResolvedValueOnce({
      id: 3,
      game: { id: 103, name: "Astro Bot" },
    } as unknown as UserGame)

    render(<AchievementsPage />)

    const shelf = await screen.findByRole("region", { name: /Active Trophy Hunts/i })
    const grid = screen.getByRole("region", { name: /Games with trophies and achievements/i })
    expect(shelf.compareDocumentPosition(grid) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()

    const buttons = within(shelf).getAllByRole("button")
    expect(buttons).toHaveLength(2)
    expect(buttons[0]).toHaveTextContent("Astro Bot")
    expect(buttons[0]).toHaveTextContent("Full 100%")
    expect(buttons[0]).toHaveTextContent("3 left")
    expect(buttons[0]).toHaveTextContent("93.3%")
    expect(buttons[1]).toHaveTextContent("Halo Infinite")
    expect(buttons[1]).toHaveTextContent("Base Game")
    expect(buttons[1]).toHaveTextContent("20 left")
    expect(buttons[1]).toHaveTextContent("80.0%")

    await user.click(buttons[0])
    await waitFor(() => {
      expect(mockGetUserGame).toHaveBeenCalledWith(103)
    })
    expect(await screen.findByTestId("game-detail-modal")).toHaveTextContent("Astro Bot")
  })
})
