"use client"

import { useState } from "react"
import { cn } from "@/lib/utils"
import { STATUS_CONFIG, loadVisibleStatuses, saveVisibleStatuses } from "@/lib/statuses"
import type { GameStatus } from "@/types"

/** Which library status tabs are visible. Persisted in localStorage only. */
export function CategoriesTab() {
  // Lazy initializer, not an effect: this tab only ever mounts from a click, so
  // it never server-renders and localStorage is always available here.
  const [visibleStatuses, setVisibleStatuses] = useState<GameStatus[]>(() =>
    typeof window === "undefined" ? [] : loadVisibleStatuses()
  )

  function toggleStatusVisibility(status: GameStatus) {
    const next = visibleStatuses.includes(status)
      ? visibleStatuses.filter((s) => s !== status)
      : [...visibleStatuses, status]
    setVisibleStatuses(next)
    saveVisibleStatuses(next)
  }

  return (
    <section className="space-y-4">
      <p className="text-sm text-text-muted">
        Choose which categories appear as filter tabs in your library. Hidden categories
        are still tracked — games just won&apos;t show up in that tab.
      </p>

      <div className="rounded-xl border border-bg-border bg-bg-surface divide-y divide-bg-border">
        {STATUS_CONFIG.map(({ value, label, badgeClass }) => {
          const isVisible = visibleStatuses.includes(value)
          return (
            <div key={value} className="flex items-center justify-between px-5 py-4">
              <div className="flex items-center gap-3">
                <span className={cn("rounded-full border px-2.5 py-0.5 text-xs font-medium", badgeClass)}>
                  {label}
                </span>
                <span className="text-sm text-text-muted">
                  {value === "backlog" && "Games you own but haven't started"}
                  {value === "playing" && "Currently in progress"}
                  {value === "played" && "Completed (100% achievements or manually set)"}
                  {value === "paused" && "On hold — you may return"}
                  {value === "abandoned" && "Stopped playing — no plans to return"}
                </span>
              </div>

              <button
                onClick={() => toggleStatusVisibility(value)}
                className={cn(
                  "relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200",
                  isVisible ? "bg-purple-600" : "bg-bg-elevated"
                )}
                role="switch"
                aria-checked={isVisible}
              >
                <span
                  className={cn(
                    "pointer-events-none inline-block h-4 w-4 rounded-full bg-white shadow transform transition-transform duration-200",
                    isVisible ? "translate-x-4" : "translate-x-0"
                  )}
                />
              </button>
            </div>
          )
        })}
      </div>

      <p className="text-xs text-text-muted">
        Preferences are saved locally in your browser.
      </p>
    </section>
  )
}
