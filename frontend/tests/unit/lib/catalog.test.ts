/**
 * Collapsing duplicate catalog rows.
 *
 * IGDB holds two entries for some games — Forza Horizon 5 appears under two
 * different IGDB ids — so the catalog can end up with two rows for one title.
 * Which one survives decides whether the "In library" marker shows.
 */
import { describe, it, expect } from "vitest"
import { dedupeCatalogGames } from "@/lib/catalog"
import type { UserGame } from "@/types"

function row(overrides: Partial<UserGame> & { name: string }): UserGame {
  const { name, ...rest } = overrides
  return {
    id: 0,
    playtime_minutes: 0,
    playtime_2weeks: 0,
    achievement_count: 0,
    achievement_unlocked: 0,
    achievement_score: 0,
    status: "catalog",
    status_locked: false,
    is_favorite: false,
    hidden: false,
    personal_rating: null,
    notes: null,
    last_played: null,
    ...rest,
    game: {
      id: Math.floor(Math.random() * 100000),
      steam_appid: null,
      igdb_id: null,
      name,
      description: null,
      header_image: null,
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
      igdb_enriched_at: null,
      hltb_main: null,
      hltb_extra: null,
      hltb_completionist: null,
      hltb_enriched_at: null,
      ...(overrides.game ?? {}),
    } as UserGame["game"],
  } as UserGame
}

describe("dedupeCatalogGames", () => {
  it("keeps the owned row when a duplicate is unowned", () => {
    const result = dedupeCatalogGames([
      row({ name: "Forza Horizon 5", in_library: false }),
      row({ name: "Forza Horizon 5", in_library: true }),
    ])

    expect(result).toHaveLength(1)
    expect(result[0].in_library).toBe(true)
  })

  it("keeps the owned row regardless of which came back first", () => {
    const result = dedupeCatalogGames([
      row({ name: "Forza Horizon 5", in_library: true }),
      row({ name: "Forza Horizon 5", in_library: false }),
    ])

    expect(result[0].in_library).toBe(true)
  })

  it("does not let a Steam appid outrank ownership", () => {
    // The old rule preferred any row with an appid, which would have dropped
    // the owned copy and hidden the marker.
    const result = dedupeCatalogGames([
      row({ name: "Forza Horizon 5", in_library: true }),
      row({
        name: "Forza Horizon 5",
        in_library: false,
        game: { steam_appid: 1551360 } as UserGame["game"],
      }),
    ])

    expect(result[0].in_library).toBe(true)
  })

  it("still prefers a Steam appid when neither row is owned", () => {
    const result = dedupeCatalogGames([
      row({ name: "Some Game" }),
      row({ name: "Some Game", game: { steam_appid: 42 } as UserGame["game"] }),
    ])

    expect(result[0].game.steam_appid).toBe(42)
  })

  it("matches names case- and whitespace-insensitively", () => {
    const result = dedupeCatalogGames([
      row({ name: "  forza horizon 5 " }),
      row({ name: "Forza Horizon 5" }),
    ])

    expect(result).toHaveLength(1)
  })

  it("leaves distinct games alone", () => {
    const result = dedupeCatalogGames([
      row({ name: "Forza Horizon 5" }),
      row({ name: "Forza Horizon 4" }),
      row({ name: "Clair Obscur: Expedition 33" }),
    ])

    expect(result).toHaveLength(3)
  })

  it("handles an empty list", () => {
    expect(dedupeCatalogGames([])).toEqual([])
  })
})
