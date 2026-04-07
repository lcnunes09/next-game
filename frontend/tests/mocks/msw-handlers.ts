/**
 * Shared MSW helpers for `/api/proxy/*` (see lib/api.ts → apiFetch).
 *
 * Use path suffix only (no `/api/proxy` prefix), e.g. `mswGet("library/:id", ...)`
 * or `mswGet(\`library/${steamId}\`, ...)`.
 */
import { http, type HttpResponseResolver } from "msw"

/** Full URL path under Next: `/api/proxy` + normalized suffix. */
export function mswProxyPath(suffix: string): string {
  const s = suffix.startsWith("/") ? suffix : `/${suffix}`
  return `/api/proxy${s}`
}

export function mswGet(
  pathSuffix: string,
  resolver: HttpResponseResolver
): ReturnType<typeof http.get> {
  return http.get(mswProxyPath(pathSuffix), resolver)
}

export function mswPost(
  pathSuffix: string,
  resolver: HttpResponseResolver
): ReturnType<typeof http.post> {
  return http.post(mswProxyPath(pathSuffix), resolver)
}

export function mswPatch(
  pathSuffix: string,
  resolver: HttpResponseResolver
): ReturnType<typeof http.patch> {
  return http.patch(mswProxyPath(pathSuffix), resolver)
}

export function mswPut(
  pathSuffix: string,
  resolver: HttpResponseResolver
): ReturnType<typeof http.put> {
  return http.put(mswProxyPath(pathSuffix), resolver)
}

export function mswDelete(
  pathSuffix: string,
  resolver: HttpResponseResolver
): ReturnType<typeof http.delete> {
  return http.delete(mswProxyPath(pathSuffix), resolver)
}

/** POST /api/proxy/recommendations/:steamId/feedback */
export function postRecommendationsFeedback(
  steamId: string,
  resolver: HttpResponseResolver
): ReturnType<typeof http.post> {
  return mswPost(`recommendations/${steamId}/feedback`, resolver)
}

/** DELETE /api/proxy/recommendations/:steamId/feedback/:gameId */
export function deleteRecommendationsFeedback(
  steamId: string,
  gameId: number,
  resolver: HttpResponseResolver
): ReturnType<typeof http.delete> {
  return mswDelete(`recommendations/${steamId}/feedback/${gameId}`, resolver)
}

/** GET /api/proxy/recommendations/:steamId/feedback */
export function getRecommendationsFeedback(
  steamId: string,
  resolver: HttpResponseResolver
): ReturnType<typeof http.get> {
  return mswGet(`recommendations/${steamId}/feedback`, resolver)
}

/** GET /api/proxy/recommendations/:steamId/feedback/stats */
export function getRecommendationsFeedbackStats(
  steamId: string,
  resolver: HttpResponseResolver
): ReturnType<typeof http.get> {
  return mswGet(`recommendations/${steamId}/feedback/stats`, resolver)
}
