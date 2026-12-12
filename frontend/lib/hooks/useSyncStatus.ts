"use client"

import { useCallback, useEffect, useState } from "react"
import { getSyncStatus, type SyncStatus } from "@/lib/api"
import { isBusy } from "@/lib/syncSources"

const POLL_MS = 5000

/** Sync status for the sources card: polls only while something is syncing or loading. */
export function useSyncStatus(intervalMs: number = POLL_MS) {
  const [status, setStatus] = useState<SyncStatus | null>(null)

  const refresh = useCallback(async () => {
    try {
      setStatus(await getSyncStatus())
    } catch {
      // Transient failure: keep showing the last known status.
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    getSyncStatus()
      .then((next) => { if (!cancelled) setStatus(next) })
      .catch(() => {})
    return () => { cancelled = true }
  }, [])

  const busy = isBusy(status)
  useEffect(() => {
    if (!busy) return
    const id = setInterval(() => void refresh(), intervalMs)
    return () => clearInterval(id)
  }, [busy, intervalMs, refresh])

  return { status, refresh }
}
