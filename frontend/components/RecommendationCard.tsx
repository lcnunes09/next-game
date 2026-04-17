"use client"

import Image from "next/image"
import { useState, useRef, useEffect } from "react"
import { motion } from "framer-motion"
import { Sparkles, ChevronDown, BookOpen, Map, Trophy, Star, ExternalLink, RefreshCw, Info, Target, Compass, Gem, HelpCircle, ThumbsUp, ThumbsDown, Heart, MoreHorizontal, X } from "lucide-react"
import { Progress } from "@/components/ui/progress"
import { cn, formatHltb, scoreToPercent, genreColors } from "@/lib/utils"
import type { Recommendation } from "@/types"
import { getExplanation, giveFeedback, removeFeedback, addToWishlist, removeFromWishlist } from "@/lib/api"
import { SimpleMarkdown } from "@/components/SimpleMarkdown"
import { toast } from "sonner"
import { GameDetailModal } from "@/components/GameDetailModal"
import type { RecommendationFeedback } from "@/types"

/** First N cards match GameCard-style eager loading / LCP behaviour. */
const PRIORITY_IMAGE_COUNT = 3

interface RecommendationCardProps {
  rec: Recommendation
  steamId: string
  index?: number
  initialFeedback?: RecommendationFeedback
  onFeedbackChange?: (gameId: number, feedback: RecommendationFeedback | null) => void
  fromLibrary?: boolean // If true, hide wishlist button (user already owns the game)
  onDismiss?: (gameId: number) => void // Callback to remove card from UI
}

function InfoTooltip({
  children,
  ariaLabel = "More information",
}: {
  children: React.ReactNode
  ariaLabel?: string
}) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    function close(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener("mousedown", close)
    return () => document.removeEventListener("mousedown", close)
  }, [open])

  return (
    <div className="relative inline-flex" ref={ref}>
      <button
        type="button"
        aria-label={ariaLabel}
        onClick={() => setOpen((v) => !v)}
        className="text-text-muted hover:text-purple-400 transition-colors"
      >
        <Info className="h-3 w-3" />
      </button>
      {open && (
        <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-2 w-56 rounded-lg border border-bg-border bg-bg-elevated p-2.5 text-xs text-text-secondary shadow-xl z-200">
          {children}
          <div className="absolute top-full left-1/2 -translate-x-1/2 -mt-px border-4 border-transparent border-t-bg-border" />
        </div>
      )}
    </div>
  )
}

export function RecommendationCard({ rec, steamId, index = 0, initialFeedback, onFeedbackChange, fromLibrary = false, onDismiss }: RecommendationCardProps) {
  const [expanded, setExpanded] = useState(false)
  const [explanation, setExplanation] = useState(rec.explanation_text ?? "")
  const [loadingExplanation, setLoadingExplanation] = useState(false)
  
  // Feedback state - initialized from prop
  const [liked, setLiked] = useState(initialFeedback?.feedback_type === "like")
  const [disliked, setDisliked] = useState(initialFeedback?.feedback_type === "dislike")
  const [wishlisted, setWishlisted] = useState(false)
  const [feedbackLoading, setFeedbackLoading] = useState(false)
  
  // Game details modal
  const [showDetailsModal, setShowDetailsModal] = useState(false)
  
  // Update state when initialFeedback prop changes
  useEffect(() => {
    if (initialFeedback) {
      setLiked(initialFeedback.feedback_type === "like")
      setDisliked(initialFeedback.feedback_type === "dislike")
    } else {
      setLiked(false)
      setDisliked(false)
    }
  }, [initialFeedback])
  const game = rec.game
  const matchPct = scoreToPercent(rec.score)
  const imagePriority = index < PRIORITY_IMAGE_COUNT

  async function loadExplanation(forceRefresh = false) {
    if (explanation && !forceRefresh) {
      setExpanded((v) => !v)
      return
    }
    setExpanded(true)
    setLoadingExplanation(true)
    if (forceRefresh) setExplanation("")
    try {
      const data = await getExplanation(steamId, rec.steam_appid, forceRefresh)
      setExplanation(data.explanation)
    } catch {
      setExplanation("Unable to generate explanation right now.")
    } finally {
      setLoadingExplanation(false)
    }
  }
  
  async function handleLike() {
    if (feedbackLoading) return
    setFeedbackLoading(true)
    
    if (liked) {
      // Remove like
      try {
        await removeFeedback(steamId, rec.game_id)
        setLiked(false)
        toast.success("Like removed")
        onFeedbackChange?.(rec.game_id, null)
      } catch (err) {
        console.error("Failed to remove like:", err)
        toast.error("Failed to remove like")
      }
    } else {
      // Add like
      try {
        const feedback = await giveFeedback(steamId, rec.game_id, "like", rec.id, index)
        setLiked(true)
        setDisliked(false) // Remove dislike if it was set
        toast.success("Liked! We'll recommend more like this.", {
          action: {
            label: "Undo",
            onClick: async () => {
              await removeFeedback(steamId, rec.game_id)
              setLiked(false)
              onFeedbackChange?.(rec.game_id, null)
            }
          }
        })
        onFeedbackChange?.(rec.game_id, feedback)
      } catch (err) {
        console.error("Failed to like:", err)
        toast.error("Failed to save feedback")
      }
    }
    
    setFeedbackLoading(false)
  }
  
  async function handleDislike() {
    if (feedbackLoading) return
    setFeedbackLoading(true)
    
    if (disliked) {
      // Remove dislike
      try {
        await removeFeedback(steamId, rec.game_id)
        setDisliked(false)
        toast.success("Dislike removed")
        onFeedbackChange?.(rec.game_id, null)
      } catch (err) {
        console.error("Failed to remove dislike:", err)
        toast.error("Failed to remove dislike")
      }
    } else {
      // Add dislike
      try {
        const feedback = await giveFeedback(steamId, rec.game_id, "dislike", rec.id, index)
        setDisliked(true)
        setLiked(false) // Remove like if it was set
        toast.success("Disliked. We'll recommend less like this.", {
          action: {
            label: "Undo",
            onClick: async () => {
              await removeFeedback(steamId, rec.game_id)
              setDisliked(false)
              onFeedbackChange?.(rec.game_id, null)
            }
          }
        })
        onFeedbackChange?.(rec.game_id, feedback)
      } catch (err) {
        console.error("Failed to dislike:", err)
        toast.error("Failed to save feedback")
      }
    }
    
    setFeedbackLoading(false)
  }
  
  async function handleWishlist() {
    if (feedbackLoading) return
    setFeedbackLoading(true)
    
    if (wishlisted) {
      // Remove from wishlist
      try {
        await removeFromWishlist(steamId, rec.game_id)
        setWishlisted(false)
        toast.success("Removed from wishlist")
      } catch (err) {
        console.error("Failed to remove from wishlist:", err)
        toast.error("Failed to update wishlist")
      }
    } else {
      // Add to wishlist
      try {
        await addToWishlist(steamId, rec.game_id)
        setWishlisted(true)
        toast.success("Added to wishlist")
      } catch (err) {
        console.error("Failed to add to wishlist:", err)
        toast.error("Failed to update wishlist")
      }
    }
    
    setFeedbackLoading(false)
  }

  return (
    <motion.div
      data-testid="recommendation-card"
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: index * 0.05, duration: 0.3 }}
      className={cn(
        "rounded-xl border border-bg-border bg-bg-card relative group",
        "transition-all duration-300 hover:border-purple-600/30",
        index === 0 && "border-purple-600/40 shadow-purple-glow"
      )}
    >
      <div className="flex gap-4 p-4">
        {/* Cover */}
        <div className="relative h-24 w-40 shrink-0 overflow-hidden rounded-lg bg-bg-elevated">
          {rec.header_image || game?.header_image ? (
            <Image
              src={(rec.header_image ?? game?.header_image)!}
              alt={rec.name ?? "Game"}
              fill
              sizes="160px"
              className="object-cover"
              unoptimized
              priority={imagePriority}
              loading={imagePriority ? undefined : "lazy"}
            />
          ) : (
            <div className="absolute inset-0 flex items-center justify-center text-2xl">🎮</div>
          )}
          {index < PRIORITY_IMAGE_COUNT && (
            <div className="absolute top-1 left-1 flex h-5 w-5 items-center justify-center rounded-full bg-purple-600 text-xs font-orbitron font-bold text-white">
              {index + 1}
            </div>
          )}
        </div>

        {/* Info */}
        <div className="flex flex-1 flex-col gap-2 min-w-0">
          <div className="flex items-start justify-between gap-2">
            <div>
              <h3 className="font-medium text-text-primary truncate">
                {rec.name ?? game?.name ?? `App ${rec.steam_appid}`}
              </h3>
              {game?.developer && (
                <p className="text-xs text-text-muted">{game.developer}</p>
              )}
            </div>
            <div className="flex items-center gap-2">
              {/* Diversity Badge */}
              {rec.diversity_badge && (
                <div
                  className={cn(
                    "flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[10px] font-medium",
                    rec.diversity_badge === "Familiar" && "bg-blue-500/80 text-white",
                    rec.diversity_badge === "New territory" && "bg-purple-500/80 text-white",
                    rec.diversity_badge === "Hidden gem" && "bg-amber-500/80 text-white",
                    rec.diversity_badge === "Insufficient data" && "bg-gray-500/80 text-white"
                  )}
                  title={
                    rec.diversity_badge === "Insufficient data"
                      ? "Not enough metadata to calculate similarity. Add genres, themes, or Steam tags."
                      : rec.diversity_badge === "Familiar"
                      ? "Familiar — High semantic similarity to your taste profile"
                      : rec.diversity_badge === "New territory"
                      ? "New territory — Balances familiarity with exploration"
                      : "Hidden gem — A serendipitous discovery outside your usual genres"
                  }
                >
                  {rec.diversity_badge === "Familiar" && <Target className="h-3 w-3" />}
                  {rec.diversity_badge === "New territory" && <Compass className="h-3 w-3" />}
                  {rec.diversity_badge === "Hidden gem" && <Gem className="h-3 w-3" />}
                  {rec.diversity_badge === "Insufficient data" && <HelpCircle className="h-3 w-3" />}
                  {rec.diversity_score !== null && rec.diversity_badge !== "Insufficient data" && (
                    <span className="font-bold">{(rec.diversity_score * 100).toFixed(0)}%</span>
                  )}
                </div>
              )}
              <a
                href={`https://store.steampowered.com/app/${rec.steam_appid}`}
                target="_blank"
                rel="noopener noreferrer"
                aria-label={`View ${rec.name ?? "game"} on Steam`}
                className="shrink-0 text-text-muted hover:text-purple-400 transition-colors"
                onClick={(e) => e.stopPropagation()}
              >
                <ExternalLink className="h-4 w-4" />
              </a>
            </div>
          </div>

          {/* Genres */}
          <div className="flex items-center gap-2 flex-wrap">
            {game?.genres && game.genres.length > 0 && (
              <div className="flex flex-wrap gap-1">
                {game.genres.slice(0, 3).map((g) => (
                  <span key={g} className={cn("rounded-full border px-2 py-0.5 text-xs", genreColors(g))}>
                    {g}
                  </span>
                ))}
              </div>
            )}
          </div>

          {/* Taste fit row (library backlog similarity — not a guarantee) */}
          <div className="flex items-center gap-1.5 text-xs">
            <Sparkles className="h-3 w-3 text-purple-400 shrink-0" />
            <span className="text-text-muted">Taste fit</span>
            <InfoTooltip ariaLabel="About taste fit score">
              <p className="font-medium text-purple-400 mb-1">Taste fit</p>
              <p className="italic text-text-muted mb-2">&quot;How close is this to games I actually play?&quot;</p>
              <p>
                Ranks this backlog title against your taste (from play history and settings), using genres, themes, and
                play style — not a promise you&apos;ll love it. Higher % means it&apos;s more like games you&apos;ve put
                time into.
              </p>
              {(rec.using_learned_ranker === false || rec.using_learned_ranker === null) && (
                <p className="mt-2 text-amber-400/90 text-[10px] border-t border-bg-border pt-1.5">
                  <strong>Note:</strong> Using content-based ranking. The learned ranker will be available once you&apos;ve played more games and provided feedback.
                </p>
              )}
            </InfoTooltip>
            <Progress value={matchPct} color="purple" className="flex-1 max-w-[80px]" aria-label={`Taste fit: ${matchPct}%`} />
            <span className="font-medium text-purple-300">{matchPct}%</span>
            {(rec.using_learned_ranker === false || rec.using_learned_ranker === null) && (
              <span className="ml-1 text-[9px] uppercase tracking-wider text-amber-400/70 font-medium" title="Using content-based fallback">
                Basic
              </span>
            )}
          </div>

          {/* Strength row */}
          {rec.strength_score !== null && rec.strength_score !== undefined && (
            <div className="flex items-center gap-1.5 text-xs">
              <Star className="h-3 w-3 text-amber-400 shrink-0" />
              <span className="text-text-muted">Strength</span>
              <InfoTooltip ariaLabel="About strength score">
                <p className="font-medium text-amber-400 mb-1">Strength Score</p>
                <p className="italic text-text-muted mb-2">&quot;How confident are we this is good?&quot;</p>
                <p className="mb-2">This is an <strong>uncalibrated</strong> score showing how confident the system is about this recommendation based on multiple factors.</p>
                {rec.strength_factors && Object.keys(rec.strength_factors).length > 0 && (
                  <>
                    <p className="text-[10px] text-text-muted mb-1">Contributing factors:</p>
                    <ul className="text-[10px] space-y-0.5">
                      {Object.entries(rec.strength_factors).map(([factor, value]) => (
                        <li key={factor} className="flex justify-between gap-2">
                          <span className="text-text-muted">{factor}:</span>
                          <span className={cn(
                            "font-medium",
                            value.startsWith("+") && "text-green-400",
                            value.startsWith("-") && "text-red-400",
                            !value.startsWith("+") && !value.startsWith("-") && "text-text-primary"
                          )}>{value}</span>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
                <p className="mt-2 text-amber-400/90 text-[10px] border-t border-bg-border pt-1.5">
                  <strong>Note:</strong> This will become a calibrated confidence score once the system learns from your play outcomes.
                </p>
              </InfoTooltip>
              <Progress value={rec.strength_score} color="amber" className="flex-1 max-w-[80px]" aria-label={`Strength: ${Math.round(rec.strength_score)}%`} />
              <span className="font-medium text-amber-300">{Math.round(rec.strength_score)}%</span>
            </div>
          )}

          {/* HLTB + IGDB row */}
          <div className="flex items-center gap-3 text-xs flex-wrap">
            {game?.hltb_main ? (
              <span className="flex items-center gap-1 text-text-muted" title="Main story (HowLongToBeat)">
                <BookOpen className="h-3 w-3 text-blue-400/80" />
                <span className="text-text-muted text-[10px] uppercase tracking-wide">Story</span>
                <span>{formatHltb(game.hltb_main)}</span>
              </span>
            ) : null}
            {game?.hltb_extra ? (
              <span className="flex items-center gap-1 text-text-muted" title="Main + extras (HowLongToBeat)">
                <Map className="h-3 w-3 text-teal-400/80" />
                <span className="text-text-muted text-[10px] uppercase tracking-wide">Extra</span>
                <span>{formatHltb(game.hltb_extra)}</span>
              </span>
            ) : null}
            {game?.hltb_completionist ? (
              <span className="flex items-center gap-1 text-text-muted" title="100% / completionist (HowLongToBeat)">
                <Trophy className="h-3 w-3 text-amber-400/80" />
                <span className="text-text-muted text-[10px] uppercase tracking-wide">100%</span>
                <span>{formatHltb(game.hltb_completionist)}</span>
              </span>
            ) : null}
            {game?.igdb_rating ? (
              <span className="flex items-center gap-1 text-text-muted ml-auto">
                <Star className="h-3 w-3 text-yellow-500/70" />
                <span>{Math.round(game.igdb_rating)}</span>
                <InfoTooltip ariaLabel="About IGDB community score">
                  <p className="font-medium text-text-primary mb-1">IGDB Community Score</p>
                  <p>Score out of 100 from IGDB (Internet Game Database), based on community ratings. 70+ is generally well-received; 85+ is considered excellent.</p>
                </InfoTooltip>
              </span>
            ) : null}
          </div>
        </div>
      </div>

      {/* Action buttons */}
      <div className="border-t border-bg-border px-4 py-3">
        <div className="flex items-center justify-center gap-2">
          <button
            onClick={handleLike}
            disabled={feedbackLoading}
            aria-pressed={liked}
            className={cn(
              "flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all",
              liked
                ? "bg-purple-500 text-white shadow-purple-glow"
                : "bg-bg-elevated border border-bg-border text-text-secondary hover:border-purple-500/50 hover:text-purple-400"
            )}
            title="Like this recommendation"
          >
            <ThumbsUp className={cn("h-3.5 w-3.5", liked && "fill-current")} />
            Like
          </button>
          
          <button
            onClick={handleDislike}
            disabled={feedbackLoading}
            aria-pressed={disliked}
            className={cn(
              "flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all",
              disliked
                ? "bg-red-500 text-white"
                : "bg-bg-elevated border border-bg-border text-text-secondary hover:border-red-500/50 hover:text-red-400"
            )}
            title="Dislike this recommendation"
          >
            <ThumbsDown className={cn("h-3.5 w-3.5", disliked && "fill-current")} />
            Dislike
          </button>
          
          {!fromLibrary && (
            <button
              onClick={handleWishlist}
              disabled={feedbackLoading}
              className={cn(
                "flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all",
                wishlisted
                  ? "bg-pink-500 text-white shadow-pink-glow"
                  : "bg-bg-elevated border border-bg-border text-text-secondary hover:border-pink-500/50 hover:text-pink-400"
              )}
              title="Add to wishlist"
            >
              <Heart className={cn("h-3.5 w-3.5", wishlisted && "fill-current")} />
              Wishlist
            </button>
          )}
          
          <button
            onClick={() => setShowDetailsModal(true)}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all bg-bg-elevated border border-bg-border text-text-secondary hover:border-purple-500/50 hover:text-purple-400"
            title="View game details"
          >
            <MoreHorizontal className="h-3.5 w-3.5" />
            More Details
          </button>
          
          {onDismiss && (
            <button
              onClick={async () => {
                try {
                  const feedback = await giveFeedback(steamId, rec.game_id, "dismiss", rec.id, index)
                  onFeedbackChange?.(rec.game_id, feedback)
                  onDismiss(rec.game_id)
                  toast.success("Recommendation dismissed")
                } catch (err) {
                  console.error("Failed to dismiss:", err)
                  toast.error("Failed to dismiss recommendation")
                }
              }}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all bg-bg-elevated border border-bg-border text-text-secondary hover:border-red-500/50 hover:text-red-400"
              title="Dismiss this recommendation"
            >
              <X className="h-3.5 w-3.5" />
              Dismiss
            </button>
          )}
        </div>
      </div>

      {/* Explanation toggle */}
      <div className="border-t border-bg-border">
        <button
          onClick={() => loadExplanation(false)}
          className="flex w-full items-center justify-between px-4 py-2 text-xs text-text-muted hover:text-text-secondary transition-colors"
        >
          <span className="flex items-center gap-1.5">
            <Sparkles className="h-3 w-3 text-purple-500" />
            {expanded ? "Hide AI insight" : "Why you'd like this"}
          </span>
          <ChevronDown className={cn("h-3.5 w-3.5 transition-transform", expanded && "rotate-180")} />
        </button>

        {expanded && (
          <div className="px-4 pb-4 space-y-2">
            {loadingExplanation ? (
              <div className="flex items-center gap-2 text-xs text-text-muted">
                <span className="inline-block h-3 w-3 rounded-full border-2 border-purple-500 border-t-transparent animate-spin" />
                Generating personalised insight…
              </div>
            ) : (
              <>
                <SimpleMarkdown text={explanation} />
                <button
                  onClick={() => loadExplanation(true)}
                  className="text-xs text-text-muted hover:text-purple-400 transition-colors flex items-center gap-1"
                >
                  <RefreshCw className="h-2.5 w-2.5" />
                  Regenerate
                </button>
              </>
            )}
          </div>
        )}
      </div>
      
      {/* Game Details Modal - only render when needed */}
      {game && showDetailsModal && (
        <GameDetailModal
          game={game}
          steamId={steamId}
          open={showDetailsModal}
          onOpenChange={setShowDetailsModal}
        />
      )}
    </motion.div>
  )
}
