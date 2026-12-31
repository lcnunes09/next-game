import type { UserGame, GamePlatformRef, UnlinkPlatformRefResponse, LibraryMergeResponse, MergeHistoryEntry, UndoMergeResponse, Recommendation, LibraryStats, RecommendationQualityStats, DiscoverItem, RecommendationFeedback, ContinuePlayingItem, Game, IgdbSearchResult, FeedbackStats, TasteProfileRead, RatingsSummary, RatedReviewedGameEntry, PatternsRead, MoodSearchResult, ChatGameRef, WrapUpPlatform, WrapUpRead, HubPlatform, AchievementsHubResponse, GameAchievementsDetailResponse, XboxMythicResponse, TrophyHuntGoal } from "@/types"
export type { FeedbackStats } from "@/types"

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

export function getLibrary(opts: { includeHidden?: boolean; limit?: number } = {}): Promise<UserGame[]> {
  const params = new URLSearchParams()
  if (opts.includeHidden) params.set("include_hidden", "true")
  if (opts.limit) params.set("limit", String(opts.limit))
  const qs = params.toString()
  return apiFetch<UserGame[]>(`/api/library${qs ? `?${qs}` : ""}`)
}

export function getHiddenGames(): Promise<UserGame[]> {
  return apiFetch<UserGame[]>(`/api/library/hidden`)
}

export function getUserGame(gameId: number): Promise<UserGame> {
  return apiFetch<UserGame>(`/api/library/game/${gameId}`)
}

export function updateUserGame(
    gameId: number,
  // personal_rating is nullable, not just optional: omitting the key leaves
  // the rating untouched, while an explicit null clears it — 1-10 sets it.
  // status_locked: omitted or true locks `status` to the given value;
  // explicit false resets to auto — the server recomputes status itself
  // rather than trusting whatever `status` is also in the payload.
  data: {
    status?: string
    status_locked?: boolean
    personal_rating?: number | null
    notes?: string
    hidden?: boolean
    is_favorite?: boolean
    trophy_hunting?: boolean
    trophy_hunt_goal?: TrophyHuntGoal | null
  }
): Promise<UserGame> {
  return apiFetch<UserGame>(`/api/library/game/${gameId}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  })
}

export function updateSourceFormat(sourceId: number, format: "digital" | "physical"): Promise<UserGame> {
  return apiFetch<UserGame>(`/api/library/sources/${sourceId}`, {
    method: "PATCH",
    body: JSON.stringify({ format }),
  })
}

export function addSource(gameId: number, platform: string, format: "digital" | "physical"): Promise<UserGame> {
  return apiFetch<UserGame>(`/api/library/game/${gameId}/sources`, {
    method: "POST",
    body: JSON.stringify({ platform, format }),
  })
}

export function removeSource(sourceId: number): Promise<UserGame> {
  return apiFetch<UserGame>(`/api/library/sources/${sourceId}`, {
    method: "DELETE",
  })
}

export function setSourceCurrent(sourceId: number, current: boolean): Promise<UserGame> {
  return apiFetch<UserGame>(`/api/library/sources/${sourceId}/current`, {
    method: "PATCH",
    body: JSON.stringify({ current }),
  })
}

export function correctSourcePlatform(sourceId: number, platform: string): Promise<UserGame> {
  return apiFetch<UserGame>(`/api/library/sources/${sourceId}/platform`, {
    method: "PATCH",
    body: JSON.stringify({ platform }),
  })
}

export function mergeLibraryGames(payload: {
  loser_game_id: number
  winner_game_id: number
  allow_same_platform_conflict?: boolean
}): Promise<LibraryMergeResponse> {
  return apiFetch<LibraryMergeResponse>("/api/library/merge", {
    method: "POST",
    body: JSON.stringify(payload),
  })
}

export function getRecentMerges(opts?: {
  includeUndone?: boolean
  winnerGameId?: number
  limit?: number
}): Promise<MergeHistoryEntry[]> {
  const qs = new URLSearchParams()
  if (opts?.includeUndone) qs.set("include_undone", "true")
  if (opts?.winnerGameId !== undefined) qs.set("winner_game_id", String(opts.winnerGameId))
  if (opts?.limit !== undefined) qs.set("limit", String(opts.limit))
  const suffix = qs.toString()
  return apiFetch<MergeHistoryEntry[]>(`/api/library/merges${suffix ? `?${suffix}` : ""}`)
}

export function undoLibraryMerge(mergeId: number): Promise<UndoMergeResponse> {
  return apiFetch<UndoMergeResponse>(`/api/library/merges/${mergeId}/undo`, {
    method: "POST",
  })
}

export function extractUndoErrorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    const jsonStart = err.message.indexOf("{")
    if (jsonStart !== -1) {
      try {
        const parsed = JSON.parse(err.message.slice(jsonStart)) as {
          detail?: string | { message?: string }
        }
        if (typeof parsed.detail === "string" && parsed.detail.trim()) {
          return parsed.detail
        }
        if (parsed.detail && typeof parsed.detail === "object" && parsed.detail.message) {
          return parsed.detail.message
        }
      } catch {
        // Fall through to generic message
      }
    }
    if (err.status === 409) {
      return "Could not undo this merge because of a conflict with current library data."
    }
  }
  return "Failed to undo merge."
}

export function getGamePlatformRefs(gameId: number): Promise<GamePlatformRef[]> {
  return apiFetch<GamePlatformRef[]>(`/api/library/game/${gameId}/platform-refs`)
}

export function unlinkPlatformRef(gameId: number, refId: number): Promise<UnlinkPlatformRefResponse> {
  return apiFetch<UnlinkPlatformRefResponse>(`/api/library/game/${gameId}/platform-refs/${refId}`, {
    method: "DELETE",
  })
}

export function triggerSync(
    opts?: { force?: boolean }
): Promise<{ status: string }> {
  const q = opts?.force ? "?force=true" : ""
  return apiFetch<{ status: string }>(`/api/library/sync${q}`, { method: "POST" })
}

export type SyncSourceState = "not_connected" | "syncing" | "synced" | "needs_attention"
export type SyncSourceAction = "retry" | "reconnect"
export type DetailsState = "idle" | "running" | "blocked" | "done"

/** One store on the Library page's sources card. */
export interface SyncSource {
  platform: string
  label: string
  linked: boolean
  status: SyncSourceState
  game_count: number
  last_sync_at: string | null
  /** Stable code the UI maps to its own copy; `error_detail` is never shown. */
  error_code: string | null
  error_detail: string | null
  action: SyncSourceAction | null
}

/** Library-scoped progress of the background details loading. */
export interface SyncDetails {
  total_games: number
  details_done: number
  hltb_done: number
  state: DetailsState
  blocked_reason: string | null
  last_progress_at: string | null
}

export interface SyncStatus {
  status: "not_started" | "syncing" | "complete" | "recently_synced" | "error"
  sources?: SyncSource[]
  details?: SyncDetails
  /** Present during re-sync while previous sync time is still known */
  last_sync_at?: string
  game_count?: number
  /** Set when the last background Steam sync failed (see GET sync-status) */
  error?: string
}

export function getSyncStatus(): Promise<SyncStatus> {
  return apiFetch<SyncStatus>(`/api/library/sync-status`)
}

export function recalculateStatuses(): Promise<{ updated: number; total: number }> {
  return apiFetch<{ updated: number; total: number }>(
    `/api/library/recalculate-statuses`,
    { method: "POST" }
  )
}

// ── Stats ─────────────────────────────────────────────────────────────────────

export function getStats(): Promise<LibraryStats> {
  return apiFetch<LibraryStats>(`/api/stats`)
}

export function getPatterns(): Promise<PatternsRead> {
  return apiFetch<PatternsRead>(`/api/stats/patterns`)
}

// ── Year wrap-up ──────────────────────────────────────────────────────────────

export function getWrapUp(year: number, platforms: WrapUpPlatform[]): Promise<WrapUpRead> {
  const query = new URLSearchParams({ year: String(year), platforms: platforms.join(",") })
  return apiFetch<WrapUpRead>(`/api/wrap-up?${query}`)
}

// ── Users ─────────────────────────────────────────────────────────────────────

/** The signed-in account. Only the wrap-up export reads it, and only when the name switch is on. */
export function getCurrentUser(): Promise<{ display_name: string | null }> {
  return apiFetch<{ display_name: string | null }>(`/api/users`)
}

/** The saved time zone, an IANA name; "UTC" until the owner sets one (specs/year-wrap-up-truthful-data.md). */
export function getTimeZone(): Promise<string> {
  return apiFetch<{ time_zone: string }>(`/api/users`).then((u) => u.time_zone)
}

export function setTimeZone(timeZone: string): Promise<{ time_zone: string }> {
  return apiFetch<{ time_zone: string }>(`/api/users/time-zone`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ time_zone: timeZone }),
  })
}

export function deleteAccount(): Promise<void> {
  return apiFetch<void>(`/api/users`, { method: "DELETE" })
}

// ── Recommendations ───────────────────────────────────────────────────────────

export function getRecommendations(limit = 20): Promise<Recommendation[]> {
  return apiFetch<Recommendation[]>(`/api/recommendations?limit=${limit}`)
}

/** The lane's current batch. `refresh` asks the backend for a new one — only the
 *  Refresh button should pass it; coming back to the tab must not rotate the list. */
export function getContinuePlaying(limit = 10, refresh = false): Promise<ContinuePlayingItem[]> {
  return apiFetch<ContinuePlayingItem[]>(
    `/api/recommendations/continue-playing?limit=${limit}${refresh ? "&refresh=1" : ""}`
  )
}

export function getContinuePlayingExplanation(
  gameId: number,
  forceRefresh = false
): Promise<{ explanation: string; game_id: number }> {
  return apiFetch<{ explanation: string; game_id: number }>(
    `/api/recommendations/continue-playing/${gameId}/explanation${forceRefresh ? "?refresh=1" : ""}`
  )
}

// ── Discover (recommendations outside library) ─────────────────────────────────

export function getDiscoverRecommendations(limit = 20): Promise<DiscoverItem[]> {
  return apiFetch<DiscoverItem[]>(`/api/recommendations/discover?limit=${limit}`)
}

export function getNewReleaseRecommendations(limit = 10): Promise<DiscoverItem[]> {
  return apiFetch<DiscoverItem[]>(`/api/recommendations/new-releases?limit=${limit}`)
}

export function getUpcomingReleaseRecommendations(limit = 30): Promise<DiscoverItem[]> {
  return apiFetch<DiscoverItem[]>(`/api/recommendations/upcoming-releases?limit=${limit}`)
}

export function refreshDiscover(): Promise<{ status: string; message: string }> {
  return apiFetch<{ status: string; message: string }>(
    `/api/recommendations/discover/refresh`,
    { method: "POST" }
  )
}

export function getWishlist(): Promise<DiscoverItem[]> {
  return apiFetch<DiscoverItem[]>(`/api/recommendations/discover/wishlist`)
}

export function addToWishlist(gameId: number): Promise<{ status: string; game_id: number }> {
  return apiFetch<{ status: string; game_id: number }>(
    `/api/recommendations/discover/wishlist/${gameId}`,
    { method: "POST" }
  )
}

export function removeFromWishlist(gameId: number): Promise<{ status: string; game_id: number }> {
  return apiFetch<{ status: string; game_id: number }>(
    `/api/recommendations/discover/wishlist/${gameId}`,
    { method: "DELETE" }
  )
}

export function setWishlistPlatform(
  gameId: number,
  platform: string | null
): Promise<{ game_id: number; intended_platform: string | null }> {
  return apiFetch<{ game_id: number; intended_platform: string | null }>(
    `/api/recommendations/discover/wishlist/${gameId}/platform`,
    { method: "PATCH", body: JSON.stringify({ platform }) }
  )
}

export function refreshRecommendations(): Promise<{ status: string }> {
  return apiFetch<{ status: string }>(`/api/recommendations/refresh`, { method: "POST" })
}

export interface RefreshStatus {
  running: boolean
  igdb_enriched: number
  igdb_total: number
  /** Community-tag coverage (Souls-like, Roguelike, ...) for this user's own library — a separate, non-blocking background process. */
  steam_tags_enriched: number
  steam_tags_total: number
}

export function getRefreshStatus(): Promise<RefreshStatus> {
  return apiFetch<RefreshStatus>(`/api/recommendations/refresh-status`)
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

export function getEmbeddingStats(): Promise<EmbeddingStats> {
  return apiFetch<EmbeddingStats>(`/api/recommendations/embedding-stats`)
}

export function getRecommendationQualityStats(): Promise<RecommendationQualityStats> {
  return apiFetch<RecommendationQualityStats>(`/api/recommendations/quality-stats`)
}

export function getExplanation(
    gameId: number,
  forceRefresh = false
): Promise<{ explanation: string; steam_appid: number }> {
  const url = `/api/recommendations/game/${gameId}/explanation${forceRefresh ? "?refresh=1" : ""}`
  return apiFetch(url)
}

export function getDiscoverExplanation(
    gameId: number,
  forceRefresh = false
): Promise<{ explanation: string; game_id: number }> {
  const url = `/api/recommendations/discover/explanation/${gameId}${forceRefresh ? "?refresh=1" : ""}`
  return apiFetch(url)
}

// ── LLM ───────────────────────────────────────────────────────────────────────

export interface ChatTurn {
  role: "user" | "assistant"
  content: string
}

/** One tap-to-answer button under a clarifying question: `label` is shown,
 *  `message` is what tapping it sends. */
export interface ChatChip {
  label: string
  message: string
}

/** `history` is the thread's prior turns, oldest first — without them a
 *  follow-up ("which of those have I started?") has nothing to resolve
 *  against, since the backend keeps no conversation state of its own. */
export function sendChat(
  message: string,
  opts: { history?: ChatTurn[]; context_game_ids?: number[]; thread_id?: string; signal?: AbortSignal } = {}
): Promise<{ response: string; source?: string; dropped_sentences?: number; games?: ChatGameRef[]; turn_id?: number | null; suggest_word?: string | null; chips?: ChatChip[] }> {
  return apiFetch(`/api/llm/chat`, {
    method: "POST",
    signal: opts.signal,
    body: JSON.stringify({ message, history: opts.history, context_game_ids: opts.context_game_ids, thread_id: opts.thread_id }),
  })
}

/** A thumbs up or down, or a "this is wrong" note, on one saved answer. */
export function sendChatFeedback(body: { turn_id: number; rating?: 1 | -1; correction?: string; correction_game_id?: number }): Promise<void> {
  return apiFetch<void>(`/api/llm/chat/feedback`, { method: "POST", body: JSON.stringify(body) })
}

export interface ChatLearningState {
  enabled: boolean
  turns: number
  feedback: number
  glossary: number
  retention_months: number
}

/** Whether chat learning is on, with counts of what is saved (never any text). */
export function getChatLearning(): Promise<ChatLearningState> {
  return apiFetch<ChatLearningState>(`/api/llm/chat/learning`)
}

/** Turn chat learning on or off. Turning it off keeps what is already saved. */
export function setChatLearning(enabled: boolean): Promise<ChatLearningState> {
  return apiFetch<ChatLearningState>(`/api/llm/chat/learning`, { method: "PUT", body: JSON.stringify({ enabled }) })
}

export interface GlossaryState {
  enabled: boolean
  entries: { id: number; phrase: string; kind: string; target_label: string | null; state: string }[]
  options: { genres: string[]; statuses: string[]; platforms: string[] }
}

/** The player's saved words for the chat, with the choices the form offers. */
export function getGlossary(): Promise<GlossaryState> {
  return apiFetch<GlossaryState>(`/api/llm/chat/glossary`)
}

export function addGlossaryEntry(body: { phrase: string; kind: string; target?: string; game_id?: number }): Promise<void> {
  return apiFetch<void>(`/api/llm/chat/glossary`, { method: "POST", body: JSON.stringify(body) })
}

export function deleteGlossaryEntry(id: number): Promise<void> {
  return apiFetch<void>(`/api/llm/chat/glossary/${id}`, { method: "DELETE" })
}

export function moodSearch(query: string): Promise<MoodSearchResult> {
  return apiFetch<MoodSearchResult>(`/api/llm/mood`, {
    method: "POST",
    body: JSON.stringify({ message: query }),
  })
}

/** Whether the AI is on. state "disabled" means `next-game ai off`; see
 *  lib/hooks/useAiEnabled for how the UI reads it. */
export function getLlmStatus(): Promise<{ state: "loaded" | "unloaded" | "unavailable" | "disabled"; model: string; expires_at: string | null }> {
  return apiFetch(`/api/llm/status`)
}

/** Ask the backend to load the chat model now (202, returns before the load
 *  finishes). Call through lib/assistantWarmup's throttle, not directly. */
export function warmAssistant(): Promise<void> {
  return apiFetch<void>(`/api/llm/warm`, { method: "POST" })
}

// ── Chat sessions (DB-persisted) ──────────────────────────────────────────────

export interface RemoteChatSession {
  id: string
  title: string
  messages: Array<{ role: "user" | "assistant"; content: string }>
  created_at: string
  updated_at: string
}

export function loadChatSessions(): Promise<RemoteChatSession[]> {
  return apiFetch<RemoteChatSession[]>(`/api/chats`)
}

export function saveChatSession(
    session: { id: string; title: string; messages: Array<{ role: string; content: string }> }
): Promise<RemoteChatSession> {
  return apiFetch<RemoteChatSession>(`/api/chats/${session.id}`, {
    method: "PUT",
    body: JSON.stringify(session),
  })
}

export function deleteChatSession(sessionId: string): Promise<void> {
  return apiFetch<void>(`/api/chats/${sessionId}`, { method: "DELETE" })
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

export const pullLibraryReviews = (force = false): Promise<DatasetPullStatus> =>
  apiFetch(`/api/dataset/pull-library?force=${force}`, { method: "POST" })

export const cancelPullLibrary = (): Promise<{ status: string }> =>
  apiFetch(`/api/dataset/cancel-pull`, { method: "POST" })

export const getPullStatus = (): Promise<DatasetPullStatus> =>
  apiFetch(`/api/dataset/pull-status`)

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
  // Set when idle and Recheck Unmatched Games currently holds the shared
  // HowLongToBeat rate-limit bucket instead — this task will pick up once
  // that releases it.
  blocked_by?: string
  // Most recent hltb_enriched_at across the whole catalog, from ANY source
  // (this task, the hourly schedule that runs it, Recheck Unmatched's
  // retry pass, or someone opening a game) — null if nothing has ever
  // been checked. The one signal that proves background work is
  // happening between runs, when there's otherwise nothing "in progress"
  // to show.
  last_checked_at?: string | null
}

export const getHltbEnrichmentStatus = (): Promise<HltbEnrichmentStatus> =>
  apiFetch("/api/dataset/hltb-enrichment-status")

export const cancelHltbEnrichment = (): Promise<{ status: string }> =>
  apiFetch("/api/dataset/cancel-hltb-enrichment", { method: "POST" })

export interface RecheckUnmatchedStatus {
  status: "idle" | "running" | "complete"
  done?: number
  // The in-progress batch's size — distinct from `total` below, which is
  // always the current overall count still needing a recheck.
  batch_total?: number
  task_id?: string
  igdb_no_match: number
  hltb_no_match: number
  appid_no_match: number
  total: number
  message?: string
}

export const getRecheckUnmatchedStatus = (): Promise<RecheckUnmatchedStatus> =>
  apiFetch("/api/dataset/recheck-unmatched-status")

export const triggerRecheckUnmatched = (): Promise<{ status: string }> =>
  apiFetch("/api/dataset/recheck-unmatched", { method: "POST" })

export const cancelRecheckUnmatched = (): Promise<{ status: string }> =>
  apiFetch("/api/dataset/cancel-recheck-unmatched", { method: "POST" })

export interface UnmatchedIgdbGame {
  id: number
  name: string
  steam_appid: number | null
  release_year: number | null
  header_image: string | null
}

export const getUnmatchedIgdbGames = (): Promise<{ games: UnmatchedIgdbGame[]; total: number }> =>
  apiFetch("/api/dataset/unmatched-igdb-games")

export const manualIgdbMatch = (gameId: number, url: string): Promise<{ game: Game }> =>
  apiFetch(`/api/dataset/manual-igdb-match/${gameId}`, {
    method: "POST",
    body: JSON.stringify({ url }),
  })

export const ignoreIgdbMatch = (gameId: number): Promise<{ status: string; game_id: number }> =>
  apiFetch(`/api/dataset/ignore-igdb-match/${gameId}`, { method: "POST" })

// ── Master Database ───────────────────────────────────────────────────────────

export interface MasterDbProgress {
  current_batch: number
  total_batches: number
  games_ingested: number
  percentage: number
}

export interface MasterDbStatus {
  total_games: number
  status: "idle" | "in_progress" | "complete" | "failed" | "held_back" | "unknown"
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
    opts: { search?: string; subscription?: string; limit?: number; offset?: number } = {}
): Promise<UserGame[]> => {
  const params = new URLSearchParams()
  if (opts.search) params.set("search", opts.search)
  if (opts.subscription) params.set("subscription", opts.subscription)
  if (opts.limit) params.set("limit", String(opts.limit))
  if (opts.offset) params.set("offset", String(opts.offset))
  const qs = params.toString()
  return apiFetch<UserGame[]>(`/api/catalog${qs ? `?${qs}` : ""}`)
}

export const enrichCatalogGame = (gameId: number): Promise<{ status: string; game_id: number }> => {
  return apiFetch(`/api/catalog/enrich/${gameId}`, { method: "POST" })
}

export const recheckHltb = (gameId: number): Promise<{ status: string; game_id: number; game: Game }> => {
  return apiFetch(`/api/catalog/recheck-hltb/${gameId}`, { method: "POST" })
}

export const recheckIgdb = (gameId: number): Promise<{ status: string; game_id: number; game: Game }> => {
  return apiFetch(`/api/catalog/recheck-igdb/${gameId}`, { method: "POST" })
}

/** Starts one game's details lookups over (forgets earlier failures). Returns the reset game; ask for its details again afterwards. */
export const retryEnrichment = (gameId: number): Promise<{ game_id: number; game: Game }> =>
  apiFetch(`/api/catalog/retry-enrichment/${gameId}`, { method: "POST" })

export const manualHltbMatch = (gameId: number, url: string): Promise<{ game: Game }> =>
  apiFetch(`/api/catalog/manual-hltb-match/${gameId}`, {
    method: "POST",
    body: JSON.stringify({ url }),
  })

/** Creates a catalog entry from a pasted Steam store link, for a game the
 *  search box can't find at all. Idempotent — an appid already in the
 *  catalog is returned as-is, not duplicated. */
export const addCatalogGame = (steamUrl: string): Promise<Game> =>
  apiFetch(`/api/catalog/games`, {
    method: "POST",
    body: JSON.stringify({ steam_url: steamUrl }),
  })

/** Live IGDB search for "add a game" — the primary path, ahead of pasting
 *  a Steam link. Caller is responsible for debouncing; the backend enforces
 *  a 2-character minimum but not a request rate. */
export const searchIgdb = (query: string): Promise<IgdbSearchResult[]> =>
  apiFetch(`/api/catalog/search-igdb?q=${encodeURIComponent(query)}`)

export const addCatalogGameFromIgdb = (igdbId: number): Promise<Game> =>
  apiFetch(`/api/catalog/games/from-igdb`, {
    method: "POST",
    body: JSON.stringify({ igdb_id: igdbId }),
  })

// ── Profile & Reviews (see specs/enhanced-recommendations.md Phase 1) ─────────

export interface UserProfile {
  id: number
  user_id: number
  questionnaire_responses: string | null
  taste_description: string | null
  questionnaire_completed_at: string | null
  exploration_preference: number
  /** 0–1: blend toward recently played games vs total time/ratings in taste signals */
  taste_recency_emphasis: number
  has_gamepass: boolean
  /** "console" | "pc" | "ultimate" — null unless has_gamepass */
  gamepass_tier: string | null
  has_ps_plus: boolean
  auto_pause_enabled: boolean
  auto_pause_months: number
  auto_pause_require_other_game: boolean
  active_window_days: number
  merge_history_retention_days?: number
  created_at: string
  updated_at: string
}

export interface AutoPausePreview {
  would_pause: number
  would_resume: number
  skipped_no_date: number
  active_count: number
  has_recent_other_game: boolean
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

export const getProfile = (): Promise<UserProfile> =>
  apiFetch(`/api/profile`)

export const updateProfile = (
    data: {
    questionnaire_responses?: string
    taste_description?: string
    exploration_preference?: number
    taste_recency_emphasis?: number
    has_gamepass?: boolean
    gamepass_tier?: string
    has_ps_plus?: boolean
    auto_pause_enabled?: boolean
    auto_pause_months?: number
    auto_pause_require_other_game?: boolean
    active_window_days?: number
    merge_history_retention_days?: number
  }
): Promise<UserProfile> =>
  apiFetch(`/api/profile`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  })

export const getAutoPausePreview = (params?: {
  auto_pause_enabled?: boolean
  auto_pause_months?: number
  auto_pause_require_other_game?: boolean
  active_window_days?: number
}): Promise<AutoPausePreview> => {
  const qs = new URLSearchParams()
  if (params?.auto_pause_enabled !== undefined) {
    qs.set("auto_pause_enabled", String(params.auto_pause_enabled))
  }
  if (params?.auto_pause_months !== undefined) {
    qs.set("auto_pause_months", String(params.auto_pause_months))
  }
  if (params?.auto_pause_require_other_game !== undefined) {
    qs.set("auto_pause_require_other_game", String(params.auto_pause_require_other_game))
  }
  if (params?.active_window_days !== undefined) {
    qs.set("active_window_days", String(params.active_window_days))
  }
  const suffix = qs.toString()
  return apiFetch<AutoPausePreview>(`/api/profile/auto-pause-preview${suffix ? `?${suffix}` : ""}`)
}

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

export interface TastePreviewEntry {
  name: string
  score: number
  /** Inferred from playtime/ratings/favorites — pre-check as a starting point, not a final answer. */
  suggested: boolean
}

export interface TastePreview {
  genres: TastePreviewEntry[]
  themes: TastePreviewEntry[]
  has_play_history: boolean
}

export const getTastePreview = (): Promise<TastePreview> =>
  apiFetch("/api/profile/taste-preview")

export const submitQuestionnaire = (responses: Record<string, string | number | string[]>): Promise<UserProfile> =>
  apiFetch(`/api/profile/questionnaire`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(responses),
  })

export const getUserReviews = (): Promise<UserReview[]> =>
  apiFetch(`/api/reviews`)

export const getReviewForGame = (gameId: number): Promise<UserReview> =>
  apiFetch(`/api/reviews/game/${gameId}`)

export const createReview = (data: { game_id: number; review_text: string; rating?: number; would_recommend?: boolean }): Promise<UserReview> =>
  apiFetch(`/api/reviews`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  })

export const updateReview = (gameId: number, data: { review_text?: string; rating?: number; would_recommend?: boolean }): Promise<UserReview> =>
  apiFetch(`/api/reviews/game/${gameId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  })

export const deleteReview = (gameId: number): Promise<{ status: string; game_id: number }> =>
  apiFetch(`/api/reviews/game/${gameId}`, { method: "DELETE" })

export const improveReviewText = (reviewText: string): Promise<{ improved_text: string }> =>
  apiFetch(`/api/reviews/improve`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ review_text: reviewText }),
  })


// --- Recommendation Feedback (Phase 0A-v2) ---

export const giveFeedback = (
    gameId: number,
  feedbackType: "like" | "dislike" | "dismiss",
  recommendationId?: number,
  rankPosition?: number
): Promise<RecommendationFeedback> =>
  apiFetch(`/api/recommendations/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      game_id: gameId,
      feedback_type: feedbackType,
      recommendation_id: recommendationId,
      rank_position: rankPosition,
    }),
  })

export const removeFeedback = (gameId: number): Promise<void> =>
  apiFetch(`/api/recommendations/feedback/${gameId}`, { method: "DELETE" })

export const getFeedbackHistory = (
    type?: "like" | "dislike",
  includeRemoved: boolean = false
): Promise<RecommendationFeedback[]> => {
  const params = new URLSearchParams()
  if (type) params.set("type", type)
  if (includeRemoved) params.set("include_removed", "true")
  const query = params.toString() ? `?${params.toString()}` : ""
  return apiFetch(`/api/recommendations/feedback${query}`)
}

export const getFeedbackStats = (): Promise<FeedbackStats> =>
  apiFetch(`/api/recommendations/feedback/stats`)

export const getRatingsSummary = (): Promise<RatingsSummary> =>
  apiFetch(`/api/recommendations/ratings/stats`)

export const getRatedReviewedGames = (): Promise<RatedReviewedGameEntry[]> =>
  apiFetch(`/api/recommendations/ratings`)

export const getTasteProfile = (): Promise<TasteProfileRead> =>
  apiFetch(`/api/recommendations/taste-profile`)

// ── Platforms ─────────────────────────────────────────────────────────────────

export interface PlatformAccount {
  platform: string
  label: string
  linked: boolean
  display_name: string | null
  last_sync_at: string | null
  sync_last_error: string | null
  /** How the last sync ended; only "sign_in_failed" asks for a new sign-in. */
  sync_outcome?: "ok" | "partial" | "throttled" | "paused" | "sign_in_failed" | "error" | null
  available: boolean
  unavailable_reason: "not_implemented" | "not_configured" | null
  /** Which setting is wrong and how to fix it. Never holds a value. */
  unavailable_detail?: string | null
}

export interface CallUsageRow {
  service: string
  label: string
  /** null when the count cannot be read: never shown as zero. */
  calls_today: number | null
  day_cap: number
  state: "ok" | "slowed" | "paused" | "unknown"
  paused_until: string | null
}

export interface CallUsage {
  day: string
  services: CallUsageRow[]
}

/** Today's outbound calls per service against its daily cap. Counts only. */
export const getCallUsage = (): Promise<CallUsage> =>
  apiFetch("/api/platforms/call-usage")

export interface PlatformSyncStatus {
  status: "not_linked" | "never_synced" | "syncing" | "complete" | "error"
  game_count?: number
  last_sync_at?: string | null
  error?: string | null
  /** True while a pressed Sync waits for a worker to start it. */
  queued?: boolean
}

export const getPlatforms = (): Promise<PlatformAccount[]> =>
  apiFetch("/api/platforms")

/**
 * Where to send the user to authorise Xbox.
 *
 * The address bar's origin is passed along because the session cookie only
 * goes to the exact address the user typed (localhost, 127.0.0.1 or a LAN
 * address). Microsoft's redirect has to bring them back to that same address,
 * or the app finds no session and shows the login page.
 */
export const getXboxLinkUrl = (): Promise<{ authorization_url: string }> =>
  apiFetch(`/api/platforms/xbox/link?return_to=${encodeURIComponent(window.location.origin)}`)

/**
 * Exchange a pasted npsso for a working PlayStation link.
 *
 * Unlike Xbox there's no redirect — PSN has no OAuth authorization URL to
 * send the user to, so the credential is pasted directly into a form and
 * sent here once. The backend exchanges it immediately; nothing about it is
 * ever stored client-side or echoed back in a response.
 */
export const linkPlaystation = (npsso: string): Promise<{ status: string; display_name: string | null }> =>
  apiFetch("/api/platforms/playstation/link", {
    method: "POST",
    body: JSON.stringify({ npsso }),
  })

export const getNintendoLinkUrl = (): Promise<{ authorization_url: string }> =>
  apiFetch("/api/platforms/nintendo/link")

/**
 * Exchange the URL the user pasted back after authorising on
 * accounts.nintendo.com for a working Nintendo Switch link.
 *
 * A genuine hybrid of the two functions above: like getXboxLinkUrl, a real
 * authorization URL was built server-side first — but Nintendo's redirect
 * target is a custom app URL scheme no browser can hand back to this app
 * automatically, so the user copies the resulting (failed) address and
 * pastes it here, the same paste-once, never-stored-client-side shape
 * linkPlaystation already has.
 */
export const linkNintendo = (redirectUrl: string): Promise<{ status: string; display_name: string | null }> =>
  apiFetch("/api/platforms/nintendo/link", {
    method: "POST",
    body: JSON.stringify({ redirect_url: redirectUrl }),
  })

export const getPlatformSyncStatus = (platform: string): Promise<PlatformSyncStatus> =>
  apiFetch(`/api/platforms/${platform}/sync-status`)

export const syncPlatform = (platform: string): Promise<{ status: string }> =>
  apiFetch(`/api/platforms/${platform}/sync`, { method: "POST" })

export interface PsPlusCatalogStatus {
  game_count: number
  last_synced_at: string | null
}

/** Separate from syncPlatform — PS Plus catalog sync (which subscription
 * games are available) is a different kind of sync from library sync
 * (which games are owned), manual-only and synchronous. */
export const syncPsPlusCatalog = (): Promise<{ status: string; seen: number; removed: number }> =>
  apiFetch("/api/platforms/playstation/sync-catalog", { method: "POST" })

export const getPsPlusCatalogStatus = (): Promise<PsPlusCatalogStatus> =>
  apiFetch("/api/platforms/playstation/catalog-status")

export const unlinkPlatform = (platform: string): Promise<void> =>
  apiFetch(`/api/platforms/${platform}`, { method: "DELETE" })

// ── NotebookLM Export (see specs/notebook-export.md) ──────────────────────────

export interface NotebookExportFileMeta {
  filename: string
  size_bytes: number
}

export interface NotebookExportSummary {
  generated_at: string
  total_bytes: number
  part_count: number
  files: NotebookExportFileMeta[]
  game_count: number
  wishlist_count: number
  review_count: number
  note_count: number
  recommendation_count: number
  feedback_count: number
  chat_session_count: number
  chat_message_count: number
}

export interface NotebookExportStatus {
  status: "idle" | "running" | "done" | "error"
  progress: number
  step: string
  started_at?: string | null
  completed_at?: string | null
  error?: string | null
  summary?: NotebookExportSummary | null
}

export interface NotebookExportFileContent {
  filename: string
  content: string
  size_bytes: number
}

export interface NotebookExportPayload {
  generated_at: string
  total_bytes: number
  part_count: number
  files: NotebookExportFileContent[]
}

export const startNotebookExport = (): Promise<NotebookExportStatus> =>
  apiFetch(`/api/export/notebook/start`, { method: "POST" })

export const getNotebookExportStatus = (): Promise<NotebookExportStatus> =>
  apiFetch(`/api/export/notebook/status`)

export const downloadNotebookExport = (): Promise<NotebookExportPayload> =>
  apiFetch(`/api/export/notebook/download`)

// ── Trophies & Achievements Hub (see specs/achievements-hub.md Phase 2) ──────

export function getAchievementsHub(opts: {
  platform?: HubPlatform | null
  page?: number
  pageSize?: number
} = {}): Promise<AchievementsHubResponse> {
  const params = new URLSearchParams()
  if (opts.platform) params.set("platform", opts.platform)
  if (opts.page) params.set("page", String(opts.page))
  if (opts.pageSize) params.set("page_size", String(opts.pageSize))
  const qs = params.toString()
  return apiFetch<AchievementsHubResponse>(`/api/achievements/hub${qs ? `?${qs}` : ""}`)
}

export function getGameAchievements(gameId: number): Promise<GameAchievementsDetailResponse> {
  return apiFetch<GameAchievementsDetailResponse>(`/api/achievements/game/${gameId}`)
}

export function setXboxMythicStatus(
  gameId: number,
  mythicUnlocked: boolean | null,
): Promise<XboxMythicResponse> {
  return apiFetch<XboxMythicResponse>(`/api/achievements/game/${gameId}/mythic`, {
    method: "PATCH",
    body: JSON.stringify({ mythic_unlocked: mythicUnlocked }),
  })
}
