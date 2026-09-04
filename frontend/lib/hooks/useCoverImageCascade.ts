"use client"

import { useState } from "react"

/**
 * Cascades live through an ordered list of cover-image candidates on a
 * real load failure — Steam's deterministic portrait-cover URL genuinely
 * 404s for an unreleased game (the asset isn't generated until closer to
 * release), so a caller can't just pick the first non-null candidate once
 * and render it; it has to be able to retry the next one when the browser
 * actually fails to load the current pick.
 *
 * Shared by every cover-image box in the app (CoverThumb.tsx's fixed-width
 * consumers, and Feedback History's full-width poster tiles) so the
 * fallback-on-error behavior can't drift between the two box shapes.
 */
export function useCoverImageCascade(srcs: (string | null | undefined)[]) {
  const candidates = srcs.filter((s): s is string => !!s)
  const [failedCount, setFailedCount] = useState(0)
  const src = candidates[failedCount]
  const onError = () => setFailedCount((n) => n + 1)
  return { src, onError }
}
