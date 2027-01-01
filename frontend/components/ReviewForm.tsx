"use client"

import { useState, useEffect, useRef, useCallback } from "react"
import { ThumbsUp, ThumbsDown, Check, Loader2, Sparkles, Lightbulb, ChevronDown, ChevronUp } from "lucide-react"
import { cn } from "@/lib/utils"
import { createReview, updateReview, getReviewForGame, improveReviewText } from "@/lib/api"
import { useAiEnabled } from "@/lib/hooks/useAiEnabled"

const REVIEW_TIPS = [
  "What specifically stood out — story, combat, pacing, art, or music?",
  "How does it compare to other games you've played?",
  "Who (or what mood) would this game actually suit?",
  "Anything that almost made you stop playing?",
]

interface ReviewFormProps {
  gameId: number
  gameName: string
  onHasReviewChange?: (hasReview: boolean) => void
}

//: How long to wait after the user stops typing before saving — long
// enough not to fire on every keystroke, short enough that "did it save?"
// never becomes a real question.
const AUTOSAVE_DELAY_MS = 1200

type SaveState = "idle" | "saving" | "saved" | "error"

export function ReviewForm({ gameId, gameName, onHasReviewChange }: ReviewFormProps) {
  const [reviewText, setReviewText] = useState("")
  const [wouldRecommend, setWouldRecommend] = useState<boolean | null>(null)
  const [loadingExisting, setLoadingExisting] = useState(true)
  const [saveState, setSaveState] = useState<SaveState>("idle")
  const [tipsOpen, setTipsOpen] = useState(true)
  const [improving, setImproving] = useState(false)
  const [suggestion, setSuggestion] = useState<string | null>(null)
  const [improveError, setImproveError] = useState<string | null>(null)
  // The writing check needs the AI; hide it while the AI is turned off.
  const aiEnabled = useAiEnabled()

  // review_text is required by the API — would_recommend alone (typed
  // before any text exists) has nothing to attach to yet, so it just sits
  // in state until text is written; save() below is a no-op until then.
  const hasExistingReviewRef = useRef(false)
  const lastSavedRef = useRef<{ reviewText: string; wouldRecommend: boolean | null }>({
    reviewText: "", wouldRecommend: null,
  })
  // Mirrors state for the unmount-flush effect, which must read the very
  // latest values without re-running (and re-arming a fresh timer) on
  // every keystroke the way including them in its own deps would.
  const latestRef = useRef({ reviewText: "", wouldRecommend: null as boolean | null })
  useEffect(() => {
    latestRef.current = { reviewText, wouldRecommend }
  }, [reviewText, wouldRecommend])

  useEffect(() => {
    // GameDetailModal is one persistent instance reused across different
    // games (no `key` prop), so this component doesn't remount when the
    // game changes — without resetting here, switching to a game with no
    // review left the *previous* game's text on screen and its "has a
    // review" flag set, sending an update (404) instead of a create.
    let cancelled = false
    setLoadingExisting(true)
    setReviewText("")
    setWouldRecommend(null)
    setSuggestion(null)
    setImproveError(null)
    hasExistingReviewRef.current = false
    lastSavedRef.current = { reviewText: "", wouldRecommend: null }

    async function loadExistingReview() {
      try {
        const review = await getReviewForGame(gameId)
        if (cancelled) return // a slower fetch for a game the user has since left
        setReviewText(review.review_text)
        setWouldRecommend(review.would_recommend)
        hasExistingReviewRef.current = true
        lastSavedRef.current = { reviewText: review.review_text, wouldRecommend: review.would_recommend }
        onHasReviewChange?.(true)
      } catch {
        // No existing review, that's fine — starts in create mode.
        if (!cancelled) onHasReviewChange?.(false)
      } finally {
        if (!cancelled) setLoadingExisting(false)
      }
    }
    loadExistingReview()
    return () => {
      cancelled = true
    }
  }, [gameId, onHasReviewChange])

  const save = useCallback(async (text: string, recommend: boolean | null) => {
    if (!text.trim()) return
    if (text === lastSavedRef.current.reviewText && recommend === lastSavedRef.current.wouldRecommend) return

    setSaveState("saving")
    const data = {
      game_id: gameId,
      review_text: text,
      would_recommend: recommend === null ? undefined : recommend,
    }
    try {
      if (hasExistingReviewRef.current) {
        await updateReview(gameId, data)
      } else {
        await createReview(data)
        hasExistingReviewRef.current = true
        onHasReviewChange?.(true)
      }
      lastSavedRef.current = { reviewText: text, wouldRecommend: recommend }
      setSaveState("saved")
    } catch (error) {
      console.error("Failed to save review:", error)
      setSaveState("error")
    }
  }, [gameId, onHasReviewChange])

  // Debounced auto-save while typing.
  useEffect(() => {
    if (loadingExisting) return
    const timer = setTimeout(() => save(reviewText, wouldRecommend), AUTOSAVE_DELAY_MS)
    return () => clearTimeout(timer)
  }, [reviewText, wouldRecommend, loadingExisting, save])

  // Flush any not-yet-debounced change when the form leaves the tree —
  // closing the card (Radix unmounts DialogContent's children) or
  // navigating away must not silently drop the last few keystrokes.
  useEffect(() => {
    return () => {
      const { reviewText: text, wouldRecommend: recommend } = latestRef.current
      if (!text.trim()) return
      if (text === lastSavedRef.current.reviewText && recommend === lastSavedRef.current.wouldRecommend) return
      const data = {
        game_id: gameId,
        review_text: text,
        would_recommend: recommend === null ? undefined : recommend,
      }
      // Fire-and-forget — nothing left to show an error in once the form
      // has left the tree, but the request (and its rejection, if the
      // retry fails too) must still be handled, not left unhandled.
      const flush = hasExistingReviewRef.current ? updateReview(gameId, data) : createReview(data)
      flush.catch((error) => console.error("Failed to save review on close:", error))
    }
    // Runs once, on unmount only — deliberately not re-run per keystroke.
  }, [gameId])

  function handleWouldRecommend(value: boolean) {
    setWouldRecommend(value)
    // A toggle click is a discrete, deliberate action — save it right
    // away rather than waiting out the typing debounce above.
    save(reviewText, value)
  }

  async function handleImprove() {
    if (!reviewText.trim() || improving) return
    setImproving(true)
    setImproveError(null)
    try {
      const { improved_text } = await improveReviewText(reviewText)
      setSuggestion(improved_text)
    } catch (error) {
      console.error("Failed to improve review:", error)
      setImproveError("Couldn't check your review right now.")
    } finally {
      setImproving(false)
    }
  }

  function acceptSuggestion() {
    if (!suggestion) return
    setReviewText(suggestion)
    // A deliberate accept, same as a would-recommend click — save right
    // away rather than waiting out the typing debounce.
    save(suggestion, wouldRecommend)
    setSuggestion(null)
  }

  function dismissSuggestion() {
    setSuggestion(null)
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
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="text-lg font-semibold text-text-primary mb-1">
            Review for {gameName}
          </h3>
          <p className="text-sm text-text-secondary">
            Share your thoughts to help improve recommendations
          </p>
        </div>
        <div className="flex items-center gap-1.5 pt-1 text-xs text-text-muted shrink-0" aria-live="polite">
          {saveState === "saving" && (
            <>
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Saving…
            </>
          )}
          {saveState === "saved" && (
            <>
              <Check className="h-3.5 w-3.5 text-green-400" />
              Saved
            </>
          )}
          {saveState === "error" && <span className="text-danger-400">Failed to save</span>}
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
            onClick={() => handleWouldRecommend(true)}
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
            onClick={() => handleWouldRecommend(false)}
            className={cn(
              "flex items-center gap-2 px-4 py-2 rounded-lg border transition-all",
              wouldRecommend === false
                ? "border-danger-500 bg-danger-500/10 text-danger-400"
                : "border-bg-border bg-bg-base hover:border-danger-500/50 text-text-secondary"
            )}
          >
            <ThumbsDown className="h-4 w-4" />
            No
          </button>
        </div>
      </div>

      {/* Review Text */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <label className="block text-sm font-medium text-text-primary">
            Your Review
          </label>
          <button
            type="button"
            onClick={() => setTipsOpen((open) => !open)}
            className="flex items-center gap-1 text-xs text-text-muted hover:text-text-secondary"
          >
            <Lightbulb className="h-3.5 w-3.5" />
            Tips
            {tipsOpen ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
          </button>
        </div>

        {tipsOpen && (
          <ul className="rounded-lg border border-bg-border bg-bg-base px-4 py-3 space-y-1.5 text-xs text-text-secondary">
            {REVIEW_TIPS.map((tip) => (
              <li key={tip} className="flex gap-2">
                <span className="text-purple-400">•</span>
                {tip}
              </li>
            ))}
          </ul>
        )}

        <textarea
          value={reviewText}
          onChange={(e) => setReviewText(e.target.value)}
          placeholder="What did you think of this game? What stood out? Would you recommend it to others?"
          className="w-full h-32 px-4 py-3 bg-bg-base border border-bg-border rounded-lg text-text-primary placeholder:text-text-muted focus:outline-none focus:ring-2 focus:ring-purple-500 resize-none"
          maxLength={2000}
        />

        <div className="flex items-center justify-between gap-3">
          <p className="text-xs text-text-muted">
            {reviewText.length}/2000 characters
          </p>
          {aiEnabled !== false && (
          <button
            type="button"
            onClick={handleImprove}
            disabled={!reviewText.trim() || improving}
            className="flex items-center gap-1.5 text-xs font-medium text-purple-400 hover:text-purple-300 disabled:opacity-40 disabled:hover:text-purple-400"
          >
            {improving ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Sparkles className="h-3.5 w-3.5" />
            )}
            {improving ? "Checking…" : "Check my writing"}
          </button>
          )}
        </div>
        {improveError && <p className="text-xs text-danger-400">{improveError}</p>}

        {suggestion && (
          <div className="rounded-lg border border-purple-500/30 bg-purple-500/5 p-4 space-y-3">
            <div className="flex items-center gap-1.5 text-xs font-medium text-purple-400">
              <Sparkles className="h-3.5 w-3.5" />
              Suggested rewrite
            </div>
            <p className="text-sm text-text-primary whitespace-pre-wrap">{suggestion}</p>
            <div className="flex gap-3">
              <button
                type="button"
                onClick={acceptSuggestion}
                className="text-xs font-medium text-purple-400 hover:text-purple-300"
              >
                Use this
              </button>
              <button
                type="button"
                onClick={dismissSuggestion}
                className="text-xs font-medium text-text-muted hover:text-text-secondary"
              >
                Dismiss
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
