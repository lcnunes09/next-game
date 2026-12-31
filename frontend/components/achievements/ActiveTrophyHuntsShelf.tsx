"use client"

import { Target } from "lucide-react"
import { CoverImage } from "@/components/cards/CoverImage"
import { cn, landscapeCoverSrcs } from "@/lib/utils"
import type { ActiveTrophyHunt } from "@/types"

interface ActiveTrophyHuntsShelfProps {
  hunts: ActiveTrophyHunt[]
  onOpen: (gameId: number) => void
}

const GOAL_LABELS: Record<ActiveTrophyHunt["trophy_hunt_goal"], string> = {
  base: "Base Game",
  full: "Full 100%",
}

const PLATFORM_LABELS: Record<ActiveTrophyHunt["platform"], string> = {
  playstation: "PSN",
  xbox: "Xbox",
  steam: "Steam",
}

export function ActiveTrophyHuntsShelf({ hunts, onOpen }: ActiveTrophyHuntsShelfProps) {
  if (hunts.length === 0) return null

  return (
    <section
      aria-label="Active Trophy Hunts"
      className="space-y-3 rounded-xl border border-warning-500/25 bg-bg-card/80 p-4"
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Target className="h-4 w-4 text-warning-400" aria-hidden="true" />
          <h2 className="font-orbitron text-sm font-semibold uppercase tracking-widest text-text-primary">
            Active Trophy Hunts
          </h2>
          <span className="rounded-full border border-warning-500/30 bg-warning-500/15 px-2 py-0.5 text-2xs font-semibold text-warning-300 tabular-nums">
            {hunts.length}
          </span>
        </div>
        <span className="text-2xs text-text-muted">Sorted closest to 100%</span>
      </div>

      <div className="flex gap-3 overflow-x-auto pb-1">
        {hunts.map((hunt) => {
          const coverSrcs = landscapeCoverSrcs({
            header_image: hunt.header_image,
            igdb_cover_url: hunt.igdb_cover_url,
            igdb_artwork_url: null,
            igdb_artwork_width: null,
            igdb_artwork_height: null,
          })
          const pct = Math.min(100, Math.max(0, hunt.completion_pct))
          const isDone = hunt.remaining_count === 0

          return (
            <button
              key={`${hunt.platform}-${hunt.game_id}`}
              type="button"
              onClick={() => onOpen(hunt.game_id)}
              className={cn(
                "group flex w-64 shrink-0 flex-col overflow-hidden rounded-xl border border-bg-border bg-bg-elevated/60 text-left transition-all",
                "hover:border-warning-500/45 hover:bg-bg-elevated",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-warning-400 focus-visible:ring-offset-2 focus-visible:ring-offset-bg-base",
              )}
            >
              <div className="relative aspect-[16/9] w-full overflow-hidden bg-bg-elevated">
                <CoverImage
                  srcs={coverSrcs}
                  alt={hunt.name}
                  sizes="256px"
                  placeholderTitle={hunt.name}
                  className="object-cover transition-transform duration-300 group-hover:scale-105"
                />
              </div>

              <div className="flex flex-1 flex-col gap-2 p-3">
                <div className="flex items-start justify-between gap-2">
                  <span className="line-clamp-1 text-sm font-semibold text-text-primary group-hover:text-warning-300">
                    {hunt.name}
                  </span>
                  <span className="shrink-0 text-xs font-bold tabular-nums text-text-primary">
                    {hunt.completion_pct.toFixed(1)}%
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="rounded border border-warning-500/35 bg-warning-500/15 px-1.5 py-0.5 text-2xs font-medium text-warning-300">
                    {GOAL_LABELS[hunt.trophy_hunt_goal]}
                  </span>
                  <span className="rounded border border-bg-border bg-bg-card px-1.5 py-0.5 text-2xs font-medium uppercase text-text-secondary">
                    {hunt.console_platform ? hunt.console_platform : PLATFORM_LABELS[hunt.platform]}
                  </span>
                </div>

                <div className="mt-auto space-y-1">
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-bg-base">
                    <div
                      className={cn(
                        "h-full transition-all",
                        isDone ? "bg-green-500" : "bg-warning-400",
                      )}
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                  <div className="flex items-center justify-between text-2xs text-text-muted tabular-nums">
                    <span>
                      {isDone ? "Goal reached" : `${hunt.remaining_count} left`}
                    </span>
                    <span>
                      {hunt.trophy_hunt_goal === "base" && hunt.base_total > 0
                        ? `${hunt.base_unlocked}/${hunt.base_total}`
                        : `${hunt.achievements_unlocked}/${hunt.achievements_total}`}
                    </span>
                  </div>
                </div>
              </div>
            </button>
          )
        })}
      </div>
    </section>
  )
}
