"use client"

import Image from "next/image"
import { useState } from "react"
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
  Joystick,
} from "lucide-react"
import { Progress } from "@/components/ui/progress"
import { Button } from "@/components/ui/button"
import { getDiscoverExplanation, giveFeedback, addToWishlist, removeFromWishlist, setWishlistPlatform } from "@/lib/api"
import { cn, formatHltb, scoreToPercent, genreColors, displayIgdbRating, formatDaysAgo, daysSince } from "@/lib/utils"
import { ADDABLE_PLATFORM_CONFIG } from "@/lib/platforms"
import { dedupedSubscriptionBadges } from "@/lib/subscriptions"
import type { DiscoverItem as DiscoverItemType } from "@/types"
import { SimpleMarkdown } from "@/components/SimpleMarkdown"
import { toast } from "sonner"
import { GameDetailModal } from "@/components/GameDetailModal"
import { InfoTooltip } from "@/components/InfoTooltip"
import { useRecommendationActions } from "@/lib/hooks/useRecommendationActions"
import type { RecommendationFeedback } from "@/types"
import { useViewportTracking, logRecommendationInteracted } from "@/lib/tracking"

interface DiscoverCardProps {
  item: DiscoverItemType
  index?: number
  isInWishlist?: boolean
  /** Wishlist-only rows have no discover scores — hide taste/strength UI instead of showing 0% */
  hideTasteMetrics?: boolean
  /** Wishlist-tab-only: renders the intended-platform selector. */
  showPlatformPicker?: boolean
  initialFeedback?: RecommendationFeedback
  onWishlistChange?: () => void
  onFeedbackChange?: (gameId: number, feedback: RecommendationFeedback | null) => void
  onDismiss?: (gameId: number) => void
}


export function DiscoverCard({
  item,
  index = 0,
  isInWishlist = false,
  hideTasteMetrics = false,
  showPlatformPicker = false,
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
  // Prefer IGDB's widescreen artwork over header_image for this card's
  // landscape (h-24 w-40) cover slot. header_image is a real banner only
  // for a Steam-matched game — for a catalog-only game (the common case for
  // a brand-new, not-yet-Steam-matched release) it's IGDB's own *portrait*
  // box art, which object-cover crops/squishes badly into a landscape box.
  // igdb_artwork_url exists specifically for this (see its own doc comment
  // on the Game model) but was previously only wired into the detail modal.
  const headerImage = game?.igdb_artwork_url ?? item.header_image ?? game?.header_image
  const steamAppid = item.steam_appid ?? game?.steam_appid ?? null
  const igdbId = game?.igdb_id ?? null
  const igdbRating = displayIgdbRating(game)
  const subscriptionBadges = dedupedSubscriptionBadges(item.subscription_sources)
  // Only ever populated for games ingested via the new-releases lane — every
  // other discover item has a null first_release_date, so this label shows
  // up exactly where it's informative and nowhere else. A relative label
  // ("Released 12 days ago") reads better here than a "New" badge would on
  // a lane where every card is new by construction.
  const releasedLabel = game?.first_release_date
    ? `Released ${formatDaysAgo(daysSince(game.first_release_date))}`
    : null
  
  // Like / dislike / wishlist — shared with RecommendationCard
  const {
    liked, disliked, wishlisted, loading: feedbackLoading,
    handleLike, handleDislike, handleWishlist,
  } = useRecommendationActions({
    gameId: item.game_id,
    index,
    initialFeedback,
    initialWishlisted: isInWishlist,
    onFeedbackChange,
    onWishlistChange,
    onDismiss,
  })

  // Game details modal
  const [showDetailsModal, setShowDetailsModal] = useState(false)

  const deliveredId = item.delivered_id ?? null
  const { elementRef } = useViewportTracking(deliveredId)

  function openDetails() {
    if (deliveredId) logRecommendationInteracted(deliveredId, "click")
    setShowDetailsModal(true)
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
      const data = await getDiscoverExplanation(item.game_id, forceRefresh)
      setExplanation(data.explanation)
    } catch {
      setExplanation("Unable to generate explanation right now.")
    } finally {
      setLoadingExplanation(false)
    }
  }
  
  
  

  async function handleWishlistToggle() {
    if (!onWishlistChange) return
    try {
      if (isInWishlist) {
        await removeFromWishlist(item.game_id)
      } else {
        await addToWishlist(item.game_id)
        if (deliveredId) logRecommendationInteracted(deliveredId, "save")
      }
      onWishlistChange()
    } catch {
      // Error feedback could be added (e.g. toast)
    }
  }

  function handleWishlistClick() {
    if (!wishlisted && deliveredId) logRecommendationInteracted(deliveredId, "save")
    handleWishlist()
  }

  async function handlePlatformChange(platform: string) {
    try {
      await setWishlistPlatform(item.game_id, platform || null)
      onWishlistChange?.()
    } catch {
      toast.error("Couldn't update platform")
    }
  }

  return (
    <motion.div
      ref={elementRef}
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
            {/* min-w-0: lets `truncate` on the h3 actually truncate (see RecommendationCard). */}
            <div className="min-w-0 flex-1">
              <h3 className="font-medium text-text-primary truncate" title={displayName}>
                {displayName}
              </h3>
              {game?.developer && (
                <p className="text-xs text-text-muted">{game.developer}</p>
              )}
              {releasedLabel && (
                <p className="text-xs text-green-400/80">{releasedLabel}</p>
              )}
            </div>
            <div className="flex max-w-[55%] shrink-0 flex-wrap items-center justify-end gap-1.5">
              {/* Included with a subscription — why this is recommendable at all, not just how good a fit it is */}
              {subscriptionBadges.map((config) => (
                <span
                  key={config.value}
                  title={`Included with ${config.label}`}
                  className={cn(
                    "rounded-md border px-1.5 py-0.5 text-2xs font-medium",
                    config.badgeClass
                  )}
                >
                  {config.short}
                </span>
              ))}
              {/* Diversity Badge */}
              {item.diversity_badge && (
                <div
                  className={cn(
                    "flex items-center gap-1 rounded-md px-1.5 py-0.5 text-2xs font-medium",
                    item.diversity_badge === "Familiar" && "bg-info-500/80 text-white",
                    item.diversity_badge === "New territory" && "bg-purple-500/80 text-white",
                    item.diversity_badge === "Hidden gem" && "bg-warning-500/80 text-white",
                    item.diversity_badge === "Insufficient data" && "bg-bg-elevated/90 text-text-secondary"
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
                  className="text-text-muted hover:text-text-primary transition-colors"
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
                  className="h-8 w-8 text-text-muted hover:text-danger-400"
                  onClick={handleWishlistToggle}
                  aria-label={isInWishlist ? "Remove from wishlist" : "Add to wishlist"}
                >
                  <Heart
                    className={cn("h-4 w-4", isInWishlist && "fill-danger-500 text-danger-500")}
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

          {/* Intended platform — wishlist tab only */}
          {showPlatformPicker && (
            <div className="flex items-center gap-2 text-xs">
              <Joystick className="h-3.5 w-3.5 text-text-muted shrink-0" />
              <span className="text-text-muted">Play on</span>
              <select
                value={item.intended_platform ?? ""}
                onChange={(e) => handlePlatformChange(e.target.value)}
                aria-label="Intended platform"
                className="rounded border border-bg-border bg-bg-elevated px-1.5 py-0.5 text-xs text-text-primary focus:outline-none focus:ring-1 focus:ring-purple-500"
              >
                <option value="">Not set</option>
                {ADDABLE_PLATFORM_CONFIG.map((p) => (
                  <option key={p.value} value={p.value}>{p.label}</option>
                ))}
              </select>
            </div>
          )}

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
                  <p className="mt-2 text-warning-400/90 text-2xs border-t border-bg-border pt-1.5">
                    <strong>Note:</strong> Using content-based ranking. The learned ranker will be available once you&apos;ve played more games and provided feedback.
                  </p>
                )}
              </InfoTooltip>
              <Progress value={matchPct} color="purple" className="flex-1 max-w-[80px]" aria-label={`Taste fit: ${matchPct}%`} />
              <span className="font-medium text-purple-300">{matchPct}%</span>
              {(item.using_learned_ranker === false || item.using_learned_ranker === null) && (
                <span className="ml-1 text-2xs uppercase tracking-wider text-warning-400/70 font-medium" title="Using content-based fallback">
                  Basic
                </span>
              )}
            </div>
          )}

          {/* Strength — informational only, deliberately smaller than Taste
              fit above and with no progress bar: it plays no part in why
              this card is ranked where it is. */}
          {!hideTasteMetrics && item.strength_score !== null && item.strength_score !== undefined && (
            <div className="flex items-center gap-1 text-2xs text-text-muted">
              <Star className="h-3 w-3 text-warning-400/70 shrink-0" />
              <span>Strength {Math.round(item.strength_score)}%</span>
              <InfoTooltip>
                <p className="font-medium text-warning-400 mb-1">Strength Score</p>
                <p className="italic text-text-muted mb-2">&quot;How good is this game generally?&quot;</p>
                <p className="mb-2">
                  An <strong>uncalibrated</strong> quality estimate — rating, review sentiment, how well its length
                  fits your play habits, and how well it matches your stated preferences.{" "}
                  <strong>It does not affect ranking or order</strong> — Taste fit does.
                </p>
                {item.strength_factors && Object.keys(item.strength_factors).length > 0 && (
                  <>
                    <p className="text-2xs text-text-muted mb-1">Contributing factors:</p>
                    <ul className="text-2xs space-y-0.5">
                      {Object.entries(item.strength_factors).map(([factor, value]) => (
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
          {((game?.hltb_main ?? game?.hltb_extra ?? game?.hltb_completionist) != null || igdbRating != null) && (
            <div className="flex items-center gap-3 text-xs flex-wrap">
              {game?.hltb_main != null && game.hltb_main > 0 && (
                <span className="flex items-center gap-1 text-text-muted" title="Main story (HowLongToBeat)">
                  <BookOpen className="h-3 w-3 text-info-400/80" />
                  <span className="text-text-muted text-2xs uppercase tracking-wide">Story</span>
                  <span>{formatHltb(game.hltb_main)}</span>
                </span>
              )}
              {game?.hltb_extra != null && game.hltb_extra > 0 && (
                <span className="flex items-center gap-1 text-text-muted" title="Main + extras (HowLongToBeat)">
                  <Map className="h-3 w-3 text-teal-400/80" />
                  <span className="text-text-muted text-2xs uppercase tracking-wide">Extra</span>
                  <span>{formatHltb(game.hltb_extra)}</span>
                </span>
              )}
              {game?.hltb_completionist != null && game.hltb_completionist > 0 && (
                <span className="flex items-center gap-1 text-text-muted" title="100% / completionist (HowLongToBeat)">
                  <Trophy className="h-3 w-3 text-warning-400/80" />
                  <span className="text-text-muted text-2xs uppercase tracking-wide">100%</span>
                  <span>{formatHltb(game.hltb_completionist)}</span>
                </span>
              )}
              {igdbRating != null && (
                <span className="flex items-center gap-1 text-text-muted ml-auto">
                  <Star className="h-3 w-3 text-warning-500/70" />
                  <span>{Math.round(igdbRating.value)}</span>
                  <InfoTooltip>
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
                ? "bg-danger-500 text-white"
                : "bg-bg-elevated border border-bg-border text-text-secondary hover:border-danger-500/50 hover:text-danger-400"
            )}
            title="Dislike this recommendation"
          >
            <ThumbsDown className={cn("h-3.5 w-3.5", disliked && "fill-current")} />
            Dislike
          </button>
          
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
                  const feedback = await giveFeedback(item.game_id, "dismiss")
                  onFeedbackChange?.(item.game_id, feedback)
                  onDismiss(item.game_id)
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
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => loadExplanation(true)}
                    className="text-xs text-text-muted hover:text-purple-400 transition-colors flex items-center gap-1"
                  >
                    <RefreshCw className="h-2.5 w-2.5" />
                    Regenerate
                  </button>
                  <button
                    onClick={openDetails}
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
          open={showDetailsModal}
          onOpenChange={setShowDetailsModal}
        />
      )}
    </motion.div>
  )
}
