"use client"

import { Search, SlidersHorizontal, X, Star, Target } from "lucide-react"
import { PlatformGlyph } from "@/components/PlatformGlyph"
import { Input } from "@/components/ui/input"
import { SegmentedControl, type SegmentedItem } from "@/components/ui/segmented-control"
import { cn } from "@/lib/utils"
import { ACTIVE_FILTER_CONFIG, STATUS_CONFIG, type VisibleCategoryKey } from "@/lib/statuses"
import type { LibraryStatusFilter, SortBy } from "@/types"

export interface FilterState {
  search: string
  status: LibraryStatusFilter
  sort_by: SortBy
  favorites_only: boolean
  trophy_hunt_only: boolean
  /** "" means every platform. */
  platform: string
}

interface FilterBarProps {
  filters: FilterState
  onChange: (filters: FilterState) => void
  totalCount: number
  /** Which status tabs to show; defaults to all if omitted */
  visibleStatuses?: VisibleCategoryKey[]
  /** Live count for the Actively Playing tab (derived from last_played). */
  activeCount?: number
  /** Live count for the Trophy Hunt filter pill. */
  trophyHuntCount?: number
  /**
   * Platform and subscription tabs worth offering (a Library game can match
   * either kind). Derived from the library by the caller — a tab for
   * something you have not linked/subscribed to would always return
   * nothing. One tab is not a choice, so the row only appears from two.
   */
  availablePlatforms?: { value: string; label: string; activeClass: string; icon?: string; suffix?: string }[]
}

const SORT_OPTIONS: { value: SortBy; label: string }[] = [
  { value: "last_played", label: "Last Played" },
  { value: "playtime",    label: "Playtime" },
  { value: "name",        label: "Name" },
  { value: "rating",      label: "Rating" },
]

export function FilterBar({ filters, onChange, totalCount, visibleStatuses, activeCount, trophyHuntCount, availablePlatforms = [] }: FilterBarProps) {
  function set<K extends keyof FilterState>(key: K, value: FilterState[K]) {
    onChange({ ...filters, [key]: value })
  }

  function toggleFavorites() {
    onChange({ ...filters, favorites_only: !filters.favorites_only, trophy_hunt_only: false, status: "" })
  }

  function toggleTrophyHunt() {
    onChange({ ...filters, trophy_hunt_only: !filters.trophy_hunt_only, favorites_only: false, status: "" })
  }

  const showActive = !visibleStatuses || visibleStatuses.includes(ACTIVE_FILTER_CONFIG.value)
  const statusItems: SegmentedItem[] = [
    { value: "", label: "All", activeClass: "bg-bg-elevated text-text-primary border-bg-border" },
    ...(showActive
      ? [{
          value: ACTIVE_FILTER_CONFIG.value,
          label: ACTIVE_FILTER_CONFIG.label,
          activeClass: ACTIVE_FILTER_CONFIG.activeClass,
          count: activeCount,
        }]
      : []),
    ...STATUS_CONFIG.filter((s) =>
      !visibleStatuses || visibleStatuses.includes(s.value)
    ).map((s) => ({ value: s.value as string, label: s.label, activeClass: s.activeClass })),
  ]
  const platformItems: SegmentedItem[] = [
    { value: "", label: "All", ariaLabel: "All platforms", activeClass: "bg-bg-elevated text-text-primary border-bg-border" },
    ...availablePlatforms.map((p) => ({
      value: p.value,
      label: p.label,
      activeClass: p.activeClass,
      icon: p.icon ? <PlatformGlyph config={{ label: p.label, icon: p.icon, suffix: p.suffix }} decorative /> : undefined,
    })),
  ]

  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-text-muted" />
          <Input
            value={filters.search}
            onChange={(e) => set("search", e.target.value)}
            placeholder="Search your library…"
            className="pl-9"
          />
          {filters.search && (
            <button
              aria-label="Clear search"
              onClick={() => set("search", "")}
              className="absolute right-2 top-1/2 -translate-y-1/2 text-text-muted hover:text-text-primary"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>

        <div className="flex items-center gap-1 rounded-md border border-bg-border bg-bg-elevated p-1 max-md:min-h-11 max-md:py-0">
          <SlidersHorizontal className="h-3.5 w-3.5 text-text-muted ml-1 shrink-0" />
          <select
            value={filters.sort_by}
            onChange={(e) => set("sort_by", e.target.value as SortBy)}
            aria-label="Sort games"
            className="bg-transparent text-sm text-text-secondary border-none outline-none cursor-pointer pr-1 max-md:self-stretch"
          >
            {SORT_OPTIONS.map(({ value, label }) => (
              <option key={value} value={value} className="bg-bg-card">
                {label}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between sm:gap-2">
        <div className="flex flex-wrap gap-1">
          {/* Favorites toggle */}
          <button
            onClick={toggleFavorites}
            className={cn(
              "flex items-center gap-1 rounded-md px-3 py-1 max-md:min-h-11 text-sm transition-all duration-200",
              filters.favorites_only
                ? "bg-warning-500/15 text-warning-300 border border-warning-500/25"
                : "text-text-muted hover:text-text-secondary"
            )}
          >
            <Star className={cn("h-3 w-3", filters.favorites_only && "fill-warning-300")} />
            Favorites
          </button>

          {/* Trophy Hunt toggle */}
          <button
            type="button"
            aria-pressed={filters.trophy_hunt_only}
            onClick={toggleTrophyHunt}
            className={cn(
              "flex items-center gap-1 rounded-md px-3 py-1 max-md:min-h-11 text-sm transition-all duration-200",
              filters.trophy_hunt_only
                ? "bg-warning-500/15 text-warning-300 border border-warning-500/25"
                : "text-text-muted hover:text-text-secondary"
            )}
          >
            <Target className="h-3 w-3" aria-hidden="true" />
            Trophy Hunt
            {typeof trophyHuntCount === "number" && (
              <span className="ml-0.5 text-xs tabular-nums opacity-80">{trophyHuntCount}</span>
            )}
          </button>

          {/* Status tabs — hidden when favorites_only or trophy_hunt_only is active */}
          {!filters.favorites_only && !filters.trophy_hunt_only && (
            <SegmentedControl
              semantics="filter"
              variant="bare"
              size="sm"
              label="Status"
              items={statusItems}
              value={filters.status}
              onChange={(v) => set("status", v as LibraryStatusFilter)}
              // Wraps with the Favorites toggle in the shared flex-wrap row
              // above, rather than scrolling on its own — an
              // `overflow-x-auto` flex child won't actually shrink/scroll
              // without `min-w-0`, and a silent scroll is easy to miss here.
              className="flex-wrap overflow-visible"
            />
          )}
        </div>
        <span className="text-xs text-text-muted sm:shrink-0">{totalCount} games</span>
      </div>

      {availablePlatforms.length > 1 && (
        <div className="flex flex-wrap items-center gap-1">
          <span className="mr-1 text-xs text-text-muted">Platform</span>
          <SegmentedControl
            semantics="filter"
            variant="bare"
            size="sm"
            label="Platform"
            items={platformItems}
            value={filters.platform}
            onChange={(v) => set("platform", v)}
            className="flex-wrap overflow-visible"
          />
        </div>
      )}
    </div>
  )
}
