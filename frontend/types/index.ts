export interface Game {
  id: number
  steam_appid: number
  igdb_id: number | null
  name: string
  header_image: string | null
  capsule_image: string | null
  description: string | null
  genres: string[]
  themes: string[]
  game_modes: string[]
  player_perspectives: string[]
  developer: string | null
  publisher: string | null
  release_year: number | null
  igdb_rating: number | null
  igdb_rating_count: number | null
  igdb_aggregated_rating: number | null
  hltb_main: number | null
  hltb_extra: number | null
  hltb_completionist: number | null
}

export interface UserGame {
  id: number
  playtime_minutes: number
  playtime_2weeks: number
  achievement_count: number
  achievement_unlocked: number
  achievement_score: number
  status: "backlog" | "playing" | "played"
  personal_rating: number | null
  notes: string | null
  last_played: string | null
  game: Game
}

export interface Recommendation {
  id: number
  steam_appid: number
  name: string | null
  header_image: string | null
  score: number
  als_score: number
  content_score: number
  explanation_text: string | null
  generated_at: string
  game: Game | null
}

export interface LibraryStats {
  total_games: number
  total_playtime_hours: number
  played_count: number
  backlog_count: number
  playing_count: number
  top_genres: Array<{ genre: string; count: number }>
  avg_achievement_completion: number
}

export type GameStatus = "backlog" | "playing" | "played"
export type SortBy = "playtime" | "name" | "rating" | "last_played"
