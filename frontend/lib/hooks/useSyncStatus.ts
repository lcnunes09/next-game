"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import { getSyncStatus, type SyncStatus } from "@/lib/api"
import { isBusy } from "@/lib/syncSources"

const POLL_MS = 5000

interface UseSyncStatusOptions {
  /** Keeps polling while the caller knows a sync is running that the status has not reported yet. */
  active?: boolean
  /** Called once each time a source that was syncing is no longer syncing. */
  onSourceSettled?: () => void
}

const hasSyncingSource = (status: SyncStatus | null) =>
  (status?.sources ?? []).some((s) => s.status === "syncing")

/** Sync status for the sources card: polls only while something is syncing or loading. */
export function useSyncStatus(intervalMs: number = POLL_MS, options: UseSyncStatusOptions = {}) {
  const { active = false, onSourceSettled } = options
  const [status, setStatus] = useState<SyncStatus | null>(null)
  const settled = useRef(onSourceSettled)
  const previous = useRef<SyncStatus | null>(null)
  const mounted = useRef(true)
  const inFlight = useRef<Promise<void> | null>(null)

  const load = useCallback(() => {
    const request = (async () => {
      try {
        const next = await getSyncStatus()
        if (mounted.current) setStatus(next)
      } catch {
        // Transient failure: the card keeps showing the last known status.
      }
    })().finally(() => { inFlight.current = null })
    inFlight.current = request
    return request
  }, [])

  /** An explicit refresh waits for any request already running, so its result is never older than the call. */
  const refresh = useCallback(async () => {
    if (inFlight.current) await inFlight.current
    await load()
  }, [load])

  /** A poll tick is skipped while a request is pending, so slow responses never overlap. */
  const tick = useCallback(() => {
    if (!inFlight.current) void load()
  }, [load])

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => { settled.current = onSourceSettled }, [onSourceSettled])

  useEffect(() => {
    if (hasSyncingSource(previous.current) && !hasSyncingSource(status)) settled.current?.()
    previous.current = status
  }, [status])

  const busy = active || isBusy(status)
  useEffect(() => {
    if (!busy) return
    const id = setInterval(tick, intervalMs)
    return () => clearInterval(id)
  }, [busy, intervalMs, tick])

  return { status, refresh }
}
