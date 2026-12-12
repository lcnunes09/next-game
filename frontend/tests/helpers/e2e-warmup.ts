/**
 * Compiles every route the E2E specs visit before any test starts.
 *
 * Next's dev server compiles a route on its first request and hot-reloads the
 * pages other workers already have open. A reload during an axe audit destroys
 * its page context, so the gate requests each route once, sequentially.
 */

export const WARMUP_ROUTES = [
  "/login",
  "/library",
  "/catalog",
  "/wishlist",
  "/recommendations",
  "/insights",
  "/stats",
  "/chat",
  "/settings",
]

const REQUEST_TIMEOUT_MS = 60_000

/** Never throws: a failed warm-up only means the first test pays the compile. */
export async function warmUpRoutes(
  baseUrl: string,
  sessionToken: string,
  fetchFn: typeof fetch = fetch
): Promise<void> {
  for (const route of WARMUP_ROUTES) {
    try {
      await fetchFn(`${baseUrl}${route}`, {
        headers: { cookie: `ng_session=${sessionToken}` },
        redirect: "manual",
        signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
      })
    } catch {
      // Left to the tests themselves to report.
    }
  }
}
