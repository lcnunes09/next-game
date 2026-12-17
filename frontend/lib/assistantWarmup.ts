import { warmAssistant } from "@/lib/api"

/**
 * The chat model unloads after a few idle minutes (specs/model-lifecycle.md,
 * Phase 2). Pages call the function below when the user is about to use the
 * assistant (chat opens, mood search gets focus), so the 15-60 s load
 * overlaps their typing instead of their wait for an answer.
 *
 * Throttled so focusing a box repeatedly sends at most one request per
 * window, and fire-and-forget: a failed warm-up only means the real request
 * pays the load, so it must never surface as an error on the page.
 */
export function createWarmupThrottle(
  send: () => Promise<unknown>,
  intervalMs: number,
  now: () => number = Date.now
): () => void {
  let lastSentAt: number | null = null
  // Takes no arguments on purpose: it is passed straight to onFocus, and the
  // event must not leak into send().
  return () => {
    const t = now()
    if (lastSentAt !== null && t - lastSentAt < intervalMs) return
    lastSentAt = t
    send().catch(() => {})
  }
}

/** Shared by every page, so chat and mood search share one window. */
export const warmAssistantSoon = createWarmupThrottle(warmAssistant, 60_000)
