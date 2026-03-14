"use client"

import { useState, useEffect } from "react"
import { ThumbsUp, ThumbsDown, Save } from "lucide-react"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import { createReview, updateReview, getReviewForGame } from "@/lib/api"
import type { UserReview } from "@/lib/api"

interface ReviewFormProps {
  steamId: string
  gameId: number
  gameName: string
  onSuccess?: () => void
  onCancel?: () => void
}

export function ReviewForm({ steamId, gameId, gameName, onSuccess, onCancel }: ReviewFormProps) {
  const [reviewText, setReviewText] = useState("")
  const [rating, setRating] = useState<number | null>(null)
  const [wouldRecommend, setWouldRecommend] = useState<boolean | null>(null)
  const [loading, setLoading] = useState(false)
  const [existingReview, setExistingReview] = useState<UserReview | null>(null)
  const [loadingExisting, setLoadingExisting] = useState(true)

  useEffect(() => {
    async function loadExistingReview() {
      try {
        const review = await getReviewForGame(steamId, gameId)
        setExistingReview(review)
        setReviewText(review.review_text)
        setRating(review.rating)
        setWouldRecommend(review.would_recommend)
      } catch {
        // No existing review, that's fine
      } finally {
        setLoadingExisting(false)
      }
    }
    
    loadExistingReview()
  }, [steamId, gameId])

  async function handleSubmit() {
    if (!reviewText.trim()) {
      alert("Please write a review")
      return
    }

    setLoading(true)
    try {
      const data = {
        game_id: gameId,
        review_text: reviewText,
        rating: rating || undefined,
        would_recommend: wouldRecommend === null ? undefined : wouldRecommend,
      }

      if (existingReview) {
        await updateReview(steamId, gameId, data)
      } else {
        await createReview(steamId, data)
      }

      if (onSuccess) onSuccess()
    } catch (error) {
      console.error("Failed to save review:", error)
      alert("Failed to save review. Please try again.")
    } finally {
      setLoading(false)
    }
  }

  if (loadingExisting) {
    return (
      <div className="p-6 bg-bg-elevated border border-bg-border rounded-lg">
        <p className="text-text-secondary">Loading...</p>
      </div>
    )
  }

  return (
    <div className="p-6 bg-bg-elevated border border-bg-border rounded-lg space-y-6">
      <div>
        <h3 className="text-lg font-semibold text-text-primary mb-1">
          {existingReview ? "Edit" : "Write"} Review for {gameName}
        </h3>
        <p className="text-sm text-text-secondary">
          Share your thoughts to help improve recommendations
        </p>
      </div>

      {/* Rating */}
      <div className="space-y-2">
        <label className="block text-sm font-medium text-text-primary">
          Rating (1-10)
        </label>
        <div className="flex gap-2">
          {Array.from({ length: 10 }, (_, i) => i + 1).map(val => (
            <button
              key={val}
              type="button"
              onClick={() => setRating(val)}
              className={cn(
                "w-10 h-10 rounded-lg border transition-all text-sm font-medium",
                rating === val
                  ? "border-purple-500 bg-purple-500 text-white"
                  : "border-bg-border bg-bg-base hover:border-purple-500/50 text-text-secondary"
              )}
            >
              {val}
            </button>
          ))}
        </div>
      </div>

      {/* Would Recommend */}
      <div className="space-y-2">
        <label className="block text-sm font-medium text-text-primary">
          Would you recommend this game?
        </label>
        <div className="flex gap-3">
          <button
            type="button"
            onClick={() => setWouldRecommend(true)}
            className={cn(
              "flex items-center gap-2 px-4 py-2 rounded-lg border transition-all",
              wouldRecommend === true
                ? "border-green-500 bg-green-500/10 text-green-400"
                : "border-bg-border bg-bg-base hover:border-green-500/50 text-text-secondary"
            )}
          >
            <ThumbsUp className="h-4 w-4" />
            Yes
          </button>
          <button
            type="button"
            onClick={() => setWouldRecommend(false)}
            className={cn(
              "flex items-center gap-2 px-4 py-2 rounded-lg border transition-all",
              wouldRecommend === false
                ? "border-red-500 bg-red-500/10 text-red-400"
                : "border-bg-border bg-bg-base hover:border-red-500/50 text-text-secondary"
            )}
          >
            <ThumbsDown className="h-4 w-4" />
            No
          </button>
        </div>
      </div>

      {/* Review Text */}
      <div className="space-y-2">
        <label className="block text-sm font-medium text-text-primary">
          Your Review
        </label>
        <textarea
          value={reviewText}
          onChange={(e) => setReviewText(e.target.value)}
          placeholder="What did you think of this game? What stood out? Would you recommend it to others?"
          className="w-full h-32 px-4 py-3 bg-bg-base border border-bg-border rounded-lg text-text-primary placeholder:text-text-muted focus:outline-none focus:ring-2 focus:ring-purple-500 resize-none"
          maxLength={2000}
        />
        <p className="text-xs text-text-muted">
          {reviewText.length}/2000 characters
        </p>
      </div>

      {/* Actions */}
      <div className="flex items-center justify-end gap-3">
        {onCancel && (
          <Button
            variant="ghost"
            onClick={onCancel}
            disabled={loading}
          >
            Cancel
          </Button>
        )}
        <Button
          onClick={handleSubmit}
          disabled={loading || !reviewText.trim()}
          className="gap-2 bg-purple-600 hover:bg-purple-700"
        >
          <Save className="h-4 w-4" />
          {loading ? "Saving..." : existingReview ? "Update Review" : "Save Review"}
        </Button>
      </div>
    </div>
  )
}
