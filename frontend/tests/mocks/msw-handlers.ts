/**
 * Shared MSW helpers for `/api/proxy/*` (see lib/api.ts → apiFetch).
 *
 * Use path suffix only (no `/api/proxy` prefix), e.g. `mswGet("library/:id", ...)`
 * or `mswGet(\`library\`, ...)`.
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

/** POST /api/proxy/recommendations/feedback */
export function postRecommendationsFeedback(
  resolver: HttpResponseResolver
): ReturnType<typeof http.post> {
  return mswPost(`recommendations/feedback`, resolver)
}

/** DELETE /api/proxy/recommendations/feedback/:gameId */
export function deleteRecommendationsFeedback(
  gameId: number,
  resolver: HttpResponseResolver
): ReturnType<typeof http.delete> {
  return mswDelete(`recommendations/feedback/${gameId}`, resolver)
}

/** GET /api/proxy/recommendations/feedback */
export function getRecommendationsFeedback(
  resolver: HttpResponseResolver
): ReturnType<typeof http.get> {
  return mswGet(`recommendations/feedback`, resolver)
}

/** GET /api/proxy/recommendations/feedback/stats */
export function getRecommendationsFeedbackStats(
  resolver: HttpResponseResolver
): ReturnType<typeof http.get> {
  return mswGet(`recommendations/feedback/stats`, resolver)
}
