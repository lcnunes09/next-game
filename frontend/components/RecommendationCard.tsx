"use client"

import Image from "next/image"
import { useState } from "react"
import { motion } from "framer-motion"
import { Sparkles, ChevronDown, BookOpen, Map, Trophy, Star, ExternalLink, RefreshCw, Target, Compass, Gem, HelpCircle, ThumbsUp, ThumbsDown, Heart, MoreHorizontal, X } from "lucide-react"
import { Progress } from "@/components/ui/progress"
import { cn, formatHltb, scoreToPercent, genreColors, displayIgdbRating } from "@/lib/utils"
import type { Recommendation } from "@/types"
import { getExplanation, giveFeedback } from "@/lib/api"
import { SimpleMarkdown } from "@/components/SimpleMarkdown"
import { toast } from "sonner"
import { GameDetailModal } from "@/components/GameDetailModal"
import { InfoTooltip } from "@/components/InfoTooltip"
import { useRecommendationActions } from "@/lib/hooks/useRecommendationActions"
import type { RecommendationFeedback } from "@/types"
import { platformConfig } from "@/lib/platforms"
import { dedupedSubscriptionBadges } from "@/lib/subscriptions"
import { useViewportTracking, logRecommendationInteracted } from "@/lib/tracking"

/** First N cards match GameCard-style eager loading / LCP behaviour. */
const PRIORITY_IMAGE_COUNT = 3

interface RecommendationCardProps {
  rec: Recommendation
  index?: number
  initialFeedback?: RecommendationFeedback
  onFeedbackChange?: (gameId: number, feedback: RecommendationFeedback | null) => void
  fromLibrary?: boolean // If true, hide wishlist button (user already owns the game)
  onDismiss?: (gameId: number) => void // Callback to remove card from UI
}


export function RecommendationCard({ rec, index = 0, initialFeedback, onFeedbackChange, fromLibrary = false, onDismiss }: RecommendationCardProps) {
  const [expanded, setExpanded] = useState(false)
  const [explanation, setExplanation] = useState(rec.explanation_text ?? "")
  const [loadingExplanation, setLoadingExplanation] = useState(false)
  
  // Feedback state - initialized from prop
  // Like / dislike / wishlist — shared with DiscoverCard
  const {
    liked, disliked, wishlisted, loading: feedbackLoading,
    handleLike, handleDislike, handleWishlist,
  } = useRecommendationActions({
    gameId: rec.game_id,
    index,
    recommendationId: rec.id,
    initialFeedback,
    onFeedbackChange,
    onDismiss,
  })

  // Game details modal
  const [showDetailsModal, setShowDetailsModal] = useState(false)
  const game = rec.game
  const igdbRating = displayIgdbRating(game)
  const matchPct = scoreToPercent(rec.score)
  const imagePriority = index < PRIORITY_IMAGE_COUNT
  const steamAppid = rec.steam_appid ?? game?.steam_appid ?? null
  const ownedPlatforms = rec.platforms ?? []
  const subscriptionBadges = dedupedSubscriptionBadges(rec.subscription_sources)

  const deliveredId = rec.delivered_id ?? null
  const { elementRef } = useViewportTracking(deliveredId)

  function openDetails() {
    if (deliveredId) logRecommendationInteracted(deliveredId, "click")
    setShowDetailsModal(true)
  }

  function handleWishlistClick() {
    if (!wishlisted && deliveredId) logRecommendationInteracted(deliveredId, "save")
    handleWishlist()
  }

  async function loadExplanation(forceRefresh = false) {
    if (explanation && !forceRefresh) {
      setExpanded((v) => !v)
      return
    }
    setExpanded(true)
    setLoadingExplanation(true)
    if (forceRefresh) setExplanation("")
    try {
      const data = await getExplanation(rec.game_id, forceRefresh)
      setExplanation(data.explanation)
    } catch {
      setExplanation("Unable to generate explanation right now.")
    } finally {
      setLoadingExplanation(false)
    }
  }
  
  
  

  return (
    <motion.div
      ref={elementRef}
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
            {/* min-w-0: a flex child defaults to min-width:auto, so `truncate`
                on the h3 never engaged and long titles pushed the card past
                the viewport (confirmed live at 390px: 827px document width). */}
            <div className="min-w-0 flex-1">
              <h3 className="font-medium text-text-primary truncate">
                {rec.name ?? game?.name ?? `Game ${rec.game_id}`}
              </h3>
              {game?.developer && (
                <p className="text-xs text-text-muted">{game.developer}</p>
              )}
            </div>
            <div className="flex max-w-[55%] shrink-0 flex-wrap items-center justify-end gap-1.5">
              {/* Owned platforms — every linked platform this game is in your library on */}
              {ownedPlatforms.map((platform) => {
                const config = platformConfig(platform)
                if (!config) return null
                return (
                  <span
                    key={platform}
                    title={`In your ${config.label} library`}
                    className={cn("rounded-md border px-1.5 py-0.5 text-2xs font-medium", config.badgeClass)}
                  >
                    {config.short}
                  </span>
                )
              })}
              {/* Also available via a subscription — informational, the game is already owned */}
              {subscriptionBadges.map((config) => (
                <span
                  key={config.value}
                  title={`Also included with ${config.label}`}
                  className={cn("rounded-md border px-1.5 py-0.5 text-2xs font-medium", config.badgeClass)}
                >
                  {config.short}
                </span>
              ))}
              {/* Diversity Badge */}
              {rec.diversity_badge && (
                <div
                  className={cn(
                    "flex items-center gap-1 rounded-md px-1.5 py-0.5 text-2xs font-medium",
                    rec.diversity_badge === "Familiar" && "bg-info-500/80 text-white",
                    rec.diversity_badge === "New territory" && "bg-purple-500/80 text-white",
                    rec.diversity_badge === "Hidden gem" && "bg-warning-500/80 text-white",
                    rec.diversity_badge === "Insufficient data" && "bg-bg-elevated/90 text-text-secondary"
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
              {steamAppid != null && (
                <a
                  href={`https://store.steampowered.com/app/${steamAppid}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label={`View ${rec.name ?? "game"} on Steam`}
                  className="shrink-0 text-text-muted hover:text-purple-400 transition-colors"
                  onClick={(e) => e.stopPropagation()}
                >
                  <ExternalLink className="h-4 w-4" />
                </a>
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
                <p className="mt-2 text-warning-400/90 text-2xs border-t border-bg-border pt-1.5">
                  <strong>Note:</strong> Using content-based ranking. The learned ranker will be available once you&apos;ve played more games and provided feedback.
                </p>
              )}
            </InfoTooltip>
            <Progress value={matchPct} color="purple" className="flex-1 max-w-[80px]" aria-label={`Taste fit: ${matchPct}%`} />
            <span className="font-medium text-purple-300">{matchPct}%</span>
            {(rec.using_learned_ranker === false || rec.using_learned_ranker === null) && (
              <span className="ml-1 text-2xs uppercase tracking-wider text-warning-400/70 font-medium" title="Using content-based fallback">
                Basic
              </span>
            )}
          </div>

          {/* Strength — informational only, deliberately smaller than Taste
              fit above and with no progress bar: it plays no part in why
              this card is ranked where it is, and looking as prominent as
              Taste fit made the two read as conflicting rather than
              complementary. */}
          {rec.strength_score !== null && rec.strength_score !== undefined && (
            <div className="flex items-center gap-1 text-2xs text-text-muted">
              <Star className="h-3 w-3 text-warning-400/70 shrink-0" />
              <span>Strength {Math.round(rec.strength_score)}%</span>
              <InfoTooltip ariaLabel="About strength score">
                <p className="font-medium text-warning-400 mb-1">Strength Score</p>
                <p className="italic text-text-muted mb-2">&quot;How good is this game generally?&quot;</p>
                <p className="mb-2">
                  An <strong>uncalibrated</strong> quality estimate — rating, review sentiment, how well its length
                  fits your play habits, and how well it matches your stated preferences.{" "}
                  <strong>It does not affect ranking or order</strong> — Taste fit does.
                </p>
                {rec.strength_factors && Object.keys(rec.strength_factors).length > 0 && (
                  <>
                    <p className="text-2xs text-text-muted mb-1">Contributing factors:</p>
                    <ul className="text-2xs space-y-0.5">
                      {Object.entries(rec.strength_factors).map(([factor, value]) => (
                        <li key={factor} className="flex justify-between gap-2">
                          <span className="text-text-muted">{factor}:</span>
                          <span className={cn(
                            "font-medium",
                            value.startsWith("+") && "text-green-400",
                            value.startsWith("-") && "text-danger-400",
                            !value.startsWith("+") && !value.startsWith("-") && "text-text-primary"
                          )}>{value}</span>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
              </InfoTooltip>
            </div>
          )}

          {/* HLTB + IGDB row */}
          <div className="flex items-center gap-3 text-xs flex-wrap">
            {game?.hltb_main ? (
              <span className="flex items-center gap-1 text-text-muted" title="Main story (HowLongToBeat)">
                <BookOpen className="h-3 w-3 text-info-400/80" />
                <span className="text-text-muted text-2xs uppercase tracking-wide">Story</span>
                <span>{formatHltb(game.hltb_main)}</span>
              </span>
            ) : null}
            {game?.hltb_extra ? (
              <span className="flex items-center gap-1 text-text-muted" title="Main + extras (HowLongToBeat)">
                <Map className="h-3 w-3 text-teal-400/80" />
                <span className="text-text-muted text-2xs uppercase tracking-wide">Extra</span>
                <span>{formatHltb(game.hltb_extra)}</span>
              </span>
            ) : null}
            {game?.hltb_completionist ? (
              <span className="flex items-center gap-1 text-text-muted" title="100% / completionist (HowLongToBeat)">
                <Trophy className="h-3 w-3 text-warning-400/80" />
                <span className="text-text-muted text-2xs uppercase tracking-wide">100%</span>
                <span>{formatHltb(game.hltb_completionist)}</span>
              </span>
            ) : null}
            {igdbRating ? (
              <span className="flex items-center gap-1 text-text-muted ml-auto">
                <Star className="h-3 w-3 text-warning-500/70" />
                <span>{Math.round(igdbRating.value)}</span>
                <InfoTooltip ariaLabel={igdbRating.isCritic ? "About IGDB critic score" : "About IGDB community score"}>
                  <p className="font-medium text-text-primary mb-1">
                    {igdbRating.isCritic ? "IGDB Critic Score" : "IGDB Community Score"}
                  </p>
                  <p>
                    {igdbRating.isCritic
                      ? "Score out of 100 from IGDB (Internet Game Database), aggregated from external critic reviews — this title doesn't have enough IGDB user votes yet for a community score."
                      : "Score out of 100 from IGDB (Internet Game Database), based on community ratings."}{" "}
                    70+ is generally well-received; 85+ is considered excellent.
                  </p>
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
                ? "bg-danger-500 text-white"
                : "bg-bg-elevated border border-bg-border text-text-secondary hover:border-danger-500/50 hover:text-danger-400"
            )}
            title="Dislike this recommendation"
          >
            <ThumbsDown className={cn("h-3.5 w-3.5", disliked && "fill-current")} />
            Dislike
          </button>
          
          {!fromLibrary && (
            <button
              onClick={handleWishlistClick}
              disabled={feedbackLoading}
              className={cn(
                "flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all",
                wishlisted
                  ? "bg-wishlist-500 text-white shadow-wishlist-glow"
                  : "bg-bg-elevated border border-bg-border text-text-secondary hover:border-wishlist-500/50 hover:text-wishlist-400"
              )}
              title="Add to wishlist"
            >
              <Heart className={cn("h-3.5 w-3.5", wishlisted && "fill-current")} />
              Wishlist
            </button>
          )}

          <button
            onClick={openDetails}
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
                  const feedback = await giveFeedback(rec.game_id, "dismiss", rec.id, index)
                  onFeedbackChange?.(rec.game_id, feedback)
                  onDismiss(rec.game_id)
                  toast.success("Recommendation dismissed")
                } catch (err) {
                  console.error("Failed to dismiss:", err)
                  toast.error("Failed to dismiss recommendation")
                }
              }}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all bg-bg-elevated border border-bg-border text-text-secondary hover:border-danger-500/50 hover:text-danger-400"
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
          open={showDetailsModal}
          onOpenChange={setShowDetailsModal}
        />
      )}
    </motion.div>
  )
}
