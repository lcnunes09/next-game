/** Used when the server gave no reason we can show (network down, 500). */
export const NINTENDO_LINK_FALLBACK =
  "The Nintendo link didn't work. Right-click the red button on the Nintendo page, choose Copy link, and paste it again."

/**
 * The message to show when linking Nintendo Switch fails.
 *
 * The server already says which mistake it was (the sign-in page's address
 * pasted by mistake, a link of the wrong shape, an expired or already-used
 * link). Those texts are written by us and never contain the pasted link,
 * so they are safe to show. Anything else gets the generic fallback.
 */
export function nintendoLinkErrorMessage(err: unknown): string {
  // Duck-typed on purpose: an ApiError carries a numeric `status` and the raw
  // response body in its message, and this also holds where the class is mocked.
  const { status, message } = (err ?? {}) as { status?: unknown; message?: unknown }
  if (typeof status !== "number" || ![400, 503].includes(status) || typeof message !== "string") {
    return NINTENDO_LINK_FALLBACK
  }
  const start = message.indexOf("{")
  if (start === -1) return NINTENDO_LINK_FALLBACK
  try {
    const detail = (JSON.parse(message.slice(start)) as { detail?: unknown }).detail
    return typeof detail === "string" && detail.trim() ? detail : NINTENDO_LINK_FALLBACK
  } catch {
    return NINTENDO_LINK_FALLBACK
  }
}
