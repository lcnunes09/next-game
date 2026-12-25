import type { WrapUpCard, WrapUpGameRef, WrapUpRead } from "@/types"

export const game = (id: number, name: string, hours = 10): WrapUpGameRef => ({
  game_id: id,
  name,
  steam_appid: null,
  igdb_cover_url: null,
  platforms: ["steam"],
  lifetime_hours: hours,
})

/** 22 days with a sign of play: March 1 and 2, then every second day from March 4 (six weeks in all). */
const CALENDAR_DAYS: Record<string, number> = Object.fromEntries([
  ["2026-03-01", 2],
  ["2026-03-02", 1],
  ...Array.from({ length: 20 }, (_, i): [string, number] => [
    new Date(Date.UTC(2026, 2, 4 + 2 * i)).toISOString().slice(0, 10),
    1,
  ]),
])

/** Every card in a believable state, in the order the backend sends them. */
export function wrapUpFixture(overrides: Partial<WrapUpRead> = {}): WrapUpRead {
  const cards: WrapUpCard[] = [
    { id: "total_hours", status: "needs_data", note: "Needs weekly snapshots.", data: { hours: null, lifetime_hours: 120 } },
    {
      id: "games_played", status: "partial", note: "Counts once.",
      data: { count: 5, by_platform: { steam: 4, nintendo: 2 }, multi_platform: 1, nintendo_games: 2, nintendo_games_with_hours: 1 },
    },
    {
      id: "top_game", status: "partial", note: "All-time hours.",
      data: { ...game(1, "Hades", 80), genres: ["Roguelike"], share_of_hours: 0.5, achievements: { unlocked: 20, total: 40 } },
    },
    { id: "top_ten", status: "partial", note: "All-time hours.", data: { entries: [game(1, "Hades", 80), game(2, "Celeste", 20)] } },
    {
      id: "comebacks", status: "partial", note: "From unlock dates.",
      data: { entries: [{ ...game(3, "Old Favourite"), first_year: 2020, last_year_before: 2022 }] },
    },
    {
      id: "taste", status: "partial", note: "Genres and Steam tags, sized by how many games you played carry them.",
      data: { words: [{ word: "Roguelike", weight: 5 }, { word: "Platformer", weight: 3 }, { word: "Indie", weight: 2 }] },
      coverage: { unit: "games", covered: 8, total: 10, text: "8 of 10 games have genres or tags" },
    },
    {
      id: "completion", status: "partial", note: "Dated by the last unlock.",
      data: {
        platinum: [game(4, "Platinum Game")], steam_100: [game(5, "Steam Done")], xbox_100: [],
        total_games: 2, lifetime_unlocked: 30, lifetime_possible: 60,
      },
    },
    {
      id: "calendar", status: "partial", note: "Days with a dated unlock or last-played date.",
      data: { days: CALENDAR_DAYS, play_days: 22, longest_streak: 2, streak_end: "2026-03-02" },
      coverage: { unit: "days", count: 22, text: "22 days with a sign of play" },
    },
    {
      id: "rhythm", status: "partial", note: "Weekday only.",
      data: { weekday_days: [8, 4, 4, 4, 4, 4, 6], weekend_share: 0.31, best_weekday: 0 },
      coverage: { unit: "days", count: 34, text: "34 days with a sign of play" },
    },
    {
      id: "new_vs_classic", status: "available", note: "From the game database.",
      data: { buckets: [{ label: "Earlier", count: 1 }, { label: "2026", count: 2 }], new_count: 2, classic_count: 1, unknown_count: 0 },
      coverage: { unit: "games", covered: 5, total: 5, text: "5 of 5 games have a release year" },
    },
    { id: "ratings", status: "no_data", note: "No ratings on the games played this year.", data: {} as never },
    {
      id: "player_type", status: "partial", note: "Rule-based.",
      data: {
        type: { key: "deep_diver", name: "The Deep Diver", description: "You live in one game.", why: "your top game took 50% of hours" },
        also: [],
      },
    },
  ]
  const counted = cards.map((card) => ({ ...card, how_counted: `How ${card.id} is counted.` }) as WrapUpCard)
  return { year: 2026, platforms: ["playstation", "xbox", "steam", "nintendo"], has_activity: true, cards: counted, ...overrides }
}
