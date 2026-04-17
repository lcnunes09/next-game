import type { UserGame, Recommendation, LibraryStats, DiscoverItem, RecommendationFeedback } from "@/types"

const PROXY_BASE = "/api/proxy"

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message)
    this.name = "ApiError"
  }
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const strippedPath = path.startsWith("/api/") ? path.slice(5) : path.replace(/^\//, "")
  const res = await fetch(`${PROXY_BASE}/${strippedPath}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    cache: "no-store",
  })

  if (!res.ok) {
    const text = await res.text().catch(() => res.statusText)
    throw new ApiError(res.status, `API error ${res.status}: ${text}`)
  }

  if (res.status === 204) return undefined as T
  
  const text = await res.text()
  if (!text || text.trim() === "") {
    console.error(`[apiFetch] Empty response from ${path}`)
    return undefined as T
  }
  
  try {
    return JSON.parse(text) as T
  } catch {
    console.error(`[apiFetch] JSON parse error for ${path}:`, text.substring(0, 200))
    throw new Error(`Failed to parse JSON response from ${path}`)
  }
}

// ── Library ───────────────────────────────────────────────────────────────────

export function getLibrary(steamId: string, opts: { includeHidden?: boolean; limit?: number } = {}): Promise<UserGame[]> {
  const params = new URLSearchParams()
  if (opts.includeHidden) params.set("include_hidden", "true")
  if (opts.limit) params.set("limit", String(opts.limit))
  const qs = params.toString()
  return apiFetch<UserGame[]>(`/api/library/${steamId}${qs ? `?${qs}` : ""}`)
}

export function getHiddenGames(steamId: string): Promise<UserGame[]> {
  return apiFetch<UserGame[]>(`/api/library/${steamId}/hidden`)
}

export function getUserGame(steamId: string, appId: number): Promise<UserGame> {
  return apiFetch<UserGame>(`/api/library/${steamId}/game/${appId}`)
}

export function updateUserGame(
  steamId: string,
  appId: number,
  data: { status?: string; personal_rating?: number; notes?: string; hidden?: boolean; is_favorite?: boolean }
): Promise<UserGame> {
  return apiFetch<UserGame>(`/api/library/${steamId}/game/${appId}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  })
}

export function triggerSync(
  steamId: string,
  opts?: { force?: boolean }
): Promise<{ status: string }> {
  const q = opts?.force ? "?force=true" : ""
  return apiFetch<{ status: string }>(`/api/library/${steamId}/sync${q}`, { method: "POST" })
}

export interface SyncStatus {
  status: "not_started" | "syncing" | "complete" | "recently_synced" | "error"
  /** Present during re-sync while previous sync time is still known */
  last_sync_at?: string
  game_count?: number
  /** Set when the last background Steam sync failed (see GET sync-status) */
  error?: string
}

export function getSyncStatus(steamId: string): Promise<SyncStatus> {
  return apiFetch<SyncStatus>(`/api/library/${steamId}/sync-status`)
}

export function recalculateStatuses(steamId: string): Promise<{ updated: number; total: number }> {
  return apiFetch<{ updated: number; total: number }>(
    `/api/library/${steamId}/recalculate-statuses`,
    { method: "POST" }
  )
}

// ── Stats ─────────────────────────────────────────────────────────────────────

export function getStats(steamId: string): Promise<LibraryStats> {
  return apiFetch<LibraryStats>(`/api/stats/${steamId}`)
}

// ── Users ─────────────────────────────────────────────────────────────────────

export function deleteAccount(steamId: string): Promise<void> {
  return apiFetch<void>(`/api/users/${steamId}`, { method: "DELETE" })
}

// ── Recommendations ───────────────────────────────────────────────────────────

export function getRecommendations(steamId: string, limit = 20): Promise<Recommendation[]> {
  return apiFetch<Recommendation[]>(`/api/recommendations/${steamId}?limit=${limit}`)
}

// ── Discover (recommendations outside library) ─────────────────────────────────

export function getDiscoverRecommendations(steamId: string, limit = 20): Promise<DiscoverItem[]> {
  return apiFetch<DiscoverItem[]>(`/api/recommendations/${steamId}/discover?limit=${limit}`)
}

export function refreshDiscover(steamId: string): Promise<{ status: string; message: string }> {
  return apiFetch<{ status: string; message: string }>(
    `/api/recommendations/${steamId}/discover/refresh`,
    { method: "POST" }
  )
}

export function getWishlist(steamId: string): Promise<DiscoverItem[]> {
  return apiFetch<DiscoverItem[]>(`/api/recommendations/${steamId}/discover/wishlist`)
}

export function addToWishlist(steamId: string, gameId: number): Promise<{ status: string; game_id: number }> {
  return apiFetch<{ status: string; game_id: number }>(
    `/api/recommendations/${steamId}/discover/wishlist/${gameId}`,
    { method: "POST" }
  )
}

export function removeFromWishlist(steamId: string, gameId: number): Promise<{ status: string; game_id: number }> {
  return apiFetch<{ status: string; game_id: number }>(
    `/api/recommendations/${steamId}/discover/wishlist/${gameId}`,
    { method: "DELETE" }
  )
}

export function refreshRecommendations(steamId: string): Promise<{ status: string }> {
  return apiFetch<{ status: string }>(`/api/recommendations/${steamId}/refresh`, { method: "POST" })
}

export function getRefreshStatus(steamId: string): Promise<{ running: boolean; igdb_enriched: number; igdb_total: number }> {
  return apiFetch<{ running: boolean; igdb_enriched: number; igdb_total: number }>(`/api/recommendations/${steamId}/refresh-status`)
}

export interface EmbeddingStats {
  library: {
    total: number
    embedded: number
    coverage: number
  }
  recommendations: {
    total: number
    embedded: number
    coverage: number
  }
}

export function getEmbeddingStats(steamId: string): Promise<EmbeddingStats> {
  return apiFetch<EmbeddingStats>(`/api/recommendations/${steamId}/embedding-stats`)
}

export function getExplanation(
  steamId: string,
  appId: number,
  forceRefresh = false
): Promise<{ explanation: string; steam_appid: number }> {
  const url = `/api/recommendations/${steamId}/${appId}/explanation${forceRefresh ? "?refresh=1" : ""}`
  return apiFetch(url)
}

export function getDiscoverExplanation(
  steamId: string,
  gameId: number,
  forceRefresh = false
): Promise<{ explanation: string; game_id: number }> {
  const url = `/api/recommendations/${steamId}/discover/explanation/${gameId}${forceRefresh ? "?refresh=1" : ""}`
  return apiFetch(url)
}

// ── LLM ───────────────────────────────────────────────────────────────────────

export function sendChat(
  steamId: string,
  message: string,
  context_game_ids?: number[]
): Promise<{ response: string }> {
  return apiFetch(`/api/llm/${steamId}/chat`, {
    method: "POST",
    body: JSON.stringify({ message, context_game_ids }),
  })
}

export function moodSearch(steamId: string, query: string): Promise<{ response: string }> {
  return apiFetch(`/api/llm/${steamId}/mood`, {
    method: "POST",
    body: JSON.stringify({ message: query }),
  })
}

// ── Chat sessions (DB-persisted) ──────────────────────────────────────────────

export interface RemoteChatSession {
  id: string
  title: string
  messages: Array<{ role: "user" | "assistant"; content: string }>
  created_at: string
  updated_at: string
}

export function loadChatSessions(steamId: string): Promise<RemoteChatSession[]> {
  return apiFetch<RemoteChatSession[]>(`/api/chats/${steamId}`)
}

export function saveChatSession(
  steamId: string,
  session: { id: string; title: string; messages: Array<{ role: string; content: string }> }
): Promise<RemoteChatSession> {
  return apiFetch<RemoteChatSession>(`/api/chats/${steamId}/${session.id}`, {
    method: "PUT",
    body: JSON.stringify(session),
  })
}

export function deleteChatSession(steamId: string, sessionId: string): Promise<void> {
  return apiFetch<void>(`/api/chats/${steamId}/${sessionId}`, { method: "DELETE" })
}

// ── Dataset ───────────────────────────────────────────────────────────────────

export interface DatasetStats {
  total_reviews: number
  library_reviews: number
  expanded_reviews: number
  games_covered: number
  library_games: number
  library_covered: number
  training_pairs: number
  positive_reviews: number
  negative_reviews: number
  total_catalog_games: number
  hltb_enriched_games: number
  hltb_with_data: number
}

export interface PullLogEntry {
  appid: number
  name: string
  status: "ok" | "no_reviews" | "already_saved" | "error"
  count: number
  reason?: string
}

export interface DatasetPullStatus {
  status: "idle" | "running" | "done" | "error" | "already_running" | "nothing_new" | "cancelled"
  total: number
  done: number
  errors: number
  skipped?: number
  message?: string
  log?: PullLogEntry[]
  no_reviews?: { appid: number; name: string; reason: string }[]
}

export interface ModelStatus {
  configured: string
  active: string
  downloaded: boolean
  size_gb?: number
  status: "ready" | "downloading" | "unreachable"
  note?: string
  error?: string
}

export interface GameSearchResult {
  steam_appid: number
  game_name: string
  source: string
  review_count: number
  avg_playtime_hours: number
}

export const getDatasetStats = (): Promise<DatasetStats> =>
  apiFetch("/api/dataset/stats")

export const getModelStatus = (): Promise<ModelStatus> =>
  apiFetch("/api/dataset/model-status")

export const pullLibraryReviews = (steamId: string, force = false): Promise<DatasetPullStatus> =>
  apiFetch(`/api/dataset/${steamId}/pull-library?force=${force}`, { method: "POST" })

export const cancelPullLibrary = (steamId: string): Promise<{ status: string }> =>
  apiFetch(`/api/dataset/${steamId}/cancel-pull`, { method: "POST" })

export const getPullStatus = (steamId: string): Promise<DatasetPullStatus> =>
  apiFetch(`/api/dataset/${steamId}/pull-status`)

export const expandDataset = (limit = 100): Promise<{ status: string }> =>
  apiFetch(`/api/dataset/expand?limit=${limit}`, { method: "POST" })

export const getExpandStatus = (): Promise<DatasetPullStatus> =>
  apiFetch("/api/dataset/expand-status")

export const searchDataset = (q: string): Promise<GameSearchResult[]> =>
  apiFetch(`/api/dataset/search?q=${encodeURIComponent(q)}`)

export const getDatasetExportUrl = (format: "alpaca" | "sharegpt" = "alpaca") =>
  `/api/proxy/dataset/export?format=${format}`

export interface EmbedStatus {
  status: "idle" | "running" | "done" | "error" | "nothing_new" | "already_running"
  total: number
  done: number
  errors: number
}

export const triggerEmbed = (): Promise<EmbedStatus> =>
  apiFetch("/api/dataset/embed", { method: "POST" })

export const getEmbedStatus = (): Promise<EmbedStatus> =>
  apiFetch("/api/dataset/embed-status")

export interface HltbEnrichmentStatus {
  status: "idle" | "running" | "complete"
  done?: number
  total?: number
  task_id?: string
  total_unenriched: number
  message?: string
}

export const getHltbEnrichmentStatus = (): Promise<HltbEnrichmentStatus> =>
  apiFetch("/api/dataset/hltb-enrichment-status")

export const triggerHltbEnrichment = (): Promise<{ status: string }> =>
  apiFetch("/api/dataset/enrich-hltb", { method: "POST" })

// ── Master Database ───────────────────────────────────────────────────────────

export interface MasterDbProgress {
  current_batch: number
  total_batches: number
  games_ingested: number
  percentage: number
}

export interface MasterDbStatus {
  total_games: number
  status: "idle" | "in_progress" | "complete" | "failed" | "unknown"
  progress: MasterDbProgress | null
}

export const getMasterDbStatus = (): Promise<MasterDbStatus> =>
  apiFetch("/api/master-db/status")

export const startMasterDbIngestion = (): Promise<{ status: string; task_id?: string; message: string }> =>
  apiFetch("/api/master-db/start", { method: "POST" })

export const cancelMasterDbIngestion = (): Promise<{ status: string; message: string }> =>
  apiFetch("/api/master-db/cancel", { method: "POST" })

// ── Catalog ───────────────────────────────────────────────────────────────────

export const getCatalogGames = (
  steamId: string, 
  opts: { search?: string; limit?: number; offset?: number } = {}
): Promise<UserGame[]> => {
  const params = new URLSearchParams()
  if (opts.search) params.set("search", opts.search)
  if (opts.limit) params.set("limit", String(opts.limit))
  if (opts.offset) params.set("offset", String(opts.offset))
  const qs = params.toString()
  return apiFetch<UserGame[]>(`/api/catalog/${steamId}${qs ? `?${qs}` : ""}`)
}

export const enrichCatalogGame = (steamId: string, gameId: number): Promise<{ status: string; game_id: number }> => {
  return apiFetch(`/api/catalog/${steamId}/enrich/${gameId}`, { method: "POST" })
}

// ── Profile & Reviews (Phase 1) ───────────────────────────────────────────────

export interface UserProfile {
  id: number
  user_id: number
  questionnaire_responses: string | null
  taste_description: string | null
  questionnaire_completed_at: string | null
  exploration_preference: number
  /** 0–1: blend toward recently played games vs total time/ratings in taste signals */
  taste_recency_emphasis: number
  created_at: string
  updated_at: string
}

export interface UserReview {
  id: number
  user_id: number
  game_id: number
  review_text: string
  rating: number | null
  would_recommend: boolean | null
  created_at: string
  updated_at: string
  game?: {
    id: number
    steam_appid: number
    name: string
    header_image?: string
  }
}

export interface UserGameFeedback {
  id: number
  user_id: number
  game_id: number
  feedback_type: string
  created_at: string
}

export const getProfile = (steamId: string): Promise<UserProfile> =>
  apiFetch(`/api/profile/${steamId}`)

export const updateProfile = (
  steamId: string,
  data: {
    questionnaire_responses?: string
    taste_description?: string
    exploration_preference?: number
    taste_recency_emphasis?: number
  }
): Promise<UserProfile> =>
  apiFetch(`/api/profile/${steamId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  })

export interface QuestionnaireQuestion {
  id: string
  text: string
  type: "single_choice" | "multiple_choice" | "scale"
  options?: string[]
  min_value?: number
  max_value?: number
}

export const getQuestionnaire = (): Promise<{ questions: QuestionnaireQuestion[] }> =>
  apiFetch("/api/profile/questionnaire")

export const submitQuestionnaire = (steamId: string, responses: Record<string, string | number | string[]>): Promise<UserProfile> =>
  apiFetch(`/api/profile/${steamId}/questionnaire`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(responses),
  })

export const submitFeedback = (steamId: string, gameId: number, feedbackType: string): Promise<UserGameFeedback> =>
  apiFetch(`/api/profile/${steamId}/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ game_id: gameId, feedback_type: feedbackType }),
  })

export const getUserReviews = (steamId: string): Promise<UserReview[]> =>
  apiFetch(`/api/reviews/${steamId}`)

export const getReviewForGame = (steamId: string, gameId: number): Promise<UserReview> =>
  apiFetch(`/api/reviews/${steamId}/game/${gameId}`)

export const createReview = (steamId: string, data: { game_id: number; review_text: string; rating?: number; would_recommend?: boolean }): Promise<UserReview> =>
  apiFetch(`/api/reviews/${steamId}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  })

export const updateReview = (steamId: string, gameId: number, data: { review_text?: string; rating?: number; would_recommend?: boolean }): Promise<UserReview> =>
  apiFetch(`/api/reviews/${steamId}/game/${gameId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  })

export const deleteReview = (steamId: string, gameId: number): Promise<{ status: string; game_id: number }> =>
  apiFetch(`/api/reviews/${steamId}/game/${gameId}`, { method: "DELETE" })


// --- Recommendation Feedback (Phase 0A-v2) ---

export interface FeedbackStats {
  liked_genres: Array<{ genre: string; count: number }>
  disliked_genres: Array<{ genre: string; count: number }>
  liked_developers: Array<{ developer: string; count: number }>
  disliked_developers: Array<{ developer: string; count: number }>
  avg_liked_length?: number
  total_likes: number
  total_dislikes: number
}

export const giveFeedback = (
  steamId: string,
  gameId: number,
  feedbackType: "like" | "dislike" | "dismiss",
  recommendationId?: number,
  rankPosition?: number
): Promise<RecommendationFeedback> =>
  apiFetch(`/api/recommendations/${steamId}/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      game_id: gameId,
      feedback_type: feedbackType,
      recommendation_id: recommendationId,
      rank_position: rankPosition,
    }),
  })

export const removeFeedback = (steamId: string, gameId: number): Promise<void> =>
  apiFetch(`/api/recommendations/${steamId}/feedback/${gameId}`, { method: "DELETE" })

export const getFeedbackHistory = (
  steamId: string,
  type?: "like" | "dislike",
  includeRemoved: boolean = false
): Promise<RecommendationFeedback[]> => {
  const params = new URLSearchParams()
  if (type) params.set("type", type)
  if (includeRemoved) params.set("include_removed", "true")
  const query = params.toString() ? `?${params.toString()}` : ""
  return apiFetch(`/api/recommendations/${steamId}/feedback${query}`)
}

export const getFeedbackStats = (steamId: string): Promise<FeedbackStats> =>
  apiFetch(`/api/recommendations/${steamId}/feedback/stats`)
