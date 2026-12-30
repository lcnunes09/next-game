"use client"

import { memo } from "react"
import { Clock, Trophy } from "lucide-react"
import { CoverImage } from "@/components/cards/CoverImage"
import { PlatformGlyph } from "@/components/PlatformGlyph"
import { Progress } from "@/components/ui/progress"
import { cn, formatPlaytime, formatHltb, formatDaysAgo, daysSince, coverThumbSrcs } from "@/lib/utils"
import { platformConfig, platformsOf } from "@/lib/platforms"
import type { UserGame } from "@/types"

interface ActiveGameCardProps {
  userGame: UserGame
  onClick?: (userGame: UserGame) => void
  priority?: boolean
}

function ActiveGameCardImpl({ userGame, onClick, priority = false }: ActiveGameCardProps) {
  const { game, playtime_minutes, achievement_unlocked, achievement_count, last_played } = userGame
  const platforms = platformsOf(userGame)
  const coverSrcs = coverThumbSrcs(game.steam_appid, game)

  const achievementPct = achievement_count > 0
    ? Math.round((achievement_unlocked / achievement_count) * 100)
    : 0

  const hltbDisplay = game.hltb_main || game.hltb_extra || game.hltb_completionist || game.hltb_coop
  const hasStoryProgress = achievement_count === 0 && Boolean(hltbDisplay) && playtime_minutes > 0
  const storyPct = hasStoryProgress && hltbDisplay
    ? Math.min(100, Math.round((playtime_minutes / (hltbDisplay * 60)) * 100))
    : 0

  const recencyLabel = last_played
    ? (() => {
        const days = daysSince(last_played)
        return days === 0 ? "Played today" : `Played ${formatDaysAgo(days)}`
      })()
    : null

  return (
    <div
      onClick={() => onClick?.(userGame)}
      className={cn(
        "group relative flex items-center gap-3 overflow-hidden rounded-xl border border-purple-600/30 bg-bg-card p-2.5 shadow-purple-glow",
        "cursor-pointer transition-all duration-300",
        "hover:border-purple-500/60 hover:shadow-card-hover hover:-translate-y-0.5"
      )}
    >
      <div className="relative w-14 sm:w-16 shrink-0 aspect-3/4 overflow-hidden rounded-lg bg-bg-elevated border border-purple-500/20">
        <CoverImage
          srcs={coverSrcs}
          alt={game.name}
          sizes="64px"
          className="object-cover transition-transform duration-500 group-hover:scale-105"
          priority={priority}
          placeholderTitle={game.name}
        />
      </div>

      <div className="flex flex-1 flex-col justify-between gap-1.5 min-w-0">
        <div className="flex items-start justify-between gap-2">
          <h2
            title={game.name}
            className="line-clamp-1 text-sm font-medium text-text-primary group-hover:text-purple-300 transition-colors min-w-0"
          >
            {game.name}
          </h2>
          {platforms.length > 0 && (
            <div className="flex items-center gap-1 shrink-0">
              {platforms.map((platform) => {
                const config = platformConfig(platform)
                if (!config) return null
                return (
                  <span
                    key={platform}
                    title={`In your ${config.label} library`}
                    className={cn("inline-flex items-center rounded-md border px-1.5 py-0.5 text-2xs font-medium", config.badgeClass)}
                  >
                    <PlatformGlyph config={config} />
                  </span>
                )
              })}
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-xs text-text-muted">
          {playtime_minutes > 0 && (
            <span className="flex items-center gap-1">
              <Clock className="h-3 w-3 shrink-0" aria-hidden="true" />
              {formatPlaytime(playtime_minutes)}
            </span>
          )}
          {hltbDisplay && (
            <span className="text-green-500">
              HLTB {formatHltb(hltbDisplay)}
            </span>
          )}
          {achievement_count > 0 ? (
            <span className="ml-auto flex items-center gap-1 shrink-0">
              <Trophy className="h-3 w-3 text-warning-500/60" aria-hidden="true" />
              {achievementPct}%
            </span>
          ) : hasStoryProgress ? (
            <span className="ml-auto text-green-400 shrink-0">
              {storyPct}% story
            </span>
          ) : recencyLabel ? (
            <span className="ml-auto text-text-muted shrink-0">
              {recencyLabel}
            </span>
          ) : null}
        </div>

        {achievement_count > 0 ? (
          <Progress
            value={achievementPct}
            size="md"
            color={achievementPct === 100 ? "success" : "purple"}
            aria-label={`Achievement completion: ${achievementPct}%`}
          />
        ) : hasStoryProgress ? (
          <Progress
            value={storyPct}
            size="md"
            color="success"
            aria-label={`Story progress: ${storyPct}% of HLTB`}
          />
        ) : null}
      </div>
    </div>
  )
}

export const ActiveGameCard = memo(ActiveGameCardImpl)
