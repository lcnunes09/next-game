export interface SessionData {
  steamId: string
  name: string
  avatar: string
}

// Module-level promise — created once per hard-reload, reused across all
// client-side navigations within the same browser session.
let _promise: Promise<SessionData | null> | null = null

/**
 * Fetch the current session exactly once per page load.
 * Subsequent calls return the same promise (no duplicate network requests).
 */
export function getSession(): Promise<SessionData | null> {
  if (!_promise) {
    _promise = fetch("/api/session", { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((s) => (s?.steamId ? (s as SessionData) : null))
      .catch(() => null)
  }
  return _promise
}

/**
 * Discard the cached value — call this immediately after sign-out so the
 * next navigation fetches a fresh (empty) session.
 */
export function clearSessionCache(): void {
  _promise = null
}
