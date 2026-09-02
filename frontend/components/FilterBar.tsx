"use client"

import { Search, SlidersHorizontal, X, Star } from "lucide-react"
import { Input } from "@/components/ui/input"
import { cn } from "@/lib/utils"
import { STATUS_CONFIG } from "@/lib/statuses"
import type { GameStatus, SortBy } from "@/types"

export interface FilterState {
  search: string
  status: GameStatus | ""
  sort_by: SortBy
  favorites_only: boolean
  /** "" means every platform. */
  platform: string
}

interface FilterBarProps {
  filters: FilterState
  onChange: (filters: FilterState) => void
  totalCount: number
  /** Which status tabs to show; defaults to all if omitted */
  visibleStatuses?: GameStatus[]
  /**
   * Platform and subscription tabs worth offering (a Library game can match
   * either kind). Derived from the library by the caller — a tab for
   * something you have not linked/subscribed to would always return
   * nothing. One tab is not a choice, so the row only appears from two.
   */
  availablePlatforms?: { value: string; label: string; activeClass: string }[]
}

const SORT_OPTIONS: { value: SortBy; label: string }[] = [
  { value: "last_played", label: "Last Played" },
  { value: "playtime",    label: "Playtime" },
  { value: "name",        label: "Name" },
  { value: "rating",      label: "Rating" },
]

export function FilterBar({ filters, onChange, totalCount, visibleStatuses, availablePlatforms = [] }: FilterBarProps) {
  function set<K extends keyof FilterState>(key: K, value: FilterState[K]) {
    onChange({ ...filters, [key]: value })
  }

  function toggleFavorites() {
    onChange({ ...filters, favorites_only: !filters.favorites_only, status: "" })
  }

  const tabs = [
    { value: "" as const, label: "All", activeClass: "bg-bg-elevated text-text-primary border border-bg-border" },
    ...STATUS_CONFIG.filter((s) =>
      !visibleStatuses || visibleStatuses.includes(s.value)
    ).map((s) => ({ value: s.value as GameStatus | "", label: s.label, activeClass: s.activeClass })),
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

        <div className="flex items-center gap-1 rounded-md border border-bg-border bg-bg-elevated p-1">
          <SlidersHorizontal className="h-3.5 w-3.5 text-text-muted ml-1 shrink-0" />
          <select
            value={filters.sort_by}
            onChange={(e) => set("sort_by", e.target.value as SortBy)}
            aria-label="Sort games"
            className="bg-transparent text-sm text-text-secondary border-none outline-none cursor-pointer pr-1"
          >
            {SORT_OPTIONS.map(({ value, label }) => (
              <option key={value} value={value} className="bg-bg-card">
                {label}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="flex items-center justify-between gap-2">
        <div className="flex flex-wrap gap-1">
          {/* Favorites toggle */}
          <button
            onClick={toggleFavorites}
            className={cn(
              "flex items-center gap-1 rounded-md px-3 py-1 text-sm transition-all duration-200",
              filters.favorites_only
                ? "bg-warning-500/15 text-warning-300 border border-warning-500/25"
                : "text-text-muted hover:text-text-secondary"
            )}
          >
            <Star className={cn("h-3 w-3", filters.favorites_only && "fill-warning-300")} />
            Favorites
          </button>

          {/* Status tabs — hidden when favorites_only is active */}
          {!filters.favorites_only && tabs.map(({ value, label, activeClass }) => (
            <button
              key={value}
              onClick={() => set("status", value)}
              className={cn(
                "rounded-md px-3 py-1 text-sm transition-all duration-200",
                filters.status === value
                  ? activeClass
                  : "text-text-muted hover:text-text-secondary"
              )}
            >
              {label}
            </button>
          ))}
        </div>
        <span className="text-xs text-text-muted shrink-0">{totalCount} games</span>
      </div>

      {availablePlatforms.length > 1 && (
        <div className="flex flex-wrap items-center gap-1">
          <span className="mr-1 text-xs text-text-muted">Platform</span>
          <button
            onClick={() => set("platform", "")}
            aria-pressed={filters.platform === ""}
            // The status row has its own "All"; without this they are two
            // buttons with the same accessible name.
            aria-label="All platforms"
            className={cn(
              "rounded-md px-3 py-1 text-sm transition-all duration-200",
              filters.platform === ""
                ? "bg-bg-elevated text-text-primary border border-bg-border"
                : "text-text-muted hover:text-text-secondary"
            )}
          >
            All
          </button>
          {availablePlatforms.map((platform) => (
            <button
              key={platform.value}
              onClick={() => set("platform", platform.value)}
              aria-pressed={filters.platform === platform.value}
              className={cn(
                "rounded-md px-3 py-1 text-sm transition-all duration-200",
                filters.platform === platform.value
                  ? platform.activeClass
                  : "text-text-muted hover:text-text-secondary"
              )}
            >
              {platform.label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
