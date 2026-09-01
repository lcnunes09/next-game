"use client"

import { useEffect, useState } from "react"
import { toast } from "sonner"
import { giveFeedback, removeFeedback, addToWishlist, removeFromWishlist } from "@/lib/api"
import type { RecommendationFeedback } from "@/types"

interface UseRecommendationActionsOptions {
  gameId: number
  /** Position in the list — recorded alongside the feedback event. */
  index: number
  /** Persisted recommendations pass their row id; live discover rows have none. */
  recommendationId?: number
  initialFeedback?: RecommendationFeedback
  initialWishlisted?: boolean
  onFeedbackChange?: (gameId: number, feedback: RecommendationFeedback | null) => void
  onWishlistChange?: () => void
  /** Splices the card out of the parent's list — also fired on dislike, since the
   * backend now backfills a disliked slot the same way it backfills a dismissed one. */
  onDismiss?: (gameId: number) => void
}

/**
 * Like / dislike / wishlist behaviour for a single recommendation card, shared
 * by RecommendationCard and DiscoverCard.
 *
 * All three actions share one `loading` flag so only one can be in flight at a
 * time, and each is a toggle: firing it again undoes it.
 */
export function useRecommendationActions({
  gameId,
  index,
  recommendationId,
  initialFeedback,
  initialWishlisted = false,
  onFeedbackChange,
  onWishlistChange,
  onDismiss,
}: UseRecommendationActionsOptions) {
  const [liked, setLiked] = useState(initialFeedback?.feedback_type === "like")
  const [disliked, setDisliked] = useState(initialFeedback?.feedback_type === "dislike")
  const [wishlisted, setWishlisted] = useState(initialWishlisted)
  const [loading, setLoading] = useState(false)

  // Re-sync when the parent list refreshes its feedback map
  useEffect(() => {
    if (initialFeedback) {
      setLiked(initialFeedback.feedback_type === "like")
      setDisliked(initialFeedback.feedback_type === "dislike")
    } else {
      setLiked(false)
      setDisliked(false)
    }
  }, [initialFeedback])

  useEffect(() => {
    setWishlisted(initialWishlisted)
  }, [initialWishlisted])

  async function handleLike() {
    if (loading) return
    setLoading(true)

    if (liked) {
      try {
        await removeFeedback(gameId)
        setLiked(false)
        toast.success("Like removed")
        onFeedbackChange?.(gameId, null)
      } catch (err) {
        console.error("Failed to remove like:", err)
        toast.error("Failed to remove like")
      }
    } else {
      try {
        const feedback = await giveFeedback(gameId, "like", recommendationId, index)
        setLiked(true)
        setDisliked(false)
        toast.success("Liked! We'll recommend more like this.", {
          action: {
            label: "Undo",
            onClick: async () => {
              await removeFeedback(gameId)
              setLiked(false)
              onFeedbackChange?.(gameId, null)
            },
          },
        })
        onFeedbackChange?.(gameId, feedback)
      } catch (err) {
        console.error("Failed to like:", err)
        toast.error("Failed to save feedback")
      }
    }

    setLoading(false)
  }

  async function handleDislike() {
    if (loading) return
    setLoading(true)

    if (disliked) {
      try {
        await removeFeedback(gameId)
        setDisliked(false)
        toast.success("Dislike removed")
        onFeedbackChange?.(gameId, null)
      } catch (err) {
        console.error("Failed to remove dislike:", err)
        toast.error("Failed to remove dislike")
      }
    } else {
      try {
        const feedback = await giveFeedback(gameId, "dislike", recommendationId, index)
        setDisliked(true)
        setLiked(false)
        toast.success("Disliked. We'll recommend less like this.", {
          action: {
            label: "Undo",
            onClick: async () => {
              await removeFeedback(gameId)
              setDisliked(false)
              onFeedbackChange?.(gameId, null)
            },
          },
        })
        onFeedbackChange?.(gameId, feedback)
        // Same "don't show me this again" removal dismiss already does —
        // the backend has already backfilled this slot with a fresh pick.
        onDismiss?.(gameId)
      } catch (err) {
        console.error("Failed to dislike:", err)
        toast.error("Failed to save feedback")
      }
    }

    setLoading(false)
  }

  async function handleWishlist() {
    if (loading) return
    setLoading(true)

    if (wishlisted) {
      try {
        await removeFromWishlist(gameId)
        setWishlisted(false)
        toast.success("Removed from wishlist")
        onWishlistChange?.()
      } catch (err) {
        console.error("Failed to remove from wishlist:", err)
        toast.error("Failed to update wishlist")
      }
    } else {
      try {
        await addToWishlist(gameId)
        setWishlisted(true)
        toast.success("Added to wishlist")
        onWishlistChange?.()
      } catch (err) {
        console.error("Failed to add to wishlist:", err)
        toast.error("Failed to update wishlist")
      }
    }

    setLoading(false)
  }

  return {
    liked,
    disliked,
    wishlisted,
    /** True while any of the three actions is in flight. */
    loading,
    handleLike,
    handleDislike,
    handleWishlist,
  }
}
