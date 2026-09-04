"use client"

import { useState, memo } from "react"
import dynamic from "next/dynamic"
import { motion } from "framer-motion"
import { Sparkles, BookOpen, Map, Trophy, Star, ExternalLink, Target, Compass, Gem, HelpCircle } from "lucide-react"
import { Progress } from "@/components/ui/progress"
import { cn, formatHltb, scoreToPercent, genreColors, displayIgdbRating, isUsableLandscapeArtwork, steamLibraryCoverUrl } from "@/lib/utils"
import type { Recommendation } from "@/types"
import { getExplanation, giveFeedback } from "@/lib/api"
import { toast } from "sonner"
import { InfoTooltip } from "@/components/InfoTooltip"
import { CoverThumb } from "@/components/cards/CoverThumb"
import { CardTitleRow } from "@/components/cards/CardTitleRow"
import { InsightToggle } from "@/components/cards/InsightToggle"
import { FeedbackFooter } from "@/components/cards/FeedbackFooter"
import { useRecommendationActions } from "@/lib/hooks/useRecommendationActions"
import type { RecommendationFeedback } from "@/types"
import { platformConfig } from "@/lib/platforms"
import { dedupedSubscriptionBadges } from "@/lib/subscriptions"
import { useViewportTracking, logRecommendationInteracted } from "@/lib/tracking"

// 1195 lines, only ever needed after a click — code-split it out of every
// page that renders a RecommendationCard instead of bundling it statically.
// Only mounted below once showDetailsModal is true, so this also defers the
// actual chunk fetch, not just the bundle split.
const GameDetailModal = dynamic(
  () => import("@/components/GameDetailModal").then((mod) => mod.GameDetailModal),
  { ssr: false }
)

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


function RecommendationCardImpl({ rec, index = 0, initialFeedback, onFeedbackChange, fromLibrary = false, onDismiss }: RecommendationCardProps) {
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
  // CoverThumb is a portrait slot — see DiscoverCard.tsx's identical
  // comment for why a curated box-art cover wins over IGDB's landscape
  // "artwork" (frequently a secondary banner, not real key art).
  const artworkIsUsable = isUsableLandscapeArtwork(game?.igdb_artwork_width, game?.igdb_artwork_height)
  // An ordered candidate list, not a single value — see DiscoverCard.tsx's
  // identical comment: Steam's deterministic cover URL genuinely 404s for
  // an unreleased game, so CoverThumb needs to fall through live on a real
  // load failure, not just at compute time.
  const coverSrcs = [
    steamLibraryCoverUrl(steamAppid),
    game?.igdb_cover_url,
    artworkIsUsable ? game?.igdb_artwork_url : null,
    rec.header_image,
    game?.header_image,
  ]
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
        <CoverThumb
          srcs={coverSrcs}
          alt={rec.name ?? "Game"}
          priority={imagePriority}
          rank={index < PRIORITY_IMAGE_COUNT ? index + 1 : undefined}
        />

        {/* Info */}
        <div className="flex flex-1 flex-col gap-2 min-w-0">
          <CardTitleRow
            name={rec.name ?? game?.name ?? `Game ${rec.game_id}`}
            developer={game?.developer}
            badges={
              <>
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

      <FeedbackFooter
        liked={liked}
        disliked={disliked}
        wishlisted={wishlisted}
        loading={feedbackLoading}
        onLike={handleLike}
        onDislike={handleDislike}
        onWishlist={fromLibrary ? undefined : handleWishlistClick}
        onMoreDetails={openDetails}
        onDismiss={onDismiss ? async () => {
          try {
            const feedback = await giveFeedback(rec.game_id, "dismiss", rec.id, index)
            onFeedbackChange?.(rec.game_id, feedback)
            onDismiss(rec.game_id)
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
export const RecommendationCard = memo(RecommendationCardImpl)
