import type { WrapUpCard, WrapUpGameRef, WrapUpRead } from "@/types"

export const game = (id: number, name: string, hours = 10): WrapUpGameRef => ({
  game_id: id,
  name,
  steam_appid: null,
  igdb_cover_url: null,
  platforms: ["steam"],
  lifetime_hours: hours,
})

/** Every card in a believable state, in the order the backend sends them. */
export function wrapUpFixture(overrides: Partial<WrapUpRead> = {}): WrapUpRead {
  const cards: WrapUpCard[] = [
    { id: "total_hours", status: "needs_data", note: "Needs weekly snapshots.", data: { hours: null, lifetime_hours: 120 } },
    {
      id: "games_played", status: "available", note: "Counts once.",
      data: { count: 5, by_platform: { steam: 4, nintendo: 2 }, multi_platform: 1, nintendo_games: 2, nintendo_games_with_hours: 1 },
    },
    {
      id: "top_game", status: "partial", note: "Lifetime hours.",
      data: { ...game(1, "Hades", 80), genres: ["Roguelike"], share_of_hours: 0.5, achievements: { unlocked: 20, total: 40 } },
    },
    { id: "top_ten", status: "partial", note: "Lifetime hours.", data: { entries: [game(1, "Hades", 80), game(2, "Celeste", 20)] } },
    {
      id: "comebacks", status: "partial", note: "From unlock dates.",
      data: { entries: [{ ...game(3, "Old Favourite"), first_year: 2020, last_year_before: 2022 }] },
    },
    { id: "taste", status: "partial", note: "Sized by hours.", data: { words: [{ word: "Roguelike", weight: 80 }, { word: "Platformer", weight: 20 }, { word: "Indie", weight: 10 }] } },
    {
      id: "completion", status: "partial", note: "Mythic not counted yet.",
      data: {
        platinum: [game(4, "Platinum Game")], steam_100: [game(5, "Steam Done")], xbox_100: [],
        mythic: { status: "not_counted", count: null }, total_games: 2, unlocked: 30, possible: 60,
      },
    },
    { id: "calendar", status: "partial", note: "Dated days only.", data: { days: { "2026-03-01": 2, "2026-03-02": 1 }, play_days: 2, longest_streak: 2, streak_end: "2026-03-02" } },
    { id: "rhythm", status: "partial", note: "Weekday only.", data: { weekday_days: [1, 0, 0, 0, 0, 1, 0], weekend_share: 0.5, best_weekday: 0 } },
    {
      id: "new_vs_classic", status: "available", note: "From the game database.",
      data: { buckets: [{ label: "Earlier", count: 1 }, { label: "2026", count: 2 }], new_count: 2, classic_count: 1, unknown_count: 0 },
    },
    { id: "ratings", status: "no_data", note: "No ratings on the games played this year.", data: {} as never },
    {
      id: "player_type", status: "partial", note: "Rule-based.",
      data: {
        type: { key: "deep_diver", name: "The Deep Diver", description: "You live in one game.", why: "your top game took 50% of hours" },
        also: [],
        needs_data: [{ key: "night_owl", name: "The Night Owl", rule: "40% of play after 10pm." }],
      },
    },
  ]
  return { year: 2026, platforms: ["playstation", "xbox", "steam", "nintendo"], has_activity: true, cards, ...overrides }
}
