import type { Game, UserGame, Recommendation, LibraryStats } from "@/types"

/**
 * All requests go through /api/proxy — a Next.js server route that injects
 * API_SECRET_KEY server-side so it never reaches the browser bundle.
 */
const PROXY_BASE = "/api/proxy"

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  // Strip leading /api/ since the proxy already prefixes it
  const strippedPath = path.startsWith("/api/") ? path.slice(5) : path.replace(/^\//, "")
  const res = await fetch(`${PROXY_BASE}/${strippedPath}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    cache: "no-store",
  })

  if (!res.ok) {
    const text = await res.text().catch(() => res.statusText)
    throw new Error(`API error ${res.status}: ${text}`)
  }

  return res.json() as Promise<T>
}

// ── Library ───────────────────────────────────────────────────────────────────

export interface LibraryFilters {
  status?: string
  genre?: string
  game_mode?: string
  search?: string
  sort_by?: "playtime" | "name" | "rating" | "last_played"
  limit?: number
  offset?: number
}

export function getLibrary(steamId: string, filters: LibraryFilters = {}): Promise<UserGame[]> {
  const params = new URLSearchParams()
  Object.entries(filters).forEach(([k, v]) => {
    if (v !== undefined && v !== "") params.set(k, String(v))
  })
  return apiFetch<UserGame[]>(`/api/library/${steamId}?${params}`)
}

export function getUserGame(steamId: string, appId: number): Promise<UserGame> {
  return apiFetch<UserGame>(`/api/library/${steamId}/game/${appId}`)
}

export function updateUserGame(
  steamId: string,
  appId: number,
  data: { status?: string; personal_rating?: number; notes?: string }
): Promise<UserGame> {
  return apiFetch<UserGame>(`/api/library/${steamId}/game/${appId}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  })
}

export function triggerSync(steamId: string): Promise<{ status: string }> {
  return apiFetch<{ status: string }>(`/api/library/${steamId}/sync`, { method: "POST" })
}

// ── Stats ─────────────────────────────────────────────────────────────────────

export function getStats(steamId: string): Promise<LibraryStats> {
  return apiFetch<LibraryStats>(`/api/stats/${steamId}`)
}

// ── Recommendations ───────────────────────────────────────────────────────────

export function getRecommendations(steamId: string, limit = 20): Promise<Recommendation[]> {
  return apiFetch<Recommendation[]>(`/api/recommendations/${steamId}?limit=${limit}`)
}

export function refreshRecommendations(steamId: string): Promise<{ status: string }> {
  return apiFetch<{ status: string }>(`/api/recommendations/${steamId}/refresh`, { method: "POST" })
}

export function getExplanation(
  steamId: string,
  appId: number
): Promise<{ explanation: string; steam_appid: number }> {
  return apiFetch(`/api/recommendations/${steamId}/${appId}/explanation`)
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

export function moodSearch(
  steamId: string,
  query: string
): Promise<{ response: string }> {
  return apiFetch(`/api/llm/${steamId}/mood`, {
    method: "POST",
    body: JSON.stringify({ message: query }),
  })
}
