"use client"

import { useState } from "react"
import { cn } from "@/lib/utils"
import { Badge } from "@/components/ui/badge"
import { Card } from "@/components/ui/card"
import { ACTIVE_FILTER_CONFIG, STATUS_CONFIG, loadVisibleStatuses, saveVisibleStatuses, type VisibleCategoryKey } from "@/lib/statuses"

/** Which library status tabs are visible. Persisted in localStorage only. */
export function CategoriesTab() {
  // Lazy initializer, not an effect: this tab only ever mounts from a click, so
  // it never server-renders and localStorage is always available here.
  const [visibleStatuses, setVisibleStatuses] = useState<VisibleCategoryKey[]>(() =>
    typeof window === "undefined" ? [] : loadVisibleStatuses()
  )

  function toggleStatusVisibility(status: VisibleCategoryKey) {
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

      <Card padded={false} className="divide-y divide-bg-border">
        <div className="flex items-center justify-between px-5 py-4">
          <div className="flex items-center gap-3">
            <Badge variant="playing">{ACTIVE_FILTER_CONFIG.label}</Badge>
            <span className="text-sm text-text-muted">
              Played within your configured Actively Playing window
            </span>
          </div>

          <button
            onClick={() => toggleStatusVisibility(ACTIVE_FILTER_CONFIG.value)}
            className={cn(
              "relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200",
              visibleStatuses.includes(ACTIVE_FILTER_CONFIG.value) ? "bg-purple-600" : "bg-bg-elevated"
            )}
            role="switch"
            aria-checked={visibleStatuses.includes(ACTIVE_FILTER_CONFIG.value)}
            aria-label={`Show ${ACTIVE_FILTER_CONFIG.label} tab`}
          >
            <span
              className={cn(
                "pointer-events-none inline-block h-4 w-4 rounded-full bg-white shadow transform transition-transform duration-200",
                visibleStatuses.includes(ACTIVE_FILTER_CONFIG.value) ? "translate-x-4" : "translate-x-0"
              )}
            />
          </button>
        </div>

        {STATUS_CONFIG.map(({ value, label }) => {
          const isVisible = visibleStatuses.includes(value)
          return (
            <div key={value} className="flex items-center justify-between px-5 py-4">
              <div className="flex items-center gap-3">
                <Badge variant={value}>{label}</Badge>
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
      </Card>

      <p className="text-xs text-text-muted">
        Preferences are saved locally in your browser.
      </p>
    </section>
  )
}
