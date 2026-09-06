/**
 * Shared test data factories for frontend tests.
 * Reduces duplication across component and integration tests.
 */
import type { Game, UserGame, Recommendation, LibraryStats, DiscoverItem, RecommendationFeedback, ContinuePlayingItem } from "@/types"

export function makeGame(overrides: Partial<Game> = {}): Game {
  return {
    id: 1,
    steam_appid: 570,
    igdb_id: 1234,
    name: "Dota 2",
    header_image: "https://cdn.akamai.steamstatic.com/steam/apps/570/header.jpg",
    capsule_image: "https://cdn.akamai.steamstatic.com/steam/apps/570/capsule_231x87.jpg",
    igdb_cover_url: null,
    igdb_artwork_url: null,
    igdb_artwork_width: null,
    igdb_artwork_height: null,
    description: "A multiplayer online battle arena game",
    genres: ["MOBA", "Strategy"],
    themes: ["Fantasy"],
    game_modes: ["Multiplayer"],
    player_perspectives: ["Bird view"],
    developer: "Valve",
    publisher: "Valve",
    release_year: 2013,
    igdb_rating: 85.5,
    igdb_rating_count: 1200,
    igdb_aggregated_rating: 88.0,
    hltb_main: 120,
    hltb_extra: 200,
    hltb_completionist: 500,
    igdb_enriched_at: "2024-01-01T00:00:00Z",
    hltb_enriched_at: "2024-01-01T00:00:00Z",
    steam_tags: null,
    ...overrides,
  }
}

export function makeUserGame(overrides: Partial<UserGame> = {}): UserGame {
  return {
    id: 1,
    playtime_minutes: 120,
    playtime_2weeks: 60,
    achievement_count: 10,
    achievement_unlocked: 5,
    achievement_score: 50.0,
    status: "backlog",
    status_locked: false,
    is_favorite: false,
    hidden: false,
    personal_rating: null,
    notes: null,
    last_played: null,
    game: makeGame(),
    ...overrides,
  }
}

export function makeRecommendation(overrides: Partial<Recommendation> = {}): Recommendation {
  return {
    id: 1,
    game_id: 1,
    steam_appid: 570,
    name: "Dota 2",
    header_image: "https://cdn.akamai.steamstatic.com/steam/apps/570/header.jpg",
    score: 0.85,
    als_score: 0.0,
    content_score: 0.85,
    learned_score: null,
    using_learned_ranker: false,
    diversity_badge: null,
    diversity_score: null,
    strength_score: null,
    strength_factors: null,
    explanation_text: "You might enjoy this game based on your preferences.",
    generated_at: "2024-01-01T00:00:00Z",
    game: makeGame(),
    ...overrides,
  }
}

export function makeDiscoverItem(overrides: Partial<DiscoverItem> = {}): DiscoverItem {
  return {
    game_id: 1,
    steam_appid: 570,
    name: "Dota 2",
    header_image: "https://cdn.akamai.steamstatic.com/steam/apps/570/header.jpg",
    score: 0.85,
    als_score: 0.0,
    content_score: 0.85,
    learned_score: null,
    using_learned_ranker: false,
    diversity_badge: null,
    diversity_score: null,
    strength_score: null,
    strength_factors: null,
    game: makeGame(),
    ...overrides,
  }
}

export function makeContinuePlayingItem(overrides: Partial<ContinuePlayingItem> = {}): ContinuePlayingItem {
  return {
    game_id: 1,
    steam_appid: 570,
    name: "Dota 2",
    header_image: "https://cdn.akamai.steamstatic.com/steam/apps/570/header.jpg",
    score: 0.75,
    taste_fit_score: 0.7,
    staleness_score: 1.0,
    investment_score: 0.7,
    quality_score: 0.8,
    barely_started: false,
    delivered_id: null,
    reason_chips: [],
    playtime_minutes: 300,
    last_played: "2026-05-01T00:00:00Z",
    days_since_played: 60,
    status: "playing",
    achievement_unlocked: null,
    achievement_count: null,
    completion_percent: null,
    completion_kind: "unknown",
    completion_tier: null,
    hltb_progress_ratio: null,
    has_dlc: false,
    game: makeGame(),
    ...overrides,
  }
}

export function makeLibraryStats(overrides: Partial<LibraryStats> = {}): LibraryStats {
  return {
    total_games: 100,
    total_playtime_hours: 1000,
    avg_playtime_hours: 10,
    library_since_year: 2015,
    recently_active_count: 5,
    played_count: 30,
    playing_count: 5,
    backlog_count: 60,
    paused_count: 3,
    abandoned_count: 2,
    total_achievements_unlocked: 500,
    total_achievements_possible: 1000,
    perfect_games: 5,
    perfect_games_achievement_count: 100,
    games_with_achievements: 80,
    games_no_achievement_system: 20,
    avg_achievement_completion: 50.0,
    avg_rarity_score: 25.5,
    top_played: [
      {
        game_id: 1,
        name: "Dota 2",
        steam_appid: 570,
        playtime_minutes: 12000,
        header_image: "https://cdn.akamai.steamstatic.com/steam/apps/570/header.jpg",
        igdb_cover_url: null,
      },
    ],
    top_played_this_year: [],
    top_genres: [
      { genre: "Action", count: 40 },
      { genre: "RPG", count: 30 },
    ],
    ...overrides,
  }
}

export function makeFeedback(overrides: Partial<RecommendationFeedback> = {}): RecommendationFeedback {
  return {
    id: 1,
    user_id: 1,
    game_id: 1,
    recommendation_id: 1,
    feedback_type: "like",
    model_version: "v1",
    rank_position: 1,
    created_at: "2024-01-01T00:00:00Z",
    removed_at: null,
    game: makeGame(),
    ...overrides,
  }
}

export const TEST_STEAM_ID = "76561198000000001"

export const mockSession = {
  steamId: TEST_STEAM_ID,
  name: "TestPlayer",
  avatar: "https://steamcdn.com/avatar.jpg",
}
