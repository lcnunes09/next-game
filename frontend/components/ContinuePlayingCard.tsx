"use client"

import Image from "next/image"
import { useState } from "react"
import { motion } from "framer-motion"
import { Sparkles, Clock, Hourglass, ChevronDown, RefreshCw, Trophy, CheckCircle2 } from "lucide-react"
import { Progress } from "@/components/ui/progress"
import { InfoTooltip } from "@/components/InfoTooltip"
import { SimpleMarkdown } from "@/components/SimpleMarkdown"
import { getContinuePlayingExplanation, updateUserGame } from "@/lib/api"
import { useViewportTracking, logRecommendationInteracted } from "@/lib/tracking"
import { cn, formatPlaytime, formatDaysAgo, formatHltb, scoreToPercent } from "@/lib/utils"
import { platformConfig } from "@/lib/platforms"
import { dedupedSubscriptionBadges } from "@/lib/subscriptions"
import type { ContinuePlayingItem } from "@/types"

interface ContinuePlayingCardProps {
  item: ContinuePlayingItem
  index?: number
  /** Called after the user marks the game as finished (status "played") — the card should leave the lane. */
  onFinished?: (gameId: number) => void
}

/**
 * Not a RecommendationCard reuse: this nudges toward a game already in
 * progress rather than pitching a new pick, so it has no like/dislike/
 * wishlist row. The AI insight below is generated lazily on expand, same as
 * RecommendationCard/DiscoverCard, so opening the tab doesn't fire an Ollama
 * call per stale game.
 */
export function ContinuePlayingCard({ item, index = 0, onFinished }: ContinuePlayingCardProps) {
  const [expanded, setExpanded] = useState(false)
  const [explanation, setExplanation] = useState("")
  const [loadingExplanation, setLoadingExplanation] = useState(false)
  const [markingFinished, setMarkingFinished] = useState(false)

  // "Finished it? Mark as played" — the app can't tell a finished game
  // from an unfinished one by achievements (a game can be done at 82%),
  // so the user says so, and the card leaves the lane.
  async function markFinished() {
    if (markingFinished) return
    setMarkingFinished(true)
    try {
      await updateUserGame(item.game_id, { status: "played", status_locked: true })
      onFinished?.(item.game_id)
    } catch {
      setMarkingFinished(false)
    }
  }

  const game = item.game
  const tasteFitPct = scoreToPercent(item.taste_fit_score)
  const displayName = item.name ?? game?.name ?? `Game ${item.game_id}`
  const headerImage = item.header_image ?? game?.header_image
  const playtimeLabel = formatPlaytime(item.playtime_minutes)
  const lastPlayedLabel = formatDaysAgo(item.days_since_played)
  const ownedPlatforms = item.platforms ?? []
  const subscriptionBadges = dedupedSubscriptionBadges(item.subscription_sources)
  const reasonChips = item.reason_chips ?? []

  // Viewport tracking against this lane's own delivered_id — without it
  // the lane's rotation can't tell a card that was looked at from one
  // scrolled past unread (same pattern as DiscoverCard).
  const deliveredId = item.delivered_id ?? null
  const { elementRef } = useViewportTracking(deliveredId)

  async function loadExplanation(forceRefresh = false) {
    // Opening or regenerating the nudge is real engagement — clears the
    // rotation penalty the same way a click does on Discover.
    if (deliveredId) logRecommendationInteracted(deliveredId, "click")
    if (explanation && !forceRefresh) {
      setExpanded((v) => !v)
      return
    }
    setExpanded(true)
    setLoadingExplanation(true)
    if (forceRefresh) setExplanation("")
    try {
      const data = await getContinuePlayingExplanation(item.game_id, forceRefresh)
      setExplanation(data.explanation)
    } catch {
      setExplanation("Unable to generate a nudge right now.")
    } finally {
      setLoadingExplanation(false)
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
              priority={index < 6}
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
              {game?.developer && <p className="text-xs text-text-muted">{game.developer}</p>}
            </div>
            <div className="flex max-w-[55%] shrink-0 flex-wrap items-center justify-end gap-1.5">
              {/* A paused game was deliberately set aside, not silently
                  neglected — without this the card would visually accuse
                  the user of forgetting something they consciously parked,
                  the same mistake the nudge copy is grounded against. */}
              {item.status === "paused" && (
                <span
                  title="You set this aside deliberately"
                  className="rounded-md border border-warning-500/20 bg-warning-500/10 px-1.5 py-0.5 text-2xs font-medium text-warning-300"
                >
                  Paused
                </span>
              )}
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
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-text-muted">
            <span className="flex items-center gap-1">
              <Clock className="h-3 w-3 shrink-0" />
              {playtimeLabel} played
            </span>
            <span className="flex items-center gap-1">
              <Hourglass className="h-3 w-3 shrink-0" />
              Last played {lastPlayedLabel}
            </span>
          </div>

          {/* Progress row — the same real completion signal (services/completion.py)
              the AI nudge is grounded in, shown so the nudge can be checked against
              a real number rather than taken on faith. */}
          {item.completion_kind === "achievements" &&
            item.achievement_unlocked != null &&
            item.achievement_count != null &&
            item.completion_percent != null && (
              <div className="flex items-center gap-1.5 text-xs">
                <Trophy className="h-3 w-3 text-warning-500 shrink-0" />
                <span className="text-text-muted">Progress</span>
                <InfoTooltip ariaLabel="About progress">
                  <p className="font-medium text-warning-400 mb-1">Progress</p>
                  <p className="italic text-text-muted mb-2">&quot;How far into this did I actually get?&quot;</p>
                  <p>
                    Achievements you&apos;ve unlocked out of the total this game reports, across every platform you
                    own it on. It&apos;s the same figure the AI nudge is grounded in.
                  </p>
                  <p className="mt-2 text-text-muted">
                    A high but not-quite-100% number doesn&apos;t always mean unfinished — some achievements only
                    unlock with DLC, a second playthrough, or online modes, and the app can&apos;t tell which.
                  </p>
                </InfoTooltip>
                <Progress
                  value={item.completion_percent}
                  color={item.completion_percent === 100 ? "success" : item.completion_percent >= 90 ? "warning" : "purple"}
                  className="flex-1 max-w-[80px]"
                  aria-label={`Progress: ${item.completion_percent}%`}
                />
                <span className="font-medium text-warning-300">
                  {item.achievement_unlocked}/{item.achievement_count} ({item.completion_percent}%)
                </span>
              </div>
            )}
          {item.completion_kind === "hltb" && item.hltb_progress_ratio != null && game?.hltb_main != null && (
            <div className="flex items-center gap-1.5 text-xs">
              <Hourglass className="h-3 w-3 text-catalog-400 shrink-0" />
              <span className="text-text-muted">Story progress</span>
              <InfoTooltip ariaLabel="About story progress">
                <p className="font-medium text-catalog-400 mb-1">Story progress</p>
                <p className="italic text-text-muted mb-2">&quot;How far into this did I actually get?&quot;</p>
                <p>
                  Your tracked playtime against HowLongToBeat&apos;s main-story estimate — this game has no
                  achievements to measure by. It&apos;s the same figure the AI nudge is grounded in.
                </p>
                <p className="mt-2 text-text-muted">
                  HowLongToBeat is a community median, not an exact number — treat this as a rough sense of how far
                  in you are, not a precise measurement.
                </p>
              </InfoTooltip>
              <Progress
                value={Math.min(100, item.hltb_progress_ratio * 100)}
                color="purple"
                className="flex-1 max-w-[80px]"
                aria-label={`Story progress: ${Math.round(item.hltb_progress_ratio * 100)}%`}
              />
              <span className="font-medium text-catalog-300">
                {formatHltb(item.playtime_minutes / 60)} of ~{formatHltb(game.hltb_main)} main story
              </span>
            </div>
          )}

          {/* Taste fit row — same visual language as RecommendationCard/DiscoverCard */}
          <div className="flex items-center gap-1.5 text-xs">
            <Sparkles className="h-3 w-3 text-purple-400 shrink-0" />
            <span className="text-text-muted">Taste fit</span>
            <InfoTooltip ariaLabel="About taste fit score">
              <p className="font-medium text-purple-400 mb-1">Taste fit</p>
              <p className="italic text-text-muted mb-2">&quot;How close is this to games I actually play?&quot;</p>
              <p>
                How well this game matches the rest of your taste profile — the same comparison used for backlog
                recommendations, run against a game you&apos;ve already started.
              </p>
            </InfoTooltip>
            <Progress
              value={tasteFitPct}
              color="purple"
              className="flex-1 max-w-[80px]"
              aria-label={`Taste fit: ${tasteFitPct}%`}
            />
            <span className="font-medium text-purple-300">{tasteFitPct}%</span>
          </div>

          {/* Why this one — the same computed reasons the AI nudge is built
              from (backend services/nudge_reasons.py), visible before the
              nudge is expanded so the card and the nudge can never disagree.
              "Barely started" marks the reserved-slot games: under an hour
              in, shown as "give it a real try", not as something left
              unfinished. */}
          {(reasonChips.length > 0 || item.barely_started) && (
            <div className="flex flex-wrap items-center gap-1.5" data-testid="reason-chips">
              {item.barely_started && (
                <span
                  title="Under an hour in — worth a real try"
                  className="rounded-md border border-catalog-500/20 bg-catalog-500/10 px-1.5 py-0.5 text-2xs font-medium text-catalog-300"
                >
                  Barely started
                </span>
              )}
              {reasonChips.map((chip) => (
                <span
                  key={chip}
                  className="rounded-md border border-purple-500/20 bg-purple-500/10 px-1.5 py-0.5 text-2xs font-medium text-purple-200"
                >
                  {chip}
                </span>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Finished it? — the lane's own exit. Achievements can't tell us a
          game is done (it can be finished at 82%), so the user can. */}
      <div className="flex items-center justify-end border-t border-bg-border px-4 py-1.5">
        <button
          onClick={markFinished}
          disabled={markingFinished}
          className="flex items-center gap-1 text-2xs text-text-muted hover:text-green-400 transition-colors disabled:opacity-60"
        >
          <CheckCircle2 className="h-3 w-3" />
          {markingFinished ? "Marking as played…" : "Finished it? Mark as played"}
        </button>
      </div>

      {/* AI nudge toggle */}
      <div className="border-t border-bg-border">
        <button
          onClick={() => loadExplanation(false)}
          className="flex w-full items-center justify-between px-4 py-2 text-xs text-text-muted hover:text-text-secondary transition-colors"
        >
          <span className="flex items-center gap-1.5">
            <Sparkles className="h-3 w-3 text-purple-500" />
            {expanded ? "Hide AI insight" : "Why pick this back up"}
          </span>
          <ChevronDown className={cn("h-3.5 w-3.5 transition-transform", expanded && "rotate-180")} />
        </button>

        {expanded && (
          <div className="px-4 pb-4 space-y-2">
            {loadingExplanation ? (
              <div className="flex items-center gap-2 text-xs text-text-muted">
                <span className="inline-block h-3 w-3 rounded-full border-2 border-purple-500 border-t-transparent animate-spin" />
                Generating personalised nudge…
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
    </motion.div>
  )
}
