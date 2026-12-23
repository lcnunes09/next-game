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

export const STOPPED_CHAT_MESSAGE = "You stopped this answer. Ask again whenever you like."

export const GENERIC_CHAT_ERROR =
  "I couldn't get an answer just now. Please try again in a moment."

function statusOf(err: unknown): number | null {
  const status = (err as { status?: unknown } | null)?.status
  return typeof status === "number" ? status : null
}

export function chatErrorMessage(err: unknown): string {
  const status = statusOf(err)
  const text = err instanceof Error ? err.message.toLowerCase() : ""

  if (status === 503) {
    if (text.includes("turned off")) return "The AI assistant is turned off right now."
    if (text.includes("busy")) return "The assistant is busy with another task. Try again in a moment."
    return "I can't reach the assistant right now. Make sure it is running, then try again."
  }
  if (status === 504) return "The assistant took too long to answer. Try again, or ask a shorter question."
  if (status === 422) {
    return `That message couldn't be sent. Messages can be up to ${MAX_CHAT_MESSAGE_CHARS} characters.`
  }
  return GENERIC_CHAT_ERROR
}
