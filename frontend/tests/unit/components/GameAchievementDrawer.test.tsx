import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, fireEvent, waitFor } from "@testing-library/react"
import { toast } from "sonner"
import { GameAchievementDrawer } from "@/components/achievements/GameAchievementDrawer"
import * as api from "@/lib/api"
import type { GameAchievementsDetailResponse } from "@/types"

vi.mock("sonner", () => ({
  toast: {
    error: vi.fn(),
    success: vi.fn(),
  },
}))

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api")
  return {
    ...actual,
    setXboxMythicStatus: vi.fn(),
  }
})

const xboxMythicUnlocked: GameAchievementsDetailResponse = {
  game_id: 10,
  has_achievement_system: true,
  is_switch_only: false,
  platforms: [
    {
      source_id: 101,
      platform: "xbox",
      console_platform: null,
      achievements_unlocked: 12,
      achievements_total: 15,
      completion_pct: 80.0,
      points_earned: 1000,
      points_total: 1250,
      mythic_unlocked: true,
      mythic_unlocked_at: "2026-01-20T18:30:00Z",
      platinum: 0,
      gold: 0,
      silver: 0,
      bronze: 0,
      rare_count: 2,
      base_unlocked: 10,
      base_total: 10,
      dlc_unlocked: 2,
      dlc_total: 5,
      dlc_sets_count: 1,
      dlc_sets_done: 0,
      base_100: true,
      latest_achievement: null,
      rarest_achievement: null,
      has_set_grouping: true,
      sets: [
        {
          set_id: "base",
          set_name: "Base Game",
          is_base_game: true,
          unlocked: 10,
          total: 10,
          completion_pct: 100,
          achievements: [
            {
              id: 1,
              external_key: "xb_1",
              name: "Legend",
              description: "Finish campaign",
              unlocked: true,
              unlocked_at: "2026-01-20T18:30:00Z",
              trophy_type: null,
              trophy_group_id: null,
              rarity_pct: 5.2,
              points: 100,
              is_rare: true,
              is_base_game: true,
              set_id: "base",
              set_name: "Base Game",
              icon_url: null,
            },
          ],
        },
        {
          set_id: "dlc1",
          set_name: "Expansion Pack",
          is_base_game: false,
          unlocked: 2,
          total: 5,
          completion_pct: 40,
          achievements: [
            {
              id: 2,
              external_key: "xb_2",
              name: "Extra Boss",
              description: "Defeat DLC boss",
              unlocked: false,
              unlocked_at: null,
              trophy_type: null,
              trophy_group_id: null,
              rarity_pct: 3.8,
              points: 50,
              is_rare: true,
              is_base_game: false,
              set_id: "dlc1",
              set_name: "Expansion Pack",
              icon_url: null,
            },
          ],
        },
      ],
      achievements: [
        {
          id: 1,
          external_key: "xb_1",
          name: "Legend",
          description: "Finish campaign",
          unlocked: true,
          unlocked_at: "2026-01-20T18:30:00Z",
          trophy_type: null,
          trophy_group_id: null,
          rarity_pct: 5.2,
          points: 100,
          is_rare: true,
          is_base_game: true,
          set_id: "base",
          set_name: "Base Game",
          icon_url: null,
        },
        {
          id: 2,
          external_key: "xb_2",
          name: "Extra Boss",
          description: "Defeat DLC boss",
          unlocked: false,
          unlocked_at: null,
          trophy_type: null,
          trophy_group_id: null,
          rarity_pct: 3.8,
          points: 50,
          is_rare: true,
          is_base_game: false,
          set_id: "dlc1",
          set_name: "Expansion Pack",
          icon_url: null,
        },
      ],
    },
  ],
}

const xboxMythicLocked: GameAchievementsDetailResponse = {
  ...xboxMythicUnlocked,
  platforms: [
    {
      ...xboxMythicUnlocked.platforms[0],
      mythic_unlocked: false,
      mythic_unlocked_at: null,
      base_unlocked: 7,
      base_total: 10,
      base_100: false,
    },
  ],
}

const psnDetail: GameAchievementsDetailResponse = {
  game_id: 20,
  has_achievement_system: true,
  is_switch_only: false,
  platforms: [
    {
      source_id: 201,
      platform: "playstation",
      console_platform: "ps5",
      achievements_unlocked: 24,
      achievements_total: 30,
      completion_pct: 80.0,
      points_earned: null,
      points_total: null,
      mythic_unlocked: false,
      mythic_unlocked_at: null,
      platinum: 1,
      gold: 3,
      silver: 7,
      bronze: 13,
      rare_count: 4,
      base_unlocked: 24,
      base_total: 30,
      dlc_unlocked: 0,
      dlc_total: 0,
      dlc_sets_count: 0,
      dlc_sets_done: 0,
      base_100: false,
      latest_achievement: null,
      rarest_achievement: null,
      has_set_grouping: false,
      sets: [],
      achievements: [],
    },
  ],
}

const steamDetail: GameAchievementsDetailResponse = {
  game_id: 30,
  has_achievement_system: true,
  is_switch_only: false,
  platforms: [
    {
      source_id: 301,
      platform: "steam",
      console_platform: null,
      achievements_unlocked: 1,
      achievements_total: 2,
      completion_pct: 50.0,
      points_earned: null,
      points_total: null,
      mythic_unlocked: false,
      mythic_unlocked_at: null,
      platinum: 0,
      gold: 0,
      silver: 0,
      bronze: 0,
      rare_count: 1,
      base_unlocked: 0,
      base_total: 0,
      dlc_unlocked: 0,
      dlc_total: 0,
      dlc_sets_count: 0,
      dlc_sets_done: 0,
      base_100: false,
      latest_achievement: {
        id: 11,
        external_key: "st_1",
        name: "Escaped Tartarus",
        description: null,
        unlocked: true,
        unlocked_at: "2026-03-01T10:00:00Z",
        trophy_type: null,
        trophy_group_id: null,
        rarity_pct: 4.5,
        points: null,
        is_rare: true,
        is_base_game: null,
        set_id: null,
        set_name: null,
        icon_url: null,
      },
      rarest_achievement: {
        id: 11,
        external_key: "st_1",
        name: "Escaped Tartarus",
        description: null,
        unlocked: true,
        unlocked_at: "2026-03-01T10:00:00Z",
        trophy_type: null,
        trophy_group_id: null,
        rarity_pct: 4.5,
        points: null,
        is_rare: true,
        is_base_game: null,
        set_id: null,
        set_name: null,
        icon_url: null,
      },
      has_set_grouping: false,
      sets: [],
      achievements: [
        {
          id: 11,
          external_key: "st_1",
          name: "Escaped Tartarus",
          description: null,
          unlocked: true,
          unlocked_at: "2026-03-01T10:00:00Z",
          trophy_type: null,
          trophy_group_id: null,
          rarity_pct: 4.5,
          points: null,
          is_rare: true,
          is_base_game: null,
          set_id: null,
          set_name: null,
          icon_url: null,
        },
        {
          id: 12,
          external_key: "st_2",
          name: "Skelly Prize",
          description: null,
          unlocked: false,
          unlocked_at: null,
          trophy_type: null,
          trophy_group_id: null,
          rarity_pct: 1.2,
          points: null,
          is_rare: true,
          is_base_game: null,
          set_id: null,
          set_name: null,
          icon_url: null,
        },
      ],
    },
  ],
}

const switchOnlyDetail: GameAchievementsDetailResponse = {
  game_id: 40,
  has_achievement_system: false,
  is_switch_only: true,
  platforms: [],
}

describe("GameAchievementDrawer", () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it("renders Xbox 3-card strip with Mythic unlocked state and expands grouped sets drawer", () => {
    render(<GameAchievementDrawer detail={xboxMythicUnlocked} />)

    expect(screen.getByText("Mythic Achievement")).toBeInTheDocument()
    expect(screen.getByText("Unlocked")).toBeInTheDocument()
    expect(screen.getByText("12 / 15")).toBeInTheDocument()
    expect(screen.getByText("80%")).toBeInTheDocument()
    expect(screen.getByText("1,000 G")).toBeInTheDocument()
    expect(screen.getByText("/ 1,250")).toBeInTheDocument()

    // Toggle Base-vs-DLC drawer
    const drawerToggle = screen.getByRole("button", { name: /achievements & sets/i })
    expect(drawerToggle).toHaveAttribute("aria-expanded", "false")
    fireEvent.click(drawerToggle)
    expect(drawerToggle).toHaveAttribute("aria-expanded", "true")

    expect(screen.getByText("Base Game")).toBeInTheDocument()
    expect(screen.getByText("Expansion Pack")).toBeInTheDocument()

    // Expand Base Game set to inspect row details
    const baseToggle = screen.getByRole("button", { name: /base game/i })
    fireEvent.click(baseToggle)
    expect(screen.getByText("Legend")).toBeInTheDocument()
    expect(screen.getByText("100 G")).toBeInTheDocument()
    expect(screen.getByText("5.2%")).toBeInTheDocument()
  })

  it("renders remaining base prompt when Xbox Mythic is locked", () => {
    render(<GameAchievementDrawer detail={xboxMythicLocked} />)

    expect(screen.getByText("Mythic Achievement")).toBeInTheDocument()
    expect(screen.getByText(/3 base remaining/i)).toBeInTheDocument()
  })

  it("renders PlayStation Platinum status, tier counts, and completion", () => {
    render(<GameAchievementDrawer detail={psnDetail} />)

    expect(screen.getByText("Platinum Status")).toBeInTheDocument()
    expect(screen.getByText("Earned")).toBeInTheDocument()
    expect(screen.getByText("Trophy Tiers")).toBeInTheDocument()
    expect(screen.getByText("24 / 30")).toBeInTheDocument()
    expect(screen.getByText("80%")).toBeInTheDocument()
    expect(screen.getByText("3")).toBeInTheDocument()
    expect(screen.getByText("7")).toBeInTheDocument()
    expect(screen.getByText("13")).toBeInTheDocument()
  })

  it("renders Steam 3-card strip and flat filterable list fallback", () => {
    render(<GameAchievementDrawer detail={steamDetail} />)

    expect(screen.getByText("Sets / Completion")).toBeInTheDocument()
    expect(screen.getByText("Escaped Tartarus")).toBeInTheDocument()
    expect(screen.getByText("4.5%")).toBeInTheDocument()

    fireEvent.click(screen.getByRole("button", { name: /achievements list/i }))
    expect(screen.getByText("Skelly Prize")).toBeInTheDocument()

    fireEvent.click(screen.getByRole("button", { name: /^unlocked$/i }))
    expect(screen.queryByText("Skelly Prize")).not.toBeInTheDocument()
    expect(screen.getAllByText("Escaped Tartarus").length).toBeGreaterThanOrEqual(2)

    fireEvent.click(screen.getByRole("button", { name: /^locked$/i }))
    expect(screen.getByText("Skelly Prize")).toBeInTheDocument()
  })

  it("renders clean Switch omission badge without any fake 0% bar", () => {
    render(<GameAchievementDrawer detail={switchOnlyDetail} />)

    expect(screen.getByText("No achievement system")).toBeInTheDocument()
    expect(screen.queryByText("0%")).not.toBeInTheDocument()
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument()
  })

  it("toggles Xbox Mythic off via setXboxMythicStatus and notifies callbacks", async () => {
    const mockSet = vi.mocked(api.setXboxMythicStatus)
    mockSet.mockResolvedValueOnce({
      game_id: 10,
      mythic_unlocked: false,
      mythic_manual: false,
      mythic_unlocked_at: "2026-01-20T18:30:00Z",
    })
    const onMythicChange = vi.fn()
    const onLibraryChanged = vi.fn()

    render(
      <GameAchievementDrawer
        detail={xboxMythicUnlocked}
        onMythicChange={onMythicChange}
        onLibraryChanged={onLibraryChanged}
      />,
    )

    fireEvent.click(screen.getByRole("button", { name: /remove mythic/i }))

    await waitFor(() => {
      expect(mockSet).toHaveBeenCalledWith(10, false)
    })
    expect(onMythicChange).toHaveBeenCalledWith({
      game_id: 10,
      mythic_unlocked: false,
      mythic_manual: false,
      mythic_unlocked_at: "2026-01-20T18:30:00Z",
    })
    expect(onLibraryChanged).toHaveBeenCalledTimes(1)
  })

  it("toggles Xbox Mythic on via setXboxMythicStatus and notifies callbacks", async () => {
    const mockSet = vi.mocked(api.setXboxMythicStatus)
    mockSet.mockResolvedValueOnce({
      game_id: 10,
      mythic_unlocked: true,
      mythic_manual: true,
      mythic_unlocked_at: null,
    })
    const onMythicChange = vi.fn()
    const onLibraryChanged = vi.fn()

    render(
      <GameAchievementDrawer
        detail={xboxMythicLocked}
        onMythicChange={onMythicChange}
        onLibraryChanged={onLibraryChanged}
      />,
    )

    fireEvent.click(screen.getByRole("button", { name: /mark mythic/i }))

    await waitFor(() => {
      expect(mockSet).toHaveBeenCalledWith(10, true)
    })
    expect(onMythicChange).toHaveBeenCalledWith({
      game_id: 10,
      mythic_unlocked: true,
      mythic_manual: true,
      mythic_unlocked_at: null,
    })
    expect(onLibraryChanged).toHaveBeenCalledTimes(1)
  })

  it("shows an error toast when toggling Xbox Mythic fails", async () => {
    const mockSet = vi.mocked(api.setXboxMythicStatus)
    mockSet.mockRejectedValueOnce(new api.ApiError(500, "Server error"))
    const onLibraryChanged = vi.fn()

    render(
      <GameAchievementDrawer
        detail={xboxMythicLocked}
        onLibraryChanged={onLibraryChanged}
      />,
    )

    fireEvent.click(screen.getByRole("button", { name: /mark mythic/i }))

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalled()
    })
    expect(onLibraryChanged).not.toHaveBeenCalled()
  })
})
