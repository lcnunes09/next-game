/** Used only when nothing more specific is known. */
export const NINTENDO_LINK_FALLBACK =
  "The Nintendo link didn't work. Right-click the red button on the Nintendo page, choose Copy link, and paste it again."

/** The app answered with an error it gave no reason for. The link itself is not to blame. */
export const NINTENDO_LINK_SERVER =
  "The app hit a problem while linking Nintendo, so the link may be used up. Start the link again. If it keeps failing, run `next-game logs backend`."

/** The app's own sign-in has ended. */
export const NINTENDO_LINK_SIGNED_OUT = "You were signed out of the app. Sign in again, then start the Nintendo link again."

/** The request never reached the app. */
export const NINTENDO_LINK_NETWORK = "Couldn't reach the app. Check that it is running, then try again."

/**
 * The message to show when linking Nintendo Switch fails.
 *
 * The server already says which step failed (the sign-in page's address
 * pasted by mistake, a link of the wrong shape, an expired or already-used
 * link, a problem on our side). Those texts are written by us and never
 * contain the pasted link, so they are safe to show for any error status.
 * Without a reason, the status tells which kind of failure it was.
 */
export function nintendoLinkErrorMessage(err: unknown): string {
  // Duck-typed on purpose: an ApiError carries a numeric `status` and the raw
  // response body in its message, and this also holds where the class is mocked.
  // fetch() rejects with a TypeError when the request never got an answer;
  // any other TypeError is a bug in our own code and must not read as "offline".
  if (err instanceof TypeError && /fetch|network|load failed/i.test(err.message)) return NINTENDO_LINK_NETWORK
  if (err instanceof Error && err.message.startsWith("Failed to parse JSON")) return NINTENDO_LINK_SERVER
  const { status, message } = (err ?? {}) as { status?: unknown; message?: unknown }
  if (typeof status !== "number") return NINTENDO_LINK_FALLBACK
  if (status === 401) return NINTENDO_LINK_SIGNED_OUT
  const reason = typeof message === "string" ? readDetail(message) : null
  if (reason) return reason
  return status >= 500 ? NINTENDO_LINK_SERVER : NINTENDO_LINK_FALLBACK
}

/** The `detail` text of a JSON error body, or null when there is none to show. */
function readDetail(message: string): string | null {
  const start = message.indexOf("{")
  if (start === -1) return null
  try {
    const detail = (JSON.parse(message.slice(start)) as { detail?: unknown }).detail
    return typeof detail === "string" && detail.trim() ? detail : null
  } catch {
    return null
  }
}
