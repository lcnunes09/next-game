"use client"

import { cn } from "@/lib/utils"
import type { AchievementSummaries, HubPlatform } from "@/types"
import { AchievementEmblem } from "./AchievementEmblem"

interface PlatformSummaryCardsProps {
  summaries: AchievementSummaries
  activePlatform: HubPlatform | null
  onSelectPlatform: (platform: HubPlatform) => void
}

export function PlatformSummaryCards({
  summaries,
  activePlatform,
  onSelectPlatform,
}: PlatformSummaryCardsProps) {
  const { playstation, xbox, steam } = summaries
  const isAll = activePlatform === null
  const psActive = isAll || activePlatform === "playstation"
  const xbActive = isAll || activePlatform === "xbox"
  const stActive = isAll || activePlatform === "steam"

  const milestonePct =
    xbox.milestone_target > 0
      ? Math.min(100, Math.round((xbox.total_gamerscore / xbox.milestone_target) * 100))
      : 0

  return (
    <section aria-label="Platform achievement summaries" className="grid grid-cols-1 gap-4 lg:grid-cols-3">
      {/* PlayStation summary card */}
      <button
        type="button"
        aria-pressed={psActive}
        onClick={() => onSelectPlatform("playstation")}
        className={cn(
          "group relative flex h-full flex-col justify-between rounded-xl border bg-bg-card p-4 text-left transition-all",
          "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-info-400 focus-visible:ring-offset-2 focus-visible:ring-offset-bg-base",
          psActive
            ? "border-info-500/50 shadow-card"
            : "border-bg-border opacity-50 hover:opacity-80",
          activePlatform === "playstation" && "border-info-400 ring-1 ring-info-400/40",
        )}
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-info-300">
              PlayStation
            </p>
            <div className="mt-1 flex items-baseline gap-2">
              <span className="font-orbitron text-2xl font-bold text-text-primary">
                {playstation.trophy_level ?? "—"}
              </span>
              <span className="text-xs text-text-muted">Trophy Level</span>
            </div>
          </div>
          <AchievementEmblem name="psn-platinum" size={44} />
        </div>

        <div className="mt-4 grid grid-cols-4 gap-2 border-t border-bg-border/70 pt-3">
          <div className="flex flex-col items-center gap-1">
            <AchievementEmblem name="psn-platinum" size={22} />
            <span className="text-sm font-semibold text-text-primary tabular-nums">
              {playstation.platinum.toLocaleString()}
            </span>
            <span className="text-2xs text-text-muted">Plat</span>
          </div>
          <div className="flex flex-col items-center gap-1">
            <AchievementEmblem name="psn-gold" size={22} />
            <span className="text-sm font-semibold text-text-primary tabular-nums">
              {playstation.gold.toLocaleString()}
            </span>
            <span className="text-2xs text-text-muted">Gold</span>
          </div>
          <div className="flex flex-col items-center gap-1">
            <AchievementEmblem name="psn-silver" size={22} />
            <span className="text-sm font-semibold text-text-primary tabular-nums">
              {playstation.silver.toLocaleString()}
            </span>
            <span className="text-2xs text-text-muted">Silver</span>
          </div>
          <div className="flex flex-col items-center gap-1">
            <AchievementEmblem name="psn-bronze" size={22} />
            <span className="text-sm font-semibold text-text-primary tabular-nums">
              {playstation.bronze.toLocaleString()}
            </span>
            <span className="text-2xs text-text-muted">Bronze</span>
          </div>
        </div>
      </button>

      {/* Xbox summary card — exact 3-part layout */}
      <button
        type="button"
        aria-pressed={xbActive}
        onClick={() => onSelectPlatform("xbox")}
        className={cn(
          "group relative flex h-full flex-col justify-between rounded-xl border bg-bg-card p-4 text-left transition-all",
          "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-green-400 focus-visible:ring-offset-2 focus-visible:ring-offset-bg-base",
          xbActive
            ? "border-green-500/50 shadow-card"
            : "border-bg-border opacity-50 hover:opacity-80",
          activePlatform === "xbox" && "border-green-400 ring-1 ring-green-400/40",
        )}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <AchievementEmblem name="xbox-gamerscore" size={44} />
            <div>
              <p className="text-xs font-semibold uppercase tracking-wider text-green-300">
                Xbox
              </p>
              <p className="text-2xs text-text-muted">Total Gamerscore</p>
              <p className="font-orbitron text-xl font-bold text-text-primary tabular-nums">
                {xbox.total_gamerscore.toLocaleString()}
                <span className="ml-1 text-xs font-normal text-green-300">G</span>
              </p>
            </div>
          </div>
          <span className="rounded-md border border-green-500/30 bg-green-600/15 px-2 py-0.5 text-2xs font-medium text-green-200 tabular-nums">
            {milestonePct}%
          </span>
        </div>

        <div className="mt-2.5">
          <div className="flex justify-between text-2xs text-text-muted">
            <span>Next milestone</span>
            <span className="tabular-nums">{xbox.milestone_target.toLocaleString()} G</span>
          </div>
          <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-bg-elevated">
            <div
              className="h-full rounded-full bg-green-500 transition-all"
              style={{ width: `${milestonePct}%` }}
            />
          </div>
        </div>

        <div className="mt-3 grid grid-cols-2 gap-3 border-t border-bg-border/70 pt-3">
          <div className="flex items-center gap-2">
            <AchievementEmblem name="xbox-achievement" size={28} />
            <div className="min-w-0">
              <p className="text-sm font-semibold text-text-primary tabular-nums">
                {xbox.total_achievements.toLocaleString()}
              </p>
              <p className="truncate text-2xs text-text-muted">Total Achievements</p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <AchievementEmblem name="xbox-mythic" size={28} />
            <div className="min-w-0">
              <p className="text-sm font-semibold text-green-300 tabular-nums">
                {xbox.mythic_count.toLocaleString()}
              </p>
              <p className="truncate text-2xs text-text-muted">Mythic Achievements</p>
            </div>
          </div>
        </div>
      </button>

      {/* Steam summary card */}
      <button
        type="button"
        aria-pressed={stActive}
        onClick={() => onSelectPlatform("steam")}
        className={cn(
          "group relative flex h-full flex-col justify-between rounded-xl border bg-bg-card p-4 text-left transition-all",
          "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-purple-400 focus-visible:ring-offset-2 focus-visible:ring-offset-bg-base",
          stActive
            ? "border-purple-500/50 shadow-card"
            : "border-bg-border opacity-50 hover:opacity-80",
          activePlatform === "steam" && "border-purple-400 ring-1 ring-purple-400/40",
        )}
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-purple-300">
              Steam
            </p>
            <div className="mt-1 flex items-baseline gap-2">
              <span className="font-orbitron text-2xl font-bold text-text-primary tabular-nums">
                {steam.base_100_count.toLocaleString()}
              </span>
              <span className="text-xs text-text-muted">Base 100%</span>
            </div>
          </div>
          <AchievementEmblem name="steam-ribbon-base" size={44} />
        </div>

        <div className="mt-4 grid grid-cols-3 gap-2 border-t border-bg-border/70 pt-3">
          <div className="flex items-center gap-1.5">
            <AchievementEmblem name="steam-ribbon-base" size={22} />
            <div className="min-w-0">
              <p className="text-sm font-semibold text-info-300 tabular-nums">
                {steam.base_100_count.toLocaleString()}
              </p>
              <p className="truncate text-2xs text-text-muted">Base 100%</p>
            </div>
          </div>
          <div className="flex items-center gap-1.5">
            <AchievementEmblem name="steam-ribbon-dlc" size={22} />
            <div className="min-w-0">
              <p className="text-sm font-semibold text-purple-300 tabular-nums">
                {steam.dlc_sets_done.toLocaleString()}
              </p>
              <p className="truncate text-2xs text-text-muted">DLC Sets</p>
            </div>
          </div>
          <div className="min-w-0 text-right">
            <p className="text-sm font-semibold text-warning-300 tabular-nums">
              {steam.rare_count.toLocaleString()}
            </p>
            <p className="truncate text-2xs text-text-muted">
              Rare · {steam.sets_total} sets
            </p>
          </div>
        </div>
      </button>
    </section>
  )
}
