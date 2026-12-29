"use client"

import { useEffect, useState } from "react"
import { getCallUsage, type CallUsage, type CallUsageRow } from "@/lib/api"

/** What a row says about its service: a count against the cap, then how it is doing. */
export function usageState(row: CallUsageRow): string {
  if (row.state === "paused") {
    const time = row.paused_until
      ? new Date(row.paused_until).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" })
      : null
    return time ? `resting until ${time} UTC` : "resting"
  }
  if (row.state === "slowed") return "slowed down"
  if (row.state === "unknown") return "count unavailable"
  return "ok"
}

function usageCount(row: CallUsageRow): string {
  return row.calls_today === null ? "?" : `${row.calls_today} of ${row.day_cap}`
}

/**
 * One line under the platform list: how many calls each service has had today,
 * so a person (or a fork's owner) can see the app is staying inside its limits.
 * Counts only. A failed load shows nothing rather than a guess.
 */
export function CallUsageLine() {
  const [usage, setUsage] = useState<CallUsage | null>(null)

  useEffect(() => {
    let cancelled = false
    async function load() {
      try {
        const result = await getCallUsage()
        if (!cancelled && result?.services) setUsage(result)
      } catch {
        // No line is better than a wrong one.
      }
    }
    void load()
    return () => {
      cancelled = true
    }
  }, [])

  if (!usage) return null

  const resting = usage.services.filter((row) => row.state !== "ok")
  const summary =
    resting.length === 0
      ? "All services are within today's limits."
      : resting.map((row) => `${row.label}: ${usageState(row)}`).join(" · ")

  return (
    <details className="text-xs text-text-muted" data-testid="call-usage">
      <summary className="cursor-pointer select-none">Platform calls today: {summary}</summary>
      <p className="mt-2">
        These routes are unofficial, so the app paces its calls and stops at a daily cap (UTC day).
      </p>
      <ul className="mt-1 space-y-0.5">
        {usage.services.map((row) => (
          <li key={row.service} className="flex justify-between gap-4">
            <span>{row.label}</span>
            <span>
              {usageCount(row)} · {usageState(row)}
            </span>
          </li>
        ))}
      </ul>
    </details>
  )
}
