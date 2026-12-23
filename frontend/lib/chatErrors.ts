/**
 * What the chat page tells the player when a message could not be answered.
 *
 * One message per cause, so "busy, try again" and "the AI is off" never look
 * the same. The text comes from the status and a few known phrases in the
 * backend's `detail`; raw error text is never shown, because it can carry
 * internal addresses.
 */

/** The longest message the backend accepts (ChatMessage.message). */
export const MAX_CHAT_MESSAGE_CHARS = 500

/** How long the page waits for an answer: a little over the backend's own 90
 *  second model limit, so the backend's clearer error normally arrives first. */
export const CHAT_TIMEOUT_MS = 100_000

/** After this long without an answer the page says it is still working. */
export const STILL_WORKING_MS = 20_000

export const STOPPED_CHAT_MESSAGE = "You stopped this answer. Ask again whenever you like."

const TIMEOUT_MESSAGE =
  "The assistant took too long to answer. It may still have been loading, so trying again is usually faster."

export const GENERIC_CHAT_ERROR =
  "I couldn't get an answer just now. Please try again in a moment."

function statusOf(err: unknown): number | null {
  const status = (err as { status?: unknown } | null)?.status
  return typeof status === "number" ? status : null
}

/** The `detail` of the backend's JSON error body. ApiError carries it inside
 *  its message ("API error 503: {...}"). */
function detailOf(err: unknown): unknown {
  if (!(err instanceof Error)) return undefined
  const start = err.message.indexOf("{")
  if (start < 0) return undefined
  try {
    return (JSON.parse(err.message.slice(start)) as { detail?: unknown }).detail
  } catch {
    return undefined
  }
}

function codeOf(detail: unknown): string | null {
  const code = (detail as { code?: unknown } | null)?.code
  return typeof code === "string" ? code : null
}

/** FastAPI's validation error for a message over the limit. */
function isTooLong(detail: unknown): boolean {
  return Array.isArray(detail) && detail.some((item) =>
    item?.type === "string_too_long" && Array.isArray(item.loc) && item.loc.includes("message"))
}

export function chatErrorMessage(err: unknown): string {
  const status = statusOf(err)
  const detail = detailOf(err)

  switch (codeOf(detail)) {
    case "ai_off": return "The AI assistant is turned off right now."
    case "busy": return "The assistant is busy with another task. Try again in a moment."
    case "unreachable": return "I can't reach the assistant right now. Make sure it is running, then try again."
    case "timeout": return TIMEOUT_MESSAGE
  }
  if (status === 503) return "I can't reach the assistant right now. Make sure it is running, then try again."
  if (status === 504) return TIMEOUT_MESSAGE
  if (status === 422 && isTooLong(detail)) {
    return `That message is too long. Messages can be up to ${MAX_CHAT_MESSAGE_CHARS} characters.`
  }
  return GENERIC_CHAT_ERROR
}

/** Whether sending the same message again could work. Not for an AI that is
 *  switched off, a message that is too long, or any other refused request:
 *  the player has to change something first. */
export function isRetryableChatError(err: unknown): boolean {
  if (codeOf(detailOf(err)) === "ai_off") return false
  return statusOf(err) !== 422
}
