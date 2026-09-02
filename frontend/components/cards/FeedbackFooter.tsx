"use client"

import { Heart, MoreHorizontal, ThumbsDown, ThumbsUp, X } from "lucide-react"
import { cn } from "@/lib/utils"

const BUTTON_BASE = "flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all"
const BUTTON_IDLE = "bg-bg-elevated border border-bg-border text-text-secondary"

/**
 * Like / Dislike / Wishlist / More Details / Dismiss — the action row shared
 * by Recommendation and Discover cards. `onWishlist` omitted hides the
 * Wishlist button entirely (a library-tab recommendation already owns the
 * game); `onDismiss` omitted hides Dismiss the same way.
 */
export function FeedbackFooter({
  liked,
  disliked,
  wishlisted,
  loading,
  onLike,
  onDislike,
  onWishlist,
  onMoreDetails,
  onDismiss,
}: {
  liked: boolean
  disliked: boolean
  wishlisted?: boolean
  loading: boolean
  onLike: () => void
  onDislike: () => void
  onWishlist?: () => void
  onMoreDetails: () => void
  onDismiss?: () => void
}) {
  return (
    <div className="border-t border-bg-border px-4 py-3">
      <div className="flex items-center justify-center gap-2">
        <button
          onClick={onLike}
          disabled={loading}
          aria-pressed={liked}
          className={cn(
            BUTTON_BASE,
            liked ? "bg-purple-500 text-white shadow-purple-glow" : cn(BUTTON_IDLE, "hover:border-purple-500/50 hover:text-purple-400")
          )}
          title="Like this recommendation"
        >
          <ThumbsUp className={cn("h-3.5 w-3.5", liked && "fill-current")} />
          Like
        </button>

        <button
          onClick={onDislike}
          disabled={loading}
          aria-pressed={disliked}
          className={cn(
            BUTTON_BASE,
            disliked ? "bg-danger-500 text-white" : cn(BUTTON_IDLE, "hover:border-danger-500/50 hover:text-danger-400")
          )}
          title="Dislike this recommendation"
        >
          <ThumbsDown className={cn("h-3.5 w-3.5", disliked && "fill-current")} />
          Dislike
        </button>

        {onWishlist && (
          <button
            onClick={onWishlist}
            disabled={loading}
            className={cn(
              BUTTON_BASE,
              wishlisted ? "bg-wishlist-500 text-white shadow-wishlist-glow" : cn(BUTTON_IDLE, "hover:border-wishlist-500/50 hover:text-wishlist-400")
            )}
            title="Add to wishlist"
          >
            <Heart className={cn("h-3.5 w-3.5", wishlisted && "fill-current")} />
            Wishlist
          </button>
        )}

        <button
          onClick={onMoreDetails}
          className={cn(BUTTON_BASE, BUTTON_IDLE, "hover:border-purple-500/50 hover:text-purple-400")}
          title="View game details"
        >
          <MoreHorizontal className="h-3.5 w-3.5" />
          More Details
        </button>

        {onDismiss && (
          <button
            onClick={onDismiss}
            className={cn(BUTTON_BASE, BUTTON_IDLE, "hover:border-danger-500/50 hover:text-danger-400")}
            title="Dismiss this recommendation"
          >
            <X className="h-3.5 w-3.5" />
            Dismiss
          </button>
        )}
      </div>
    </div>
  )
}
