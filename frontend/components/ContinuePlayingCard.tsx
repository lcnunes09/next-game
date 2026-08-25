"use client"

import Image from "next/image"
import { motion } from "framer-motion"
import { Sparkles, Clock, Hourglass } from "lucide-react"
import { Progress } from "@/components/ui/progress"
import { InfoTooltip } from "@/components/InfoTooltip"
import { cn, formatPlaytime, formatDaysAgo, scoreToPercent } from "@/lib/utils"
import type { ContinuePlayingItem } from "@/types"

interface ContinuePlayingCardProps {
  item: ContinuePlayingItem
  index?: number
}

/**
 * Not a RecommendationCard reuse: this nudges toward a game already in
 * progress rather than pitching a new pick, so it has no like/dislike/
 * wishlist row and no LLM explanation — just enough to remind the player
 * it's still sitting there and still matches their taste.
 */
export function ContinuePlayingCard({ item, index = 0 }: ContinuePlayingCardProps) {
  const game = item.game
  const tasteFitPct = scoreToPercent(item.taste_fit_score)
  const displayName = item.name ?? game?.name ?? `Game ${item.game_id}`
  const headerImage = item.header_image ?? game?.header_image
  const playtimeLabel = formatPlaytime(item.playtime_minutes)
  const lastPlayedLabel = formatDaysAgo(item.days_since_played)
  const nudgeText = `You've put in ${playtimeLabel}, ${lastPlayedLabel.replace(/ ago$/, "")} since you last played. Still matches what you're into — maybe it's worth picking back up?`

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
              priority={index < 6}
            />
          ) : (
            <div className="absolute inset-0 flex items-center justify-center text-2xl">🎮</div>
          )}
        </div>

        {/* Info */}
        <div className="flex flex-1 flex-col gap-2 min-w-0">
          <div>
            <h3 className="font-medium text-text-primary truncate" title={displayName}>
              {displayName}
            </h3>
            {game?.developer && <p className="text-xs text-text-muted">{game.developer}</p>}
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

          <p className="text-xs text-text-secondary">{nudgeText}</p>
        </div>
      </div>
    </motion.div>
  )
}
