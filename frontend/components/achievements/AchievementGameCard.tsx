"use client"

import { CoverImage } from "@/components/cards/CoverImage"
import { cn, formatLocalDate } from "@/lib/utils"
import type { AchievementGameCardData } from "@/types"
import { AchievementEmblem } from "./AchievementEmblem"

interface AchievementGameCardProps {
  card: AchievementGameCardData
  onOpen: (gameId: number) => void
}

export function AchievementGameCard({ card, onOpen }: AchievementGameCardProps) {
  const coverSrcs = [card.igdb_artwork_url, card.header_image, card.igdb_cover_url]
  const total = card.achievements_total
  const hasSplit = card.base_total > 0 || card.dlc_total > 0
  const basePct =
    total > 0
      ? hasSplit
        ? (card.base_unlocked / total) * 100
        : card.completion_pct
      : 0
  const dlcPct = total > 0 && hasSplit ? (card.dlc_unlocked / total) * 100 : 0
  const showXboxMythic = card.platform === "xbox" && card.mythic_unlocked

  return (
    <article
      data-testid={`achievement-game-card-${card.game_id}`}
      className={cn(
        "group relative flex flex-col rounded-xl border bg-bg-card transition-all hover:bg-bg-elevated",
        showXboxMythic
          ? "border-green-400/80 shadow-green-glow"
          : "border-bg-border hover:border-purple-500/40",
      )}
    >
      {/* Mythic star badge is positioned outside the overflow-hidden cover wrapper so it is never clipped. */}
      {showXboxMythic && (
        <div
          data-testid={`mythic-badge-${card.game_id}`}
          title="Mythic — Base game completed"
          className="pointer-events-none absolute -right-2.5 -top-2.5 z-10 flex h-10 w-10 items-center justify-center rounded-full border border-green-400/70 bg-bg-base shadow-green-glow"
        >
          <AchievementEmblem name="xbox-mythic" size={32} decorative={false} alt="Mythic Achievement" />
        </div>
      )}

      <button
        type="button"
        onClick={() => onOpen(card.game_id)}
        className="flex h-full w-full flex-col rounded-xl text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-purple-400 focus-visible:ring-offset-2 focus-visible:ring-offset-bg-base"
      >
        {/* Cover image wrapper (overflow-hidden only clips the image, never the Mythic badge above). */}
        <div className="relative aspect-[16/9] w-full overflow-hidden rounded-t-xl bg-bg-elevated">
          <CoverImage
            srcs={coverSrcs}
            alt={card.name}
            sizes="(max-width: 768px) 100vw, (max-width: 1280px) 50vw, 33vw"
            placeholderTitle={card.name}
          />
          <div className="pointer-events-none absolute inset-x-0 bottom-0 h-16 bg-linear-to-t from-bg-card to-transparent" />
          <span
            className={cn(
              "absolute left-2.5 top-2.5 rounded border px-1.5 py-0.5 text-2xs font-semibold uppercase tracking-wide backdrop-blur-sm",
              card.platform === "playstation" && "border-info-400/50 bg-bg-base/80 text-info-200",
              card.platform === "xbox" && "border-green-400/50 bg-bg-base/80 text-green-200",
              card.platform === "steam" && "border-purple-400/50 bg-bg-base/80 text-purple-200",
            )}
          >
            {card.console_platform ? card.console_platform.toUpperCase() : card.platform}
          </span>
        </div>

        <div className="flex flex-1 flex-col gap-2.5 p-3.5">
          <div className="flex items-start justify-between gap-2">
            <h3 className="line-clamp-1 text-sm font-semibold text-text-primary group-hover:text-purple-200">
              {card.name}
            </h3>
            <span className="shrink-0 text-xs font-bold tabular-nums text-text-primary">
              {card.completion_pct.toFixed(1)}%
            </span>
          </div>

          {/* Dual-color base/DLC progress bar */}
          <div className="space-y-1">
            <div className="flex h-2 w-full overflow-hidden rounded-full bg-bg-elevated">
              <div
                className={cn(
                  "h-full transition-all",
                  card.platform === "xbox" ? "bg-green-500" : "bg-info-500",
                )}
                style={{ width: `${Math.min(100, basePct)}%` }}
              />
              {dlcPct > 0 && (
                <div
                  className="h-full bg-purple-500 transition-all"
                  style={{ width: `${Math.min(100 - Math.min(100, basePct), dlcPct)}%` }}
                />
              )}
            </div>
            <div className="flex items-center justify-between text-2xs text-text-muted tabular-nums">
              <span>
                {card.achievements_unlocked} / {card.achievements_total} unlocked
              </span>
              {card.latest_unlocked_at && (
                <span>{formatLocalDate(card.latest_unlocked_at)}</span>
              )}
            </div>
          </div>

          {/* Platform-native metadata strip */}
          <div className="mt-auto flex flex-wrap items-center justify-between gap-2 border-t border-bg-border/60 pt-2.5">
            {card.platform === "playstation" && (
              <>
                <div className="flex items-center gap-2 text-2xs font-medium text-text-secondary tabular-nums">
                  <span className="inline-flex items-center gap-0.5">
                    <AchievementEmblem name="psn-platinum" size={18} />
                    {card.platinum}
                  </span>
                  <span className="inline-flex items-center gap-0.5">
                    <AchievementEmblem name="psn-gold" size={18} />
                    {card.gold}
                  </span>
                  <span className="inline-flex items-center gap-0.5">
                    <AchievementEmblem name="psn-silver" size={18} />
                    {card.silver}
                  </span>
                  <span className="inline-flex items-center gap-0.5">
                    <AchievementEmblem name="psn-bronze" size={18} />
                    {card.bronze}
                  </span>
                </div>
                {card.dlc_sets_count > 0 && (
                  <span className="rounded border border-purple-500/30 bg-purple-600/15 px-1.5 py-0.5 text-2xs font-medium text-purple-200 tabular-nums">
                    +{card.dlc_sets_count} DLC
                  </span>
                )}
              </>
            )}

            {card.platform === "xbox" && (
              <>
                <div className="inline-flex items-center gap-1.5 text-xs font-semibold text-green-300 tabular-nums">
                  <AchievementEmblem name="xbox-gamerscore" size={18} />
                  <span>{(card.points_earned ?? 0).toLocaleString()} G</span>
                  {card.points_total ? (
                    <span className="text-2xs font-normal text-text-muted">
                      / {card.points_total.toLocaleString()}
                    </span>
                  ) : null}
                </div>
                {card.mythic_unlocked && (
                  <span className="rounded border border-green-500/40 bg-green-600/15 px-1.5 py-0.5 text-2xs font-semibold text-green-200">
                    Mythic
                  </span>
                )}
              </>
            )}

            {card.platform === "steam" && (
              <>
                <div className="flex items-center gap-2 text-2xs font-medium tabular-nums">
                  <span className="inline-flex items-center gap-1 text-info-300">
                    <AchievementEmblem name="steam-ribbon-base" size={18} />
                    {card.base_100 ? "Base 100%" : "Base"}
                  </span>
                  {card.dlc_sets_count > 0 && (
                    <span className="inline-flex items-center gap-1 text-purple-300">
                      <AchievementEmblem name="steam-ribbon-dlc" size={18} />
                      {card.dlc_sets_done}/{card.dlc_sets_count} DLC
                    </span>
                  )}
                </div>
                {card.rare_count > 0 && (
                  <span className="rounded border border-warning-500/30 bg-warning-500/15 px-1.5 py-0.5 text-2xs font-medium text-warning-200 tabular-nums">
                    {card.rare_count} rare
                  </span>
                )}
              </>
            )}
          </div>
        </div>
      </button>
    </article>
  )
}
