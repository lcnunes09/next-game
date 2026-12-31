"use client"

import { useMemo, useState } from "react"
import { ChevronDown, ChevronRight, Lock, Trophy } from "lucide-react"
import { toast } from "sonner"
import { ApiError, setXboxMythicStatus } from "@/lib/api"
import { cn, formatLocalDate } from "@/lib/utils"
import type {
  AchievementRowDetail,
  GameAchievementPlatformDetail,
  GameAchievementsDetailResponse,
  HubPlatform,
  XboxMythicResponse,
} from "@/types"
import { AchievementEmblem } from "./AchievementEmblem"

type FlatFilter = "all" | "unlocked" | "locked"

interface GameAchievementDrawerProps {
  detail: GameAchievementsDetailResponse | null
  loading?: boolean
  onMythicChange?: (updated: XboxMythicResponse) => void
  onLibraryChanged?: () => void
}

const PLATFORM_LABELS: Record<HubPlatform, string> = {
  playstation: "PlayStation",
  xbox: "Xbox",
  steam: "Steam",
}

function formatPct(value: number): string {
  return Number.isInteger(value) ? `${value}%` : `${value.toFixed(1)}%`
}

export function GameAchievementDrawer({
  detail,
  loading = false,
  onMythicChange,
  onLibraryChanged,
}: GameAchievementDrawerProps) {
  const [selectedSourceId, setSelectedSourceId] = useState<number | null>(
    () => detail?.platforms[0]?.source_id ?? null,
  )
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [openSets, setOpenSets] = useState<Record<string, boolean>>({})
  const [flatFilter, setFlatFilter] = useState<FlatFilter>("all")
  const [savingMythic, setSavingMythic] = useState(false)
  const [mythicOverride, setMythicOverride] = useState<XboxMythicResponse | null>(null)

  const activePlatform: GameAchievementPlatformDetail | null = useMemo(() => {
    if (!detail || detail.platforms.length === 0) return null
    return detail.platforms.find((p) => p.source_id === selectedSourceId) ?? detail.platforms[0]
  }, [detail, selectedSourceId])

  if (loading && !detail) {
    return (
      <div
        className="mb-4 grid grid-cols-1 gap-2 sm:grid-cols-3"
        aria-busy="true"
        aria-label="Loading achievements"
      >
        {[0, 1, 2].map((i) => (
          <div key={i} className="h-20 animate-pulse rounded-lg border border-bg-border bg-bg-elevated" />
        ))}
      </div>
    )
  }

  if (!detail) return null

  if (!detail.has_achievement_system) {
    if (!detail.is_switch_only) return null
    return (
      <div className="mb-4 flex items-center gap-2 rounded-lg border border-bg-border bg-bg-elevated px-3 py-2 text-xs text-text-muted">
        <Trophy className="h-3.5 w-3.5 shrink-0 text-text-muted" aria-hidden="true" />
        <span>No achievement system</span>
      </div>
    )
  }

  if (!activePlatform) return null

  const completionPct = Math.round(activePlatform.completion_pct)
  const hasRows = activePlatform.achievements.length > 0
  const hasGroupedSets = activePlatform.has_set_grouping && activePlatform.sets.length > 0
  const remainingBase = Math.max(0, activePlatform.base_total - activePlatform.base_unlocked)
  const steamHighlight = activePlatform.rarest_achievement ?? activePlatform.latest_achievement
  const effectiveMythicUnlocked =
    activePlatform.platform === "xbox" && mythicOverride
      ? mythicOverride.mythic_unlocked
      : activePlatform.mythic_unlocked
  const effectiveMythicUnlockedAt =
    activePlatform.platform === "xbox" && mythicOverride
      ? mythicOverride.mythic_unlocked_at
      : activePlatform.mythic_unlocked_at

  async function handleToggleMythic() {
    if (!detail || savingMythic) return
    const nextValue = !effectiveMythicUnlocked
    setSavingMythic(true)
    try {
      const updated = await setXboxMythicStatus(detail.game_id, nextValue)
      setMythicOverride(updated)
      onMythicChange?.(updated)
      onLibraryChanged?.()
    } catch (err) {
      const message =
        err instanceof ApiError
          ? `Couldn't update Mythic status (${err.status})`
          : "Couldn't update Mythic status"
      toast.error(message)
    } finally {
      setSavingMythic(false)
    }
  }

  const filteredFlatRows = activePlatform.achievements.filter((row) => {
    if (flatFilter === "unlocked") return row.unlocked
    if (flatFilter === "locked") return !row.unlocked
    return true
  })

  function toggleSet(setId: string) {
    setOpenSets((prev) => ({ ...prev, [setId]: !prev[setId] }))
  }

  return (
    <section className="mb-4 space-y-2.5" aria-label="Achievements">
      {detail.platforms.length > 1 && (
        <div className="flex flex-wrap items-center gap-1.5" role="tablist" aria-label="Achievement platforms">
          {detail.platforms.map((p) => {
            const isSelected = p.source_id === activePlatform.source_id
            const label = p.console_platform ? p.console_platform.toUpperCase() : PLATFORM_LABELS[p.platform]
            return (
              <button
                key={p.source_id}
                type="button"
                role="tab"
                aria-selected={isSelected}
                onClick={() => {
                  setSelectedSourceId(p.source_id)
                  setDrawerOpen(false)
                  setOpenSets({})
                  setFlatFilter("all")
                }}
                className={cn(
                  "rounded-full border px-2.5 py-0.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-purple-400",
                  isSelected
                    ? "border-purple-400/60 bg-purple-500/20 text-purple-100"
                    : "border-bg-border bg-bg-elevated text-text-muted hover:text-text-secondary",
                )}
              >
                {label}
              </button>
            )
          })}
        </div>
      )}

      {/* Platform-native 3-card strip */}
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        {activePlatform.platform === "xbox" && (
          <>
            <div
              className={cn(
                "flex items-center gap-3 rounded-lg border px-3 py-2.5",
                effectiveMythicUnlocked
                  ? "border-green-400/70 bg-green-500/10 shadow-green-glow"
                  : "border-bg-border bg-bg-elevated",
              )}
            >
              <AchievementEmblem
                name="xbox-mythic"
                size={32}
                className={cn(!effectiveMythicUnlocked && "opacity-40 grayscale")}
              />
              <div className="min-w-0 flex-1">
                <p className="text-2xs font-medium uppercase tracking-wide text-text-muted">
                  Mythic Achievement
                </p>
                {effectiveMythicUnlocked ? (
                  <>
                    <p className="text-sm font-semibold text-green-300">Unlocked</p>
                    {effectiveMythicUnlockedAt && (
                      <p className="text-2xs text-text-muted">
                        {formatLocalDate(effectiveMythicUnlockedAt)}
                      </p>
                    )}
                  </>
                ) : (
                  <p className="text-xs text-text-secondary">
                    {activePlatform.base_total > 0
                      ? `${remainingBase} base remaining`
                      : `${Math.max(0, activePlatform.achievements_total - activePlatform.achievements_unlocked)} remaining`}
                  </p>
                )}
                <button
                  type="button"
                  disabled={savingMythic}
                  onClick={() => {
                    void handleToggleMythic()
                  }}
                  className="mt-1 inline-flex items-center rounded border border-bg-border bg-bg-card px-1.5 py-0.5 text-2xs font-medium text-text-secondary transition-colors hover:border-green-400/50 hover:text-text-primary disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-green-400"
                >
                  {savingMythic
                    ? "Saving…"
                    : effectiveMythicUnlocked
                      ? "Remove Mythic"
                      : "Mark Mythic"}
                </button>
              </div>
            </div>

            <div className="flex items-center gap-3 rounded-lg border border-bg-border bg-bg-elevated px-3 py-2.5">
              <AchievementEmblem name="xbox-achievement" size={28} />
              <div className="min-w-0">
                <p className="text-2xs font-medium uppercase tracking-wide text-text-muted">
                  Achievements
                </p>
                <p className="text-sm font-semibold tabular-nums text-text-primary">
                  {activePlatform.achievements_unlocked} / {activePlatform.achievements_total}
                </p>
                <p className="text-2xs tabular-nums text-green-400">{completionPct}%</p>
              </div>
            </div>

            <div className="flex items-center gap-3 rounded-lg border border-bg-border bg-bg-elevated px-3 py-2.5">
              <AchievementEmblem name="xbox-gamerscore" size={28} />
              <div className="min-w-0">
                <p className="text-2xs font-medium uppercase tracking-wide text-text-muted">
                  Gamerscore
                </p>
                <p className="text-sm font-semibold tabular-nums text-green-300">
                  {(activePlatform.points_earned ?? 0).toLocaleString()} G
                </p>
                {activePlatform.points_total ? (
                  <p className="text-2xs tabular-nums text-text-muted">
                    / {activePlatform.points_total.toLocaleString()}
                  </p>
                ) : null}
              </div>
            </div>
          </>
        )}

        {activePlatform.platform === "playstation" && (
          <>
            <div
              className={cn(
                "flex items-center gap-3 rounded-lg border px-3 py-2.5",
                activePlatform.platinum > 0
                  ? "border-info-400/60 bg-info-500/10"
                  : "border-bg-border bg-bg-elevated",
              )}
            >
              <AchievementEmblem
                name="psn-platinum"
                size={30}
                className={cn(activePlatform.platinum === 0 && "opacity-40 grayscale")}
              />
              <div className="min-w-0">
                <p className="text-2xs font-medium uppercase tracking-wide text-text-muted">
                  Platinum Status
                </p>
                <p
                  className={cn(
                    "text-sm font-semibold",
                    activePlatform.platinum > 0 ? "text-info-200" : "text-text-secondary",
                  )}
                >
                  {activePlatform.platinum > 0 ? "Earned" : "In progress"}
                </p>
              </div>
            </div>

            <div className="rounded-lg border border-bg-border bg-bg-elevated px-3 py-2.5">
              <p className="mb-1.5 text-2xs font-medium uppercase tracking-wide text-text-muted">
                Trophy Tiers
              </p>
              <div className="flex flex-wrap items-center gap-2.5 text-xs font-semibold tabular-nums text-text-primary">
                <span className="inline-flex items-center gap-1" title="Platinum">
                  <AchievementEmblem name="psn-platinum" size={16} />
                  {activePlatform.platinum}
                </span>
                <span className="inline-flex items-center gap-1" title="Gold">
                  <AchievementEmblem name="psn-gold" size={16} />
                  {activePlatform.gold}
                </span>
                <span className="inline-flex items-center gap-1" title="Silver">
                  <AchievementEmblem name="psn-silver" size={16} />
                  {activePlatform.silver}
                </span>
                <span className="inline-flex items-center gap-1" title="Bronze">
                  <AchievementEmblem name="psn-bronze" size={16} />
                  {activePlatform.bronze}
                </span>
              </div>
            </div>

            <div className="rounded-lg border border-bg-border bg-bg-elevated px-3 py-2.5">
              <p className="text-2xs font-medium uppercase tracking-wide text-text-muted">
                Completion
              </p>
              <p className="text-sm font-semibold tabular-nums text-text-primary">
                {activePlatform.achievements_unlocked} / {activePlatform.achievements_total}
              </p>
              <p className="text-2xs tabular-nums text-info-300">{completionPct}%</p>
            </div>
          </>
        )}

        {activePlatform.platform === "steam" && (
          <>
            <div className="flex items-center gap-3 rounded-lg border border-bg-border bg-bg-elevated px-3 py-2.5">
              <AchievementEmblem
                name={activePlatform.dlc_sets_count > 0 && !activePlatform.base_100 ? "steam-ribbon-dlc" : "steam-ribbon-base"}
                size={28}
                className={cn(!activePlatform.base_100 && activePlatform.dlc_sets_count === 0 && "opacity-60")}
              />
              <div className="min-w-0">
                <p className="text-2xs font-medium uppercase tracking-wide text-text-muted">
                  Sets / Completion
                </p>
                <p className="text-sm font-semibold text-info-200">
                  {activePlatform.base_100 ? "Base 100%" : "In progress"}
                </p>
                {activePlatform.dlc_sets_count > 0 && (
                  <p className="text-2xs tabular-nums text-purple-300">
                    {activePlatform.dlc_sets_done}/{activePlatform.dlc_sets_count} DLC sets
                  </p>
                )}
              </div>
            </div>

            <div className="rounded-lg border border-bg-border bg-bg-elevated px-3 py-2.5">
              <p className="text-2xs font-medium uppercase tracking-wide text-text-muted">
                Achievements
              </p>
              <p className="text-sm font-semibold tabular-nums text-text-primary">
                {activePlatform.achievements_unlocked} / {activePlatform.achievements_total}
              </p>
              <p className="text-2xs tabular-nums text-purple-300">{completionPct}%</p>
            </div>

            <div className="rounded-lg border border-bg-border bg-bg-elevated px-3 py-2.5">
              <p className="text-2xs font-medium uppercase tracking-wide text-text-muted">
                {activePlatform.rarest_achievement ? "Rarest Unlock" : "Latest Unlock"}
              </p>
              {steamHighlight ? (
                <>
                  <p className="truncate text-xs font-semibold text-text-primary" title={steamHighlight.name}>
                    {steamHighlight.name}
                  </p>
                  <p className="text-2xs tabular-nums text-warning-300">
                    {steamHighlight.rarity_pct !== null
                      ? formatPct(steamHighlight.rarity_pct)
                      : steamHighlight.unlocked_at
                        ? formatLocalDate(steamHighlight.unlocked_at)
                        : "Unlocked"}
                  </p>
                </>
              ) : (
                <p className="text-xs text-text-muted">No unlocks yet</p>
              )}
            </div>
          </>
        )}
      </div>

      {/* Collapsible Base-vs-DLC Sets drawer (or flat filterable fallback) */}
      {hasRows && (
        <div className="rounded-lg border border-bg-border bg-bg-elevated/60">
          <button
            type="button"
            aria-expanded={drawerOpen}
            onClick={() => setDrawerOpen((prev) => !prev)}
            className="flex w-full items-center justify-between px-3 py-2 text-left text-xs font-medium text-text-secondary hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-purple-400"
          >
            <span className="inline-flex items-center gap-1.5">
              {drawerOpen ? (
                <ChevronDown className="h-3.5 w-3.5 text-text-muted" aria-hidden="true" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5 text-text-muted" aria-hidden="true" />
              )}
              {hasGroupedSets ? "Achievements & Sets" : "Achievements list"}
            </span>
            <span className="text-2xs tabular-nums text-text-muted">
              {activePlatform.achievements.length} items
            </span>
          </button>

          {drawerOpen && (
            <div className="border-t border-bg-border px-3 py-2.5">
              {hasGroupedSets ? (
                <div className="space-y-2">
                  {activePlatform.sets.map((setGroup) => {
                    const isSetOpen = Boolean(openSets[setGroup.set_id])
                    const barColor =
                      setGroup.is_base_game
                        ? activePlatform.platform === "xbox"
                          ? "bg-green-500"
                          : "bg-info-500"
                        : "bg-purple-500"

                    return (
                      <div
                        key={setGroup.set_id}
                        className="overflow-hidden rounded-md border border-bg-border bg-bg-card"
                      >
                        <button
                          type="button"
                          aria-expanded={isSetOpen}
                          onClick={() => toggleSet(setGroup.set_id)}
                          className="flex w-full flex-col gap-1.5 px-3 py-2 text-left hover:bg-bg-elevated focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-purple-400"
                        >
                          <div className="flex w-full items-center justify-between gap-2">
                            <span className="inline-flex min-w-0 items-center gap-1.5 text-xs font-semibold text-text-primary">
                              {isSetOpen ? (
                                <ChevronDown className="h-3.5 w-3.5 shrink-0 text-text-muted" aria-hidden="true" />
                              ) : (
                                <ChevronRight className="h-3.5 w-3.5 shrink-0 text-text-muted" aria-hidden="true" />
                              )}
                              <AchievementEmblem
                                name={setGroup.is_base_game ? "steam-ribbon-base" : "steam-ribbon-dlc"}
                                size={16}
                              />
                              <span className="truncate">{setGroup.set_name}</span>
                              <span
                                className={cn(
                                  "shrink-0 rounded border px-1.5 py-0.5 text-2xs font-medium",
                                  setGroup.is_base_game
                                    ? "border-info-400/40 bg-info-500/15 text-info-200"
                                    : "border-purple-400/40 bg-purple-500/15 text-purple-200",
                                )}
                              >
                                {setGroup.is_base_game ? "Base" : "DLC"}
                              </span>
                            </span>
                            <span className="shrink-0 text-2xs tabular-nums text-text-muted">
                              {setGroup.unlocked} / {setGroup.total} ({Math.round(setGroup.completion_pct)}%)
                            </span>
                          </div>
                          <div className="h-1.5 w-full overflow-hidden rounded-full bg-bg-elevated">
                            <div
                              className={cn("h-full transition-all", barColor)}
                              style={{ width: `${Math.min(100, setGroup.completion_pct)}%` }}
                            />
                          </div>
                        </button>

                        {isSetOpen && (
                          <ul className="divide-y divide-bg-border/60 border-t border-bg-border">
                            {setGroup.achievements.map((row) => (
                              <AchievementRowItem
                                key={row.id}
                                row={row}
                                platform={activePlatform.platform}
                              />
                            ))}
                          </ul>
                        )}
                      </div>
                    )
                  })}
                </div>
              ) : (
                <div className="space-y-2">
                  <div className="flex items-center gap-1.5" role="group" aria-label="Filter achievements">
                    {(["all", "unlocked", "locked"] as FlatFilter[]).map((mode) => (
                      <button
                        key={mode}
                        type="button"
                        aria-pressed={flatFilter === mode}
                        onClick={() => setFlatFilter(mode)}
                        className={cn(
                          "rounded-full border px-2.5 py-0.5 text-2xs font-medium capitalize transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-purple-400",
                          flatFilter === mode
                            ? "border-purple-400/60 bg-purple-500/20 text-purple-100"
                            : "border-bg-border bg-bg-card text-text-muted hover:text-text-secondary",
                        )}
                      >
                        {mode}
                      </button>
                    ))}
                  </div>
                  {filteredFlatRows.length === 0 ? (
                    <p className="py-2 text-xs text-text-muted">No achievements match this filter.</p>
                  ) : (
                    <ul className="divide-y divide-bg-border/60 overflow-hidden rounded-md border border-bg-border bg-bg-card">
                      {filteredFlatRows.map((row) => (
                        <AchievementRowItem
                          key={row.id}
                          row={row}
                          platform={activePlatform.platform}
                        />
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  )
}

function AchievementRowItem({
  row,
  platform,
}: {
  row: AchievementRowDetail
  platform: HubPlatform
}) {
  return (
    <li
      className={cn(
        "flex items-center gap-2.5 px-3 py-2 text-xs",
        !row.unlocked && "opacity-70",
      )}
    >
      <div className="flex h-7 w-7 shrink-0 items-center justify-center overflow-hidden rounded border border-bg-border bg-bg-elevated">
        {row.icon_url ? (
          <img src={row.icon_url} alt="" aria-hidden="true" className="h-full w-full object-cover" />
        ) : row.trophy_type && ["platinum", "gold", "silver", "bronze"].includes(row.trophy_type) ? (
          <AchievementEmblem
            name={`psn-${row.trophy_type}` as "psn-platinum" | "psn-gold" | "psn-silver" | "psn-bronze"}
            size={20}
          />
        ) : row.unlocked ? (
          <Trophy
            className={cn("h-3.5 w-3.5", platform === "xbox" ? "text-green-400" : "text-warning-400")}
            aria-hidden="true"
          />
        ) : (
          <Lock className="h-3.5 w-3.5 text-text-muted" aria-hidden="true" />
        )}
      </div>

      <div className="min-w-0 flex-1">
        <p className="truncate font-medium text-text-primary">{row.name}</p>
        {row.unlocked && row.unlocked_at && (
          <p className="text-2xs text-text-muted">{formatLocalDate(row.unlocked_at)}</p>
        )}
      </div>

      <div className="flex shrink-0 items-center gap-1.5 tabular-nums">
        {row.points != null && row.points > 0 && (
          <span
            className={cn(
              "rounded border px-1.5 py-0.5 text-2xs font-medium",
              platform === "xbox"
                ? "border-green-500/30 bg-green-600/15 text-green-300"
                : "border-bg-border bg-bg-elevated text-text-secondary",
            )}
          >
            {platform === "xbox" ? `${row.points} G` : `${row.points} pts`}
          </span>
        )}
        {row.rarity_pct != null && (
          <span
            className={cn(
              "rounded border px-1.5 py-0.5 text-2xs font-medium",
              row.is_rare
                ? "border-warning-500/40 bg-warning-500/15 text-warning-200"
                : "border-bg-border bg-bg-elevated text-text-muted",
            )}
          >
            {formatPct(row.rarity_pct)}
          </span>
        )}
      </div>
    </li>
  )
}
