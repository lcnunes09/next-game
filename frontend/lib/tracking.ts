/**
 * Recommendation tracking utilities (Phase 0A).
 * 
 * Logs Viewed and Interacted events to backend for recommendation system learning.
 */

import React from "react"
import { apiFetch } from "./api"

/**
 * Log that a recommendation card entered the viewport for ≥500ms.
 * Idempotent: backend only logs once per delivered_id.
 */
export async function logRecommendationViewed(
  steamId: string,
  deliveredId: number
): Promise<void> {
  try {
    await apiFetch(`/recommendations/${steamId}/tracking/viewed`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ delivered_id: deliveredId }),
    })
  } catch (error) {
    console.warn("Failed to log RecommendationViewed:", error)
  }
}

/**
 * Log user interaction with a recommendation card.
 * Interaction types: "click", "dismiss", "save".
 */
export async function logRecommendationInteracted(
  steamId: string,
  deliveredId: number,
  interactionType: "click" | "dismiss" | "save"
): Promise<void> {
  try {
    await apiFetch(`/recommendations/${steamId}/tracking/interacted`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        delivered_id: deliveredId,
        interaction_type: interactionType,
      }),
    })
  } catch (error) {
    console.warn("Failed to log RecommendationInteracted:", error)
  }
}

/**
 * Hook for tracking viewport visibility with 500ms threshold.
 * Returns a ref to attach to the element and a boolean indicating if it's been viewed.
 * 
 * @istanbul ignore next - Complex IntersectionObserver integration tested in E2E
 */
export function useViewportTracking(
  steamId: string,
  deliveredId: number | null,
  onViewed?: () => void
) {
  const [hasBeenViewed, setHasBeenViewed] = React.useState(false)
  const elementRef = React.useRef<HTMLDivElement>(null)
  const timeoutRef = React.useRef<NodeJS.Timeout | null>(null)

  React.useEffect(() => {
    if (!deliveredId || hasBeenViewed) return

    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            // Start 500ms timer
            timeoutRef.current = setTimeout(() => {
              setHasBeenViewed(true)
              logRecommendationViewed(steamId, deliveredId)
              if (onViewed) onViewed()
            }, 500)
          } else {
            // Clear timer if element leaves viewport before 500ms
            if (timeoutRef.current) {
              clearTimeout(timeoutRef.current)
              timeoutRef.current = null
            }
          }
        })
      },
      { threshold: 0.5 } // 50% of element must be visible
    )

    if (elementRef.current) {
      observer.observe(elementRef.current)
    }

    return () => {
      if (timeoutRef.current) clearTimeout(timeoutRef.current)
      observer.disconnect()
    }
  }, [steamId, deliveredId, hasBeenViewed, onViewed])

  return { elementRef, hasBeenViewed }
}
