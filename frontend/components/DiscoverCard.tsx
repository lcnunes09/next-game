"use client"

import Image from "next/image"
import { useState, useRef, useEffect } from "react"
import { motion } from "framer-motion"
import {
  Sparkles,
  ChevronDown,
  BookOpen,
  Map,
  Trophy,
  Star,
  ExternalLink,
  RefreshCw,
  Info,
  Heart,
  Gamepad2,
  Target,
  Compass,
  Gem,
  HelpCircle,
  ThumbsUp,
  ThumbsDown,
  MoreHorizontal,
  X,
} from "lucide-react"
import { Progress } from "@/components/ui/progress"
import { Button } from "@/components/ui/button"
import { addToWishlist, removeFromWishlist, getDiscoverExplanation, giveFeedback, removeFeedback } from "@/lib/api"
import { cn, formatHltb, scoreToPercent, genreColors } from "@/lib/utils"
import type { DiscoverItem as DiscoverItemType } from "@/types"
import { SimpleMarkdown } from "@/components/SimpleMarkdown"
import { toast } from "sonner"
import { GameDetailModal } from "@/components/GameDetailModal"
import type { RecommendationFeedback } from "@/types"

interface DiscoverCardProps {
  item: DiscoverItemType
  steamId: string
  index?: number
  isInWishlist?: boolean
  /** Wishlist-only rows have no discover scores — hide taste/strength UI instead of showing 0% */
  hideTasteMetrics?: boolean
  initialFeedback?: RecommendationFeedback
  onWishlistChange?: () => void
  onFeedbackChange?: (gameId: number, feedback: RecommendationFeedback | null) => void
  onDismiss?: (gameId: number) => void
}

function InfoTooltip({ children }: { children: React.ReactNode }) {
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
        aria-label="More information"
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

export function DiscoverCard({
  item,
  steamId,
  index = 0,
  isInWishlist = false,
  hideTasteMetrics = false,
  initialFeedback,
  onWishlistChange,
  onFeedbackChange,
  onDismiss,
}: DiscoverCardProps) {
  const [expanded, setExpanded] = useState(false)
  const [explanation, setExplanation] = useState("")
  const [loadingExplanation, setLoadingExplanation] = useState(false)

  const game = item.game
  const matchPct = scoreToPercent(item.score)
  const displayName = item.name ?? game?.name ?? `Game ${item.game_id}`
  const headerImage = item.header_image ?? game?.header_image
  const steamAppid = item.steam_appid ?? game?.steam_appid ?? null
  const igdbId = game?.igdb_id ?? null
  
  // Feedback state - initialized from prop
  const [liked, setLiked] = useState(initialFeedback?.feedback_type === "like")
  const [disliked, setDisliked] = useState(initialFeedback?.feedback_type === "dislike")
  const [wishlisted, setWishlisted] = useState(isInWishlist)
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
  
  // Sync wishlist state with prop
  useEffect(() => {
    setWishlisted(isInWishlist)
  }, [isInWishlist])
  
  async function loadExplanation(forceRefresh = false) {
    if (explanation && !forceRefresh) {
      setExpanded((v) => !v)
      return
    }
    setExpanded(true)
    setLoadingExplanation(true)
    if (forceRefresh) setExplanation("")
    try {
      const data = await getDiscoverExplanation(steamId, item.game_id, forceRefresh)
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
      try {
        await removeFeedback(steamId, item.game_id)
        setLiked(false)
        toast.success("Like removed")
        onFeedbackChange?.(item.game_id, null)
      } catch (err) {
        console.error("Failed to remove like:", err)
        toast.error("Failed to remove like")
      }
    } else {
      try {
        const feedback = await giveFeedback(steamId, item.game_id, "like", undefined, index)
        setLiked(true)
        setDisliked(false)
        toast.success("Liked! We'll recommend more like this.", {
          action: {
            label: "Undo",
            onClick: async () => {
              await removeFeedback(steamId, item.game_id)
              setLiked(false)
              onFeedbackChange?.(item.game_id, null)
            }
          }
        })
        onFeedbackChange?.(item.game_id, feedback)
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
      try {
        await removeFeedback(steamId, item.game_id)
        setDisliked(false)
        toast.success("Dislike removed")
        onFeedbackChange?.(item.game_id, null)
      } catch (err) {
        console.error("Failed to remove dislike:", err)
        toast.error("Failed to remove dislike")
      }
    } else {
      try {
        const feedback = await giveFeedback(steamId, item.game_id, "dislike", undefined, index)
        setDisliked(true)
        setLiked(false)
        toast.success("Disliked. We'll recommend less like this.", {
          action: {
            label: "Undo",
            onClick: async () => {
              await removeFeedback(steamId, item.game_id)
              setDisliked(false)
              onFeedbackChange?.(item.game_id, null)
            }
          }
        })
        onFeedbackChange?.(item.game_id, feedback)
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
      try {
        await removeFromWishlist(steamId, item.game_id)
        setWishlisted(false)
        toast.success("Removed from wishlist")
        onWishlistChange?.()
      } catch (err) {
        console.error("Failed to remove from wishlist:", err)
        toast.error("Failed to update wishlist")
      }
    } else {
      try {
        await addToWishlist(steamId, item.game_id)
        setWishlisted(true)
        toast.success("Added to wishlist")
        onWishlistChange?.()
      } catch (err) {
        console.error("Failed to add to wishlist:", err)
        toast.error("Failed to update wishlist")
      }
    }
    
    setFeedbackLoading(false)
  }

  async function handleWishlistToggle() {
    if (!onWishlistChange) return
    try {
      if (isInWishlist) {
        await removeFromWishlist(steamId, item.game_id)
      } else {
        await addToWishlist(steamId, item.game_id)
      }
      onWishlistChange()
    } catch {
      // Error feedback could be added (e.g. toast)
    }
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: index * 0.05, duration: 0.3 }}
      className={cn(
        "rounded-xl border border-bg-border bg-bg-card",
        "transition-all duration-300 hover:border-purple-600/30"
      )}
    >
      <div className="flex gap-4 p-4">
        {/* Cover */}
        <div className="relative h-24 w-40 shrink-0 overflow-hidden rounded-lg bg-bg-elevated">
          {headerImage ? (
            <Image
              src={headerImage}
              alt={displayName}
              fill
              className="object-cover"
              unoptimized
              priority={index !== undefined && index < 6}
            />
          ) : (
            <div className="absolute inset-0 flex items-center justify-center text-2xl">🎮</div>
          )}
        </div>

        {/* Info */}
        <div className="flex flex-1 flex-col gap-2 min-w-0">
          <div className="flex items-start justify-between gap-2">
            <div>
              <h3 className="font-medium text-text-primary truncate" title={displayName}>
                {displayName}
              </h3>
              {game?.developer && (
                <p className="text-xs text-text-muted">{game.developer}</p>
              )}
            </div>
            <div className="flex items-center gap-2 shrink-0">
              {/* Diversity Badge */}
              {item.diversity_badge && (
                <div
                  className={cn(
                    "flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[10px] font-medium",
                    item.diversity_badge === "Familiar" && "bg-blue-500/80 text-white",
                    item.diversity_badge === "New territory" && "bg-purple-500/80 text-white",
                    item.diversity_badge === "Hidden gem" && "bg-amber-500/80 text-white",
                    item.diversity_badge === "Insufficient data" && "bg-gray-500/80 text-white"
                  )}
                  title={
                    item.diversity_badge === "Insufficient data"
                      ? "Not enough metadata to calculate similarity. Add genres, themes, or Steam tags."
                      : item.diversity_badge === "Familiar"
                      ? "Familiar — High semantic similarity to your taste profile"
                      : item.diversity_badge === "New territory"
                      ? "New territory — Balances familiarity with exploration"
                      : "Hidden gem — A serendipitous discovery outside your usual genres"
                  }
                >
                  {item.diversity_badge === "Familiar" && <Target className="h-3 w-3" />}
                  {item.diversity_badge === "New territory" && <Compass className="h-3 w-3" />}
                  {item.diversity_badge === "Hidden gem" && <Gem className="h-3 w-3" />}
                  {item.diversity_badge === "Insufficient data" && <HelpCircle className="h-3 w-3" />}
                  {item.diversity_score !== null && item.diversity_badge !== "Insufficient data" && (
                    <span className="font-bold">{(item.diversity_score * 100).toFixed(0)}%</span>
                  )}
                </div>
              )}
              {/* Platform / store links: Steam, IGDB (no "Not on Steam" text) */}
              {steamAppid != null && (
                <a
                  href={`https://store.steampowered.com/app/${steamAppid}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label={`View ${displayName} on Steam`}
                  className="text-text-muted hover:text-[#c7d5e0] transition-colors"
                  title="Steam"
                  onClick={(e) => e.stopPropagation()}
                >
                  <ExternalLink className="h-4 w-4" />
                </a>
              )}
              {igdbId != null && (
                <a
                  href={`https://www.igdb.com/games/${(game?.name ?? "").toLowerCase().replace(/\s+/g, "-").replace(/[^a-z0-9-]/g, "") || igdbId}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label={`View ${displayName} on IGDB`}
                  className="text-text-muted hover:text-purple-400 transition-colors"
                  title="IGDB"
                  onClick={(e) => e.stopPropagation()}
                >
                  <Gamepad2 className="h-4 w-4" />
                </a>
              )}
              {onWishlistChange && (
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-8 w-8 text-text-muted hover:text-red-400"
                  onClick={handleWishlistToggle}
                  aria-label={isInWishlist ? "Remove from wishlist" : "Add to wishlist"}
                >
                  <Heart
                    className={cn("h-4 w-4", isInWishlist && "fill-red-500 text-red-500")}
                  />
                </Button>
              )}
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

          {/* Taste fit row (catalog discover — not a guarantee) */}
          {!hideTasteMetrics && (
            <div className="flex items-center gap-1.5 text-xs">
              <Sparkles className="h-3 w-3 text-purple-400 shrink-0" />
              <span className="text-text-muted">Taste fit</span>
              <InfoTooltip aria-label="About taste fit score">
                <p className="font-medium text-purple-400 mb-1">Taste fit</p>
                <p className="italic text-text-muted mb-2">&quot;How close is this to games I actually play?&quot;</p>
                <p>
                  Ranks this catalog title against your taste from your library, using genres, themes, and play style —
                  not a promise you&apos;ll love it. Higher % means it&apos;s more like games you&apos;ve put time into.
                </p>
                {(item.using_learned_ranker === false || item.using_learned_ranker === null) && (
                  <p className="mt-2 text-amber-400/90 text-[10px] border-t border-bg-border pt-1.5">
                    <strong>Note:</strong> Using content-based ranking. The learned ranker will be available once you&apos;ve played more games and provided feedback.
                  </p>
                )}
              </InfoTooltip>
              <Progress value={matchPct} color="purple" className="flex-1 max-w-[80px]" aria-label={`Taste fit: ${matchPct}%`} />
              <span className="font-medium text-purple-300">{matchPct}%</span>
              {(item.using_learned_ranker === false || item.using_learned_ranker === null) && (
                <span className="ml-1 text-[9px] uppercase tracking-wider text-amber-400/70 font-medium" title="Using content-based fallback">
                  Basic
                </span>
              )}
            </div>
          )}

          {/* Strength row */}
          {!hideTasteMetrics && item.strength_score !== null && item.strength_score !== undefined && (
            <div className="flex items-center gap-1.5 text-xs">
              <Star className="h-3 w-3 text-amber-400 shrink-0" />
              <span className="text-text-muted">Strength</span>
              <InfoTooltip>
                <p className="font-medium text-amber-400 mb-1">Strength Score</p>
                <p className="italic text-text-muted mb-2">&quot;How confident are we this is good?&quot;</p>
                <p className="mb-2">This is an <strong>uncalibrated</strong> score showing how confident the system is about this recommendation based on multiple factors.</p>
                {item.strength_factors && Object.keys(item.strength_factors).length > 0 && (
                  <>
                    <p className="text-[10px] text-text-muted mb-1">Contributing factors:</p>
                    <ul className="text-[10px] space-y-0.5">
                      {Object.entries(item.strength_factors).map(([factor, value]) => (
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
              <Progress value={item.strength_score} color="amber" className="flex-1 max-w-[80px]" aria-label={`Strength: ${Math.round(item.strength_score)}%`} />
              <span className="font-medium text-amber-300">{Math.round(item.strength_score)}%</span>
            </div>
          )}

          {/* HLTB + IGDB row */}
          {((game?.hltb_main ?? game?.hltb_extra ?? game?.hltb_completionist) != null || game?.igdb_rating != null) && (
            <div className="flex items-center gap-3 text-xs flex-wrap">
              {game?.hltb_main != null && game.hltb_main > 0 && (
                <span className="flex items-center gap-1 text-text-muted" title="Main story (HowLongToBeat)">
                  <BookOpen className="h-3 w-3 text-blue-400/80" />
                  <span className="text-text-muted text-[10px] uppercase tracking-wide">Story</span>
                  <span>{formatHltb(game.hltb_main)}</span>
                </span>
              )}
              {game?.hltb_extra != null && game.hltb_extra > 0 && (
                <span className="flex items-center gap-1 text-text-muted" title="Main + extras (HowLongToBeat)">
                  <Map className="h-3 w-3 text-teal-400/80" />
                  <span className="text-text-muted text-[10px] uppercase tracking-wide">Extra</span>
                  <span>{formatHltb(game.hltb_extra)}</span>
                </span>
              )}
              {game?.hltb_completionist != null && game.hltb_completionist > 0 && (
                <span className="flex items-center gap-1 text-text-muted" title="100% / completionist (HowLongToBeat)">
                  <Trophy className="h-3 w-3 text-amber-400/80" />
                  <span className="text-text-muted text-[10px] uppercase tracking-wide">100%</span>
                  <span>{formatHltb(game.hltb_completionist)}</span>
                </span>
              )}
              {game?.igdb_rating != null && (
                <span className="flex items-center gap-1 text-text-muted ml-auto">
                  <Star className="h-3 w-3 text-yellow-500/70" />
                  <span>{Math.round(game.igdb_rating)}</span>
                  <InfoTooltip>
                    <p className="font-medium text-text-primary mb-1">IGDB Community Score</p>
                    <p>Score out of 100 from IGDB (Internet Game Database), based on community ratings. 70+ is generally well-received; 85+ is considered excellent.</p>
                  </InfoTooltip>
                </span>
              )}
            </div>
          )}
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
                  const feedback = await giveFeedback(steamId, item.game_id, "dismiss")
                  onFeedbackChange?.(item.game_id, feedback)
                  onDismiss(item.game_id)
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
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => loadExplanation(true)}
                    className="text-xs text-text-muted hover:text-purple-400 transition-colors flex items-center gap-1"
                  >
                    <RefreshCw className="h-2.5 w-2.5" />
                    Regenerate
                  </button>
                  <button
                    onClick={() => setShowDetailsModal(true)}
                    className="text-xs text-text-muted hover:text-purple-400 transition-colors flex items-center gap-1"
                  >
                    <MoreHorizontal className="h-2.5 w-2.5" />
                    More Details
                  </button>
                </div>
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
