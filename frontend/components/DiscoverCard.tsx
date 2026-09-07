"use client"

import { useState, memo } from "react"
import dynamic from "next/dynamic"
import { motion } from "framer-motion"
import {
  Sparkles,
  BookOpen,
  Map,
  Trophy,
  Star,
  ExternalLink,
  Heart,
  Gamepad2,
  Target,
  Compass,
  Gem,
  HelpCircle,
  MoreHorizontal,
  Joystick,
} from "lucide-react"
import { Progress } from "@/components/ui/progress"
import { Button } from "@/components/ui/button"
import { getDiscoverExplanation, giveFeedback, addToWishlist, removeFromWishlist, setWishlistPlatform } from "@/lib/api"
import { cn, formatHltb, scoreToPercent, genreColors, displayIgdbRating, formatDaysAgo, daysSince, isFutureDate, formatDaysUntil, daysUntil, coverThumbSrcs } from "@/lib/utils"
import { ADDABLE_PLATFORM_CONFIG } from "@/lib/platforms"
import { availabilityFamilies, familyMeta } from "@/lib/igdbPlatforms"
import { dedupedSubscriptionBadges } from "@/lib/subscriptions"
import type { DiscoverItem as DiscoverItemType } from "@/types"
import { toast } from "sonner"
import { InfoTooltip } from "@/components/InfoTooltip"
import { CoverThumb } from "@/components/cards/CoverThumb"
import { CardTitleRow } from "@/components/cards/CardTitleRow"
import { InsightToggle } from "@/components/cards/InsightToggle"
import { FeedbackFooter } from "@/components/cards/FeedbackFooter"
import { useRecommendationActions } from "@/lib/hooks/useRecommendationActions"
import type { RecommendationFeedback } from "@/types"
import { useViewportTracking, logRecommendationInteracted } from "@/lib/tracking"

// See RecommendationCard.tsx's identical comment — 1195 lines, code-split
// and only mounted once showDetailsModal is true below.
const GameDetailModal = dynamic(
  () => import("@/components/GameDetailModal").then((mod) => mod.GameDetailModal),
  { ssr: false }
)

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


function DiscoverCardImpl({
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
  const steamAppid = item.steam_appid ?? game?.steam_appid ?? null
  const coverSrcs = coverThumbSrcs(steamAppid, game, item.header_image)
  const igdbId = game?.igdb_id ?? null
  const igdbRating = displayIgdbRating(game)
  const subscriptionBadges = dedupedSubscriptionBadges(item.subscription_sources)
  // Where IGDB says this is actually available — matters most on Wishlist
  // (deciding where to get it) and to flag a platform exclusive.
  const availableOn = availabilityFamilies(game?.igdb_platforms)
  const isPlatformExclusiveGame = availableOn.length === 1
  // Only ever populated for games ingested via the new-releases or
  // upcoming-releases lanes — every other discover item has a null
  // first_release_date, so this label shows up exactly where it's
  // informative and nowhere else. A relative label ("Released 12 days
  // ago") reads better here than a "New" badge would on a lane where
  // every card is new by construction. Branches forward-facing for the
  // Coming Soon lane, whose cards carry a future first_release_date.
  const isUpcomingRelease = game?.first_release_date ? isFutureDate(game.first_release_date) : false
  const releasedLabel = game?.first_release_date
    ? isUpcomingRelease
      ? `Releases ${formatDaysUntil(daysUntil(game.first_release_date))}`
      : `Released ${formatDaysAgo(daysSince(game.first_release_date))}`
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
        <CoverThumb
          srcs={coverSrcs}
          alt={displayName}
          priority={index !== undefined && index < 6}
        />

        {/* Info */}
        <div className="flex flex-1 flex-col gap-2 min-w-0">
          <CardTitleRow
            name={displayName}
            developer={game?.developer}
            subtitle={releasedLabel && (
              <p className={cn("text-xs", isUpcomingRelease ? "text-info-400/80" : "text-green-400/80")}>
                {releasedLabel}
              </p>
            )}
            badges={
              <>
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
              </>
            }
          />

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

          {/* Available on — IGDB's own release-platform list. */}
          {availableOn.length > 0 && (
            <div className="flex flex-wrap items-center gap-1 text-xs">
              <span className="text-text-muted">Available on</span>
              {isPlatformExclusiveGame ? (
                <span
                  title={`Only released on ${familyMeta(availableOn[0]).label}`}
                  className={cn("rounded-full border px-2 py-0.5 text-xs font-medium", familyMeta(availableOn[0]).badgeClass)}
                >
                  {familyMeta(availableOn[0]).label} Exclusive
                </span>
              ) : (
                availableOn.map((family) => (
                  <span
                    key={family}
                    title={`Available on ${familyMeta(family).label}`}
                    className={cn("rounded-full border px-2 py-0.5 text-xs", familyMeta(family).badgeClass)}
                  >
                    {familyMeta(family).label}
                  </span>
                ))
              )}
            </div>
          )}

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

      <FeedbackFooter
        liked={liked}
        disliked={disliked}
        wishlisted={wishlisted}
        loading={feedbackLoading}
        onLike={handleLike}
        onDislike={handleDislike}
        onWishlist={handleWishlistClick}
        onMoreDetails={openDetails}
        onDismiss={onDismiss ? async () => {
          try {
            const feedback = await giveFeedback(item.game_id, "dismiss")
            onFeedbackChange?.(item.game_id, feedback)
            onDismiss(item.game_id)
            toast.success("Recommendation dismissed")
          } catch (err) {
            console.error("Failed to dismiss:", err)
            toast.error("Failed to dismiss recommendation")
          }
        } : undefined}
      />

      <InsightToggle
        expanded={expanded}
        onToggle={() => loadExplanation(false)}
        loading={loadingExplanation}
        loadingLabel="Generating personalised insight…"
        explanation={explanation}
        onRegenerate={() => loadExplanation(true)}
        collapsedLabel="Why you'd like this"
        extraAction={
          <button
            onClick={openDetails}
            className="text-xs text-text-muted hover:text-purple-400 transition-colors flex items-center gap-1"
          >
            <MoreHorizontal className="h-2.5 w-2.5" />
            More Details
          </button>
        }
      />
      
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

// See GameCard.tsx's identical comment — memoization only helps when the
// caller's handler props are stable too (useCallback at each caller).
export const DiscoverCard = memo(DiscoverCardImpl)
