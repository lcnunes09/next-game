"use client"

import { Clock, Sparkles } from "lucide-react"
import { cn, formatLocalDate } from "@/lib/utils"
import type { AchievementHighlight, AchievementHighlights, HubPlatform } from "@/types"

interface AchievementHighlightStripProps {
  highlights: AchievementHighlights
  activePlatform: HubPlatform | null
}

const PLATFORM_BADGE: Record<HubPlatform, { label: string; className: string }> = {
  playstation: {
    label: "PlayStation",
    className: "border-info-500/40 bg-info-500/15 text-info-200",
  },
  xbox: {
    label: "Xbox",
    className: "border-green-500/40 bg-green-600/15 text-green-200",
  },
  steam: {
    label: "Steam",
    className: "border-purple-500/40 bg-purple-600/15 text-purple-200",
  },
}

function HighlightCard({
  kind,
  item,
}: {
  kind: "latest" | "rarest"
  item: AchievementHighlight | null
}) {
  const isLatest = kind === "latest"
  const Icon = isLatest ? Clock : Sparkles
  const title = isLatest ? "Latest Achievement" : "Rarest Achievement"
  const badge = item ? PLATFORM_BADGE[item.platform] : null

  return (
    <div className="flex items-center gap-3 rounded-xl border border-bg-border bg-bg-card px-4 py-3">
      <div
        className={cn(
          "flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border",
          isLatest
            ? "border-purple-500/30 bg-purple-600/15 text-purple-300"
            : "border-warning-500/30 bg-warning-500/15 text-warning-300",
        )}
      >
        <Icon className="h-4 w-4" aria-hidden="true" />
      </div>

      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="text-2xs font-semibold uppercase tracking-wider text-text-muted">
            {title}
          </span>
          {badge && (
            <span
              className={cn(
                "rounded border px-1.5 py-0.5 text-2xs font-medium leading-none",
                badge.className,
              )}
            >
              {badge.label}
            </span>
          )}
        </div>

        {item ? (
          <div className="mt-0.5 flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
            <span className="truncate text-sm font-semibold text-text-primary">
              {item.name}
            </span>
            <span className="truncate text-xs text-text-secondary">
              {item.game_name}
            </span>
          </div>
        ) : (
          <p className="mt-0.5 text-xs text-text-muted">
            No unlock data captured yet
          </p>
        )}
      </div>

      {item && (
        <div className="shrink-0 text-right">
          {item.rarity_pct !== null && (
            <p
              className={cn(
                "text-xs font-semibold tabular-nums",
                isLatest ? "text-text-secondary" : "text-warning-300",
              )}
            >
              {item.rarity_pct.toFixed(1)}%
            </p>
          )}
          {item.unlocked_at && (
            <p className="text-2xs text-text-muted tabular-nums">
              {formatLocalDate(item.unlocked_at)}
            </p>
          )}
        </div>
      )}
    </div>
  )
}

export function AchievementHighlightStrip({
  highlights,
  activePlatform,
}: AchievementHighlightStripProps) {
  return (
    <section
      aria-label={
        activePlatform
          ? `${PLATFORM_BADGE[activePlatform].label} achievement highlights`
          : "All platform achievement highlights"
      }
      className="grid grid-cols-1 gap-3 md:grid-cols-2"
    >
      <HighlightCard kind="latest" item={highlights.latest} />
      <HighlightCard kind="rarest" item={highlights.rarest} />
    </section>
  )
}
