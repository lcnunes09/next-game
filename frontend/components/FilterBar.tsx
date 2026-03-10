"use client"

import { Search, SlidersHorizontal, X } from "lucide-react"
import { Input } from "@/components/ui/input"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"

export interface FilterState {
  search: string
  status: string
  sort_by: "playtime" | "name" | "rating" | "last_played"
}

interface FilterBarProps {
  filters: FilterState
  onChange: (filters: FilterState) => void
  totalCount: number
}

const STATUS_TABS = [
  { value: "", label: "All" },
  { value: "played", label: "Played" },
  { value: "playing", label: "Playing" },
  { value: "backlog", label: "Backlog" },
]

const SORT_OPTIONS: { value: FilterState["sort_by"]; label: string }[] = [
  { value: "playtime", label: "Playtime" },
  { value: "name", label: "Name" },
  { value: "rating", label: "Rating" },
  { value: "last_played", label: "Last Played" },
]

export function FilterBar({ filters, onChange, totalCount }: FilterBarProps) {
  function set<K extends keyof FilterState>(key: K, value: FilterState[K]) {
    onChange({ ...filters, [key]: value })
  }

  return (
    <div className="space-y-3">
      {/* Search + sort */}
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
              onClick={() => set("search", "")}
              className="absolute right-2 top-1/2 -translate-y-1/2 text-text-muted hover:text-text-primary"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>

        <div className="flex items-center gap-1 rounded-md border border-bg-border bg-bg-elevated p-1">
          <SlidersHorizontal className="h-3.5 w-3.5 text-text-muted ml-1" />
          <select
            value={filters.sort_by}
            onChange={(e) => set("sort_by", e.target.value as FilterState["sort_by"])}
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

      {/* Status tabs + count */}
      <div className="flex items-center justify-between">
        <div className="flex gap-1">
          {STATUS_TABS.map(({ value, label }) => (
            <button
              key={value}
              onClick={() => set("status", value)}
              className={cn(
                "rounded-md px-3 py-1 text-sm transition-all duration-200",
                filters.status === value
                  ? value === "played"
                    ? "bg-green-500/15 text-green-400 border border-green-500/25"
                    : value === "playing"
                    ? "bg-purple-600/15 text-purple-300 border border-purple-600/25"
                    : "bg-bg-elevated text-text-primary border border-bg-border"
                  : "text-text-muted hover:text-text-secondary"
              )}
            >
              {label}
            </button>
          ))}
        </div>
        <span className="text-xs text-text-muted">{totalCount} games</span>
      </div>
    </div>
  )
}
