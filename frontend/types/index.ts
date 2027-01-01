export interface Game {
  id: number
  steam_appid: number | null
  igdb_id: number | null
  name: string
  header_image: string | null
  capsule_image: string | null
  /** IGDB's portrait cover (~2:3) — the fallback for GameCard's portrait
   *  grid (Library/Catalog) when a game has no steam_appid to derive the
   *  Steam portrait cover URL from. Never a landscape shape — kept
   *  separate from header_image on purpose (see backend Game model). */
  igdb_cover_url: string | null
  /** IGDB's widescreen artwork (~16:9) — the universal wide image across
   *  Steam/Xbox/PlayStation once IGDB-matched; header_image is only a real
   *  banner for Steam, a tile/icon for Xbox/PlayStation. */
  igdb_artwork_url: string | null
  /** igdb_artwork_url's real pixel dimensions — lets a landscape hero slot
   *  detect a mismatched aspect ratio and fall back to the placeholder
   *  instead of force-cropping it. Null on rows ingested before these
   *  columns existed (not backfilled). */
  igdb_artwork_width: number | null
  igdb_artwork_height: number | null
  description: string | null
  genres: string[]
  themes: string[]
  game_modes: string[]
  player_perspectives: string[]
  developer: string | null
  publisher: string | null
  release_year: number | null
  /** Full precision behind release_year — populated only for games ingested via the new-releases lane; null on most of the existing catalog, which release_year already covers. */
  first_release_date?: string | null
  igdb_rating: number | null
  igdb_rating_count: number | null
  igdb_aggregated_rating: number | null
  hltb_main: number | null
  hltb_extra: number | null
  hltb_completionist: number | null
  /** A co-op/multiplayer game's HLTB time — separate from the single-player fields above, which an MMO or co-op-focused title may not have at all. */
  hltb_coop?: number | null
  /** True when HLTB has a confident title match but no completion times have been submitted yet — distinct from no match at all. */
  hltb_listed_no_data?: boolean | null
  igdb_enriched_at: string | null
  hltb_enriched_at: string | null
  /** Real player-voted community tags (Souls-like, Roguelike, Difficult, ...) — distinct from genres/themes above, which are IGDB's own categorization. */
  steam_tags: string[] | null
  /** IGDB's own "where can I get this" — catalog-wide platform availability, not this user's ownership (see UserGame.platforms for that). Null on rows never re-checked since this field existed. */
  igdb_platforms?: string[] | null
  /** `retrying` while a details lookup keeps failing, `gave_up` once the app stopped trying it; absent or `ok` otherwise. */
  enrichment_state?: "ok" | "retrying" | "gave_up"
}

/** One live IGDB search hit — not yet a catalog Game, just a pick candidate. */
export interface IgdbSearchResult {
  igdb_id: number
  name: string
  cover_image: string | null
  /** Null for an unreleased/unannounced title — IGDB carries those same as released games. */
  release_year: number | null
}

export type GameStatus = "backlog" | "playing" | "played" | "paused" | "abandoned" | "catalog"
export type TrophyHuntGoal = "base" | "full"
export type LibraryStatusFilter = GameStatus | "active" | ""
export type SortBy = "playtime" | "name" | "rating" | "last_played"

export interface UserGame {
  id: number
  playtime_minutes: number
  playtime_2weeks: number
  achievement_count: number
  achievement_unlocked: number
  achievement_score: number
  status: GameStatus
  status_locked: boolean
  is_favorite: boolean
  trophy_hunting?: boolean
  trophy_hunt_goal?: TrophyHuntGoal | null
  hidden: boolean
  personal_rating: number | null
  notes: string | null
  last_played: string | null
  /** Derived at read time from last_played + user_profile.active_window_days (see specs/active-status.md). */
  active?: boolean
  /** True when auto-pause skipped this unlocked playing row because last_played is null. */
  auto_pause_skipped_no_date?: boolean
  /** Catalog rows only: the game is already in this user's library. */
  in_library?: boolean
  /** Catalog rows only: on the wishlist — independent of in_library, since
   *  a game can be both owned and wishlisted at once. */
  is_wishlisted?: boolean
  /** Platforms this entry has evidence from. Absent on routes that omit it. */
  platforms?: string[]
  /** One row per platform this entry is owned on, each with its own digital/physical format — a game can be owned on the same platform both ways. Absent on routes that omit it. */
  sources?: UserGameSource[]
  /** Which subscription catalogs (Game Pass, PS Plus) this owned game also happens to be in right now — informational, ownership already stands on its own. Absent/null on routes that omit it. */
  subscription_sources?: string[] | null
  /** Catalog rows only: like/dislike given on this game — from anywhere
   *  (a delivered recommendation, Discover, or the catalog itself), it's
   *  the same taste signal. Absent/null on routes that omit it. */
  feedback_type?: "like" | "dislike" | null
  /** Library rows only: whether this game's details (genres, play-time estimate) are still loading. */
  details_state?: GameDetailsState
  game: Game
}

/** `pending` until both details lookups ran; then `ready`, or `unavailable` when neither found anything. */
export type GameDetailsState = "pending" | "ready" | "unavailable"

export interface UserGameSource {
  id: number
  platform: string
  /** "digital" | "physical" */
  format: string
  /** Per-source evidence — null/absent for a manually added copy that's never synced. */
  playtime_minutes?: number | null
  achievements_unlocked?: number | null
  achievements_total?: number | null
  last_played?: string | null
  /** A user-set override for "the one I'm playing" — takes priority over
   *  guessing it from last_played, which a manually added copy never has. */
  is_current?: boolean
}

export interface GamePlatformRef {
  id: number
  platform: string
  platform_game_id: string
}

export interface UnlinkPlatformRefResponse {
  removed_ref_id: number
  platform: string
  platform_game_id: string
  message: string
  remaining_refs: GamePlatformRef[]
}

export interface LibraryMergeResponse extends UserGame {
  merge_id: number
}

export interface MergeHistoryEntry {
  id: number
  winner_game_id: number
  loser_game_id: number
  winner_name: string
  loser_name: string
  merge_source: string
  created_at: string
  undone_at: string | null
  can_undo: boolean
}

export interface UndoMergeResponse {
  merge_id: number
  restored: UserGame
  winner: UserGame
  undone_at: string
}

export interface Recommendation {
  id: number
  game_id: number  // Foreign key to game
  steam_appid: number | null  // null for Xbox/PSN games, which have no Steam appid at all
  name: string | null
  header_image: string | null
  score: number
  als_score: number
  content_score: number
  learned_score: number | null
  using_learned_ranker: boolean | null
  diversity_badge: string | null
  diversity_score: number | null  // Semantic similarity score (0-1)
  strength_score?: number | null  // Uncalibrated recommendation strength (0-100)
  strength_factors?: Record<string, string> | null  // Human-readable factor breakdown
  explanation_text: string | null
  generated_at: string
  /** RecommendationDelivered.id for this row — report view/interaction tracking events against this. */
  delivered_id?: number | null
  /** Which of the user's linked platforms this game is owned on. */
  platforms?: string[]
  /** Which subscriptions ALSO grant access — informational, the game is already owned regardless. */
  subscription_sources?: string[] | null
  game: Game | null
}

export interface PlayedGameEntry {
  game_id: number
  name: string
  steam_appid: number | null  // null for Xbox/PSN games, which have no Steam appid at all
  playtime_minutes: number
  header_image: string | null
  igdb_cover_url: string | null
}

export interface LibraryStats {
  // Library
  total_games: number
  total_playtime_hours: number
  avg_playtime_hours: number
  library_since_year: number | null
  recently_active_count: number
  active_count?: number
  active_window_days?: number

  // Status breakdown
  played_count: number
  playing_count: number
  backlog_count: number
  paused_count: number
  abandoned_count: number

  // Achievements
  total_achievements_unlocked: number
  total_achievements_possible: number
  perfect_games: number
  perfect_games_achievement_count: number
  games_with_achievements: number
  games_no_achievement_system: number
  avg_achievement_completion: number
  avg_rarity_score: number

  // Playtime lists
  top_played: PlayedGameEntry[]
  top_played_this_year: PlayedGameEntry[]

  top_genres: Array<{ genre: string; count: number }>
}

/** From the most recent RankerEvalRun. status="no_data" (every numeric field null) when no retrain has run yet. */
export interface RankerQualityStats {
  status: "evaluated" | "no_data"
  last_evaluated_at: string | null
  ndcg_at_10: number | null
  mrr: number | null
  baseline_ndcg_at_10: number | null
  previous_ndcg_at_10: number | null
  n_test: number | null
  note: string
}

/** Weak-comparison rate over the current persisted library batch — see backend hybrid.classify_comparison_strength. */
export interface ComparisonQualityStats {
  status: "evaluated" | "no_data"
  batch_generated_at: string | null
  total: number
  strong: number
  weak: number
  ungrounded: number
  weak_rate: number | null
  note: string
}

/** Mean explanation_grounding_score across the current batch's already-generated explanations. */
export interface ExplanationQualityStats {
  status: "evaluated" | "no_data"
  scored: number
  mean_grounding_score: number | null
  note: string
}

/** The app's own recommendation health (see specs/enhanced-recommendations.md Phase 4). */
export interface RecommendationQualityStats {
  ranker: RankerQualityStats
  comparisons: ComparisonQualityStats
  explanations: ExplanationQualityStats
}

/** Aggregated stats from the user's explicit like/dislike feedback history — genres, developers, game length. Only ONE of several real signals the recommender uses; see TasteProfileRead for the rest. */
export interface FeedbackStats {
  liked_genres: Array<{ genre: string; count: number }>
  disliked_genres: Array<{ genre: string; count: number }>
  liked_themes: Array<{ theme: string; count: number }>
  disliked_themes: Array<{ theme: string; count: number }>
  liked_developers: Array<{ developer: string; count: number }>
  disliked_developers: Array<{ developer: string; count: number }>
  total_likes: number
  total_dislikes: number
}

/** One genre/theme, ranked by its weight in the playtime/rating/status-derived taste profile (the weight itself never reaches the client, only the resulting order), with the real played games that earned it that rank. */
export interface TasteProfileGenreExamples {
  name: string
  example_games: string[]
}

/** The real taste signal the ranker scores against — deliberately NOT the same computation as Stats' Top Genres (an unweighted library-wide incidence count). */
export interface TasteProfilePlayHistory {
  top_genres: TasteProfileGenreExamples[]
  top_themes: TasteProfileGenreExamples[]
  games_considered: number
  note: string
}

/** Personal ratings and written reviews — the user's own assessment of games they've played, independent of a like/dislike verdict on a recommendation. Backs Feedback History's "Ratings & Reviews" section. */
export interface RatingsSummary {
  rated_count: number
  avg_rating: number | null
  reviews_written: number
  would_recommend_count: number
  would_not_recommend_count: number
  note: string
}

/** One game the user has personally rated and/or reviewed — either field may be null on its own, but never both. */
export interface RatedReviewedGameEntry {
  game_id: number
  steam_appid: number | null
  name: string
  header_image: string | null
  igdb_cover_url: string | null
  igdb_artwork_url: string | null
  igdb_artwork_width: number | null
  igdb_artwork_height: number | null
  personal_rating: number | null
  review_text: string | null
  would_recommend: boolean | null
}

/** One answered questionnaire question. used_in_matching is false only for q1_gameplay_preference/q7_graphics_importance — the backend's matching function never reads either. */
export interface TasteProfileQuestionnaireAnswer {
  question_id: string
  question_text: string
  answer_display: string
  used_in_matching: boolean
}

export interface TasteProfileQuestionnaire {
  completed: boolean
  completed_at: string | null
  answers: TasteProfileQuestionnaireAnswer[]
  note: string
}

/** The system's inferred understanding of this user's taste, built from aggregate play history and the questionnaire — not explicit feedback, which lives on Feedback History's Likes & Dislikes / Ratings & Reviews sections instead. */
export interface TasteProfileRead {
  play_history: TasteProfilePlayHistory
  questionnaire: TasteProfileQuestionnaire
  taste_description: string | null
}

/** Discover recommendation (games not in library). steam_appid may be null for catalog-only games. */
export interface DiscoverItem {
  game_id: number
  steam_appid: number | null
  name: string | null
  header_image: string | null
  score: number
  als_score: number
  content_score: number
  learned_score: number | null
  using_learned_ranker: boolean | null
  diversity_badge: string | null
  diversity_score: number | null  // Semantic similarity score (0-1)
  strength_score?: number | null  // Uncalibrated recommendation strength (0-100)
  strength_factors?: Record<string, string> | null  // Human-readable factor breakdown
  /** Which subscriptions grant access (e.g. ["gamepass_console"]) — null/absent for the general catalog pool. */
  subscription_sources?: string[] | null
  /** Wishlist rows only: which platform the user intends to play this on once they get it. Always null on a plain discover row. */
  intended_platform?: string | null
  /** RecommendationDelivered.id for this row — report view/interaction tracking events against this. Null for wishlist rows. */
  delivered_id?: number | null
  game?: Game | null
}

/** Pinned discover game (persisted in wishlist). Same shape as discover rows, including scores and nested `game`. */
export type WishlistItem = DiscoverItem

/** One Mood Search result — a real, retrieved game the model picked from a
 *  bounded candidate list, never a name it invented. */
/** A library game a chat answer names, for the card under the answer. */
export interface ChatGameRef {
  game_id: number
  name: string
  status: string
  hours: number
  steam_appid: number | null
  header_image: string | null
  igdb_cover_url: string | null
}

export interface MoodMatch {
  game_id: number
  name: string
  steam_appid: number | null
  header_image: string | null
  igdb_cover_url: string | null
  in_backlog: boolean
  similarity: number
  reason: string
  game?: Game | null
}

export interface MoodSearchResult {
  query: string
  matches: MoodMatch[]
  /** An honest static message when there's nothing to show — never a fabricated result. */
  note?: string | null
}

/** A "playing" game that's gone stale a while and still matches the player's taste (live, not persisted). */
export interface ContinuePlayingItem {
  game_id: number
  steam_appid: number | null
  name: string | null
  header_image: string | null
  score: number
  taste_fit_score: number
  staleness_score: number
  /** How much is already invested (completion tier + favorite + own rating) — the term that leads the lane's ranking. */
  investment_score?: number
  /** The game's own quality prior (rating/sentiment), length axis neutral. */
  quality_score?: number | null
  /** Under an hour in with no real progress — shown in a reserved minority of slots as "give it a real try". */
  barely_started?: boolean
  /** RecommendationDelivered.id for this row — report view/interaction tracking events against this. */
  delivered_id?: number | null
  /** The same computed reasons the AI nudge is built from, as short labels ("Like Hades II: Fantasy + Platform", "88/100", "10 left to 100%"). */
  reason_chips?: string[]
  playtime_minutes: number
  last_played: string | null
  days_since_played: number
  platforms?: string[]
  subscription_sources?: string[] | null
  /** "playing" | "paused" — a paused game was deliberately set aside, not silently neglected. */
  status?: "playing" | "paused" | null
  /** Real per-game completion signal (see backend/services/completion.py) — the same number the AI nudge is grounded in. */
  achievement_unlocked?: number | null
  achievement_count?: number | null
  completion_percent?: number | null
  completion_kind?: "achievements" | "hltb" | "unknown" | null
  completion_tier?: string | null
  hltb_progress_ratio?: number | null
  /** Whether IGDB lists any DLC/expansion for this game — never a claim about why anything is locked. */
  has_dlc?: boolean
  game?: Game | null
}

export interface RecommendationFeedback {
  id: number
  user_id: number
  game_id: number
  recommendation_id: number | null
  feedback_type: "like" | "dislike" | "dismiss"
  model_version: string | null
  rank_position: number | null
  created_at: string
  removed_at: string | null
  game?: Game
}

// ── Patterns (Insights → Patterns tab) ─────────────────────────────
// Data-analyst findings computed per user from the whole library. Every
// finding carries the same three-way status; headlines are generated
// server-side from the user's own numbers so the frontend never invents a
// claim. See backend services/patterns.py.

/** "found": a real pattern, stated in `headline`. "no_pattern": enough data, no signal — `headline` says so. "no_data": below the minimum sample — `note` says what's needed. */
export type PatternStatus = "found" | "no_pattern" | "no_data"

/** One bar of a bucketed comparison (a length band, a recency band). */
export interface PatternBucket {
  label: string
  games: number
  hours: number
  finished: number
  finished_pct: number | null
  avg_rating: number | null
}

/** A named example — the thing that makes a finding recognizable. */
export interface PatternGameRef {
  game_id: number
  name: string
  hours: number
  personal_rating: number | null
}

export interface LengthVsFinishing {
  status: PatternStatus
  headline: string
  note: string
  buckets: PatternBucket[]
}

export interface ShelvedPlaying {
  status: PatternStatus
  headline: string
  note: string
  total_playing: number
  buckets: PatternBucket[]
  top_shelved: PatternGameRef[]
}

export interface GenreUntouched {
  genre: string
  owned: number
  untouched: number
  untouched_pct: number
}

export interface NeverPlayed {
  status: PatternStatus
  headline: string
  note: string
  owned: number
  untouched: number
  untouched_pct: number | null
  by_genre: GenreUntouched[]
}

export interface RatingHistogramBar {
  score: number
  count: number
}

/** A game where your score and IGDB's differ by a wide margin, either way. */
export interface CriticDisagreement {
  game_id: number
  name: string
  personal_rating: number
  igdb_rating: number
  /** personal_rating*10 - igdb_rating; positive = you liked it more */
  delta: number
}

export interface VsCritics {
  status: PatternStatus
  headline: string
  note: string
  pairs: number
  correlation: number | null
  disagreements: CriticDisagreement[]
}

export interface RatingScale {
  status: PatternStatus
  headline: string
  note: string
  rated: number
  modal_score: number | null
  modal_share_pct: number | null
  median: number | null
  histogram: RatingHistogramBar[]
  vs_critics: VsCritics
}

export interface HoursVsLoveGroup {
  key: "loved_and_played" | "quick_loves" | "long_hours_cooler" | string
  label: string
  count: number
  examples: PatternGameRef[]
}

export interface HoursVsLove {
  status: PatternStatus
  headline: string
  note: string
  rated_played: number
  correlation: number | null
  median_rating: number | null
  median_hours: number | null
  groups: HoursVsLoveGroup[]
  /** Built to be replayed — listed, not counted in long_hours_cooler. */
  run_based: PatternGameRef[]
}

export type RealityVerdict = "matches" | "differs" | "not_judged"

/** One questionnaire answer held up against the library. */
export interface RealityCheckRow {
  question_id: string
  label: string
  stated: string
  observed: string
  verdict: RealityVerdict
  examples: PatternGameRef[]
}

/** Games played past their completionist time, split by what the extra time was for. */
export interface ReplayBreakdown {
  eligible: number
  over_length: number
  completed_100: number
  still_working: number
  finished_short: number
  run_based_excluded: string[]
}

export interface RealityCheck {
  status: PatternStatus
  headline: string
  note: string
  rows: RealityCheckRow[]
  replay: ReplayBreakdown | null
}

export interface DeveloperLoyalty {
  developer: string
  games: number
  hours: number
  finished: number
  avg_rating: number | null
  examples: string[]
}

export interface EraBucket {
  label: string
  games: number
  hours: number
  hours_pct: number
}

export interface LoyaltyAndEra {
  status: PatternStatus
  headline: string
  note: string
  total_hours: number
  developers: DeveloperLoyalty[]
  eras: EraBucket[]
}

export interface PatternsRead {
  length_vs_finishing: LengthVsFinishing
  shelved_playing: ShelvedPlaying
  never_played: NeverPlayed
  rating_scale: RatingScale
  hours_vs_love: HoursVsLove
  reality_check: RealityCheck
  loyalty_and_era: LoyaltyAndEra
}

// ── Year wrap-up (specs/year-wrap-up.md) ──────────────────────────────────────

export type WrapUpStatus = "available" | "partial" | "no_data" | "needs_data"
export type WrapUpPlatform = "playstation" | "xbox" | "steam" | "nintendo"

export interface WrapUpGameRef {
  game_id: number
  name: string
  steam_appid: number | null
  igdb_cover_url: string | null
  platforms: WrapUpPlatform[]
  lifetime_hours: number
  /** The figure a ranking card sorts by; falls back to `lifetime_hours` when absent. */
  hours?: number
  /** `all_time` until weekly checks cover the whole year, then `year`. */
  hours_basis?: "all_time" | "year"
}

export interface WrapUpPlayerType {
  key: string
  name: string
  description: string
  why: string
}

/**
 * One card. `data` holds the shape for its `id` only when the status is not
 * `no_data`: a card with nothing to show sends an empty object, so renderers
 * check the status before reading `data`.
 */
interface WrapUpCardOf<I extends string, D> {
  id: I
  status: WrapUpStatus
  note: string
  data: D
  /** How much of what the card covers has the data it needs; absent when a card measures nothing. */
  coverage?: WrapUpCoverage
  /** What the numbers stand on; the backend always sends it (specs/year-wrap-up-truthful-data.md). */
  basis?: WrapUpBasis
  /** The sample floor of a card that has one: items needed and items there now. */
  floor?: { need: number; have: number } | null
  /** One plain line saying how the card is counted; also drawn on exported images. */
  how_counted?: string
}

/** measured: read from stored values or weekly checks; dated_evidence: inferred from dates; lifetime: all-time only; none: nothing to stand on. */
export type WrapUpBasis = "measured" | "dated_evidence" | "lifetime" | "none"

/** Games a card covers ("12 of 14 games rated") or, for day-count cards, the days with a sign of play. */
export type WrapUpCoverage =
  | { unit: "games"; covered: number; total: number; text: string }
  | { unit: "days"; count: number; text: string }

export type WrapUpCard =
  | WrapUpCardOf<"total_hours", {
      hours: number | null
      lifetime_hours: number
      /** Hours per month; null for a month with no pair of snapshots (unknown, not zero). */
      by_month?: (number | null)[]
      /** First snapshot week, ISO date; only when snapshots exist. */
      tracked_since?: string | null
      /** True when the figure is a floor: play before tracking is not known. */
      at_least?: boolean
      /** First day the play log saw a change this year (ISO date); only with by_month. */
      log_since?: string | null
      /** Hours whose window spans two months, so they sit in no month. */
      unplaced_hours?: number
    }>
  | WrapUpCardOf<"games_played", {
      count: number
      by_platform: Partial<Record<WrapUpPlatform, number>>
      multi_platform: number
      nintendo_games: number
      nintendo_games_with_hours: number
    }>
  | WrapUpCardOf<"top_game", WrapUpGameRef & {
      genres: string[]
      share_of_hours: number
      achievements: { unlocked: number; total: number } | null
    }>
  | WrapUpCardOf<"top_ten", { entries: WrapUpGameRef[] }>
  | WrapUpCardOf<"comebacks", {
      entries: (WrapUpGameRef & { first_year: number; last_year_before: number })[]
    }>
  | WrapUpCardOf<"taste", { words: { word: string; weight: number }[] }>
  | WrapUpCardOf<"completion", {
      platinum: WrapUpGameRef[]
      steam_100: WrapUpGameRef[]
      xbox_100: WrapUpGameRef[]
      total_games: number
      /** All-time counts on the games played this year, not unlocks dated in the year. */
      lifetime_unlocked: number
      lifetime_possible: number
    }>
  | WrapUpCardOf<"calendar", {
      days: Record<string, number>
      play_days: number
      longest_streak: number
      streak_end: string | null
    }>
  | WrapUpCardOf<"rhythm", { weekday_days: number[]; weekend_share: number; best_weekday: number | null }>
  | WrapUpCardOf<"new_vs_classic", {
      buckets: { label: string; count: number }[]
      new_count: number
      classic_count: number
      unknown_count: number
    }>
  | WrapUpCardOf<"ratings", {
      rated_count: number
      average: number
      histogram: number[]
      top: (WrapUpGameRef & { rating: number })[]
    }>
  | WrapUpCardOf<"player_type", {
      type: WrapUpPlayerType
      also: WrapUpPlayerType[]
    }>

export interface WrapUpRead {
  year: number
  platforms: WrapUpPlatform[]
  has_activity: boolean
  cards: WrapUpCard[]
}

// ── Trophies & Achievements Hub (specs/achievements-hub.md Phase 2) ──────────

export type HubPlatform = "playstation" | "xbox" | "steam"

export interface PlayStationAchievementSummary {
  trophy_level: number | null
  platinum: number
  gold: number
  silver: number
  bronze: number
  total_trophies: number
  dlc_sets_done: number
  game_count: number
}

export interface XboxAchievementSummary {
  total_gamerscore: number
  milestone_target: number
  total_achievements: number
  mythic_count: number
  game_count: number
}

export interface SteamAchievementSummary {
  base_100_count: number
  dlc_sets_done: number
  sets_total: number
  rare_count: number
  total_achievements: number
  game_count: number
}

export interface AchievementSummaries {
  playstation: PlayStationAchievementSummary
  xbox: XboxAchievementSummary
  steam: SteamAchievementSummary
}

export interface AchievementHighlight {
  achievement_id: number
  game_id: number
  game_name: string
  platform: HubPlatform
  name: string
  description: string | null
  rarity_pct: number | null
  points: number | null
  trophy_type: string | null
  unlocked_at: string | null
  icon_url: string | null
  header_image: string | null
  igdb_cover_url: string | null
}

export interface AchievementHighlights {
  latest: AchievementHighlight | null
  rarest: AchievementHighlight | null
}

export interface AchievementGameCardData {
  game_id: number
  user_game_id: number
  name: string
  steam_appid: number | null
  header_image: string | null
  igdb_cover_url: string | null
  igdb_artwork_url: string | null
  igdb_artwork_width: number | null
  igdb_artwork_height: number | null
  platform: HubPlatform
  console_platform: string | null
  achievements_unlocked: number
  achievements_total: number
  completion_pct: number
  base_unlocked: number
  base_total: number
  dlc_unlocked: number
  dlc_total: number
  dlc_sets_count: number
  points_earned: number | null
  points_total: number | null
  mythic_unlocked: boolean
  platinum: number
  gold: number
  silver: number
  bronze: number
  rare_count: number
  base_100: boolean
  dlc_sets_done: number
  latest_unlocked_at: string | null
}

export interface ActiveTrophyHunt {
  game_id: number
  user_game_id: number
  name: string
  steam_appid: number | null
  header_image: string | null
  igdb_cover_url: string | null
  platform: HubPlatform
  console_platform: string | null
  trophy_hunt_goal: TrophyHuntGoal
  achievements_unlocked: number
  achievements_total: number
  remaining_count: number
  completion_pct: number
  base_unlocked: number
  base_total: number
  dlc_unlocked: number
  dlc_total: number
}

export interface AchievementsHubResponse {
  active_platform: HubPlatform | null
  summaries: AchievementSummaries
  highlights: AchievementHighlights
  active_hunts: ActiveTrophyHunt[]
  games: AchievementGameCardData[]
  total_games: number
  page: number
  page_size: number
}

export interface AchievementRowDetail {
  id: number
  external_key: string
  name: string
  description: string | null
  unlocked: boolean
  unlocked_at: string | null
  trophy_type: string | null
  trophy_group_id: string | null
  rarity_pct: number | null
  points: number | null
  is_rare: boolean | null
  is_base_game: boolean | null
  set_id: string | null
  set_name: string | null
  icon_url: string | null
}

export interface AchievementSetGroup {
  set_id: string
  set_name: string
  is_base_game: boolean
  unlocked: number
  total: number
  completion_pct: number
  achievements: AchievementRowDetail[]
}

export interface GameAchievementPlatformDetail {
  source_id: number
  platform: HubPlatform
  console_platform: string | null
  achievements_unlocked: number
  achievements_total: number
  completion_pct: number
  points_earned: number | null
  points_total: number | null
  mythic_unlocked: boolean
  mythic_manual?: boolean | null
  mythic_unlocked_at: string | null
  platinum: number
  gold: number
  silver: number
  bronze: number
  rare_count: number
  base_unlocked: number
  base_total: number
  dlc_unlocked: number
  dlc_total: number
  dlc_sets_count: number
  dlc_sets_done: number
  base_100: boolean
  latest_achievement: AchievementRowDetail | null
  rarest_achievement: AchievementRowDetail | null
  has_set_grouping: boolean
  sets: AchievementSetGroup[]
  achievements: AchievementRowDetail[]
}

export interface GameAchievementsDetailResponse {
  game_id: number
  has_achievement_system: boolean
  is_switch_only: boolean
  platforms: GameAchievementPlatformDetail[]
}

export interface XboxMythicResponse {
  game_id: number
  mythic_unlocked: boolean
  mythic_manual: boolean | null
  mythic_unlocked_at: string | null
}
