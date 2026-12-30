"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import { Database, Loader2, CheckCircle2, AlertTriangle, Play, XCircle } from "lucide-react"
import { Button } from "@/components/ui/button"
import {
  getMasterDbStatus,
  startMasterDbIngestion,
  cancelMasterDbIngestion,
  type MasterDbStatus,
} from "@/lib/api"

/** Poll cadence: responsive while ingesting, relaxed when there is nothing to watch. */
const POLL_RUNNING_MS = 2000
const POLL_IDLE_MS = 8000

function formatDuration(ms: number): string {
  const totalSeconds = Math.max(0, Math.round(ms / 1000))
  const minutes = Math.floor(totalSeconds / 60)
  const seconds = totalSeconds % 60
  return minutes > 0 ? `${minutes}m ${seconds}s` : `${seconds}s`
}

export function MasterDatabaseSection() {
  const [status, setStatus] = useState<MasterDbStatus | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Live timer + throughput estimate, derived from what we actually observe
  const [elapsedMs, setElapsedMs] = useState(0)
  const runStartedAt = useRef<number | null>(null)
  const firstSample = useRef<{ at: number; percentage: number } | null>(null)
  const [etaMs, setEtaMs] = useState<number | null>(null)

  const runningRef = useRef(false)

  const loadStatus = useCallback(async () => {
    try {
      const s = await getMasterDbStatus()
      setStatus(s)
      runningRef.current = s.status === "in_progress"
      setError(null)

      if (s.status === "in_progress") {
        const now = Date.now()
        if (runStartedAt.current === null) runStartedAt.current = now
        const percentage = s.progress?.percentage ?? 0

        // Estimate from the rate we have measured, not from a guessed total —
        // we may have started watching midway through a run.
        if (firstSample.current === null) {
          firstSample.current = { at: now, percentage }
        } else {
          const gained = percentage - firstSample.current.percentage
          const took = now - firstSample.current.at
          if (gained > 0 && took > 0) {
            setEtaMs(((100 - percentage) / gained) * took)
          }
        }
      } else {
        runStartedAt.current = null
        firstSample.current = null
        setEtaMs(null)
      }
      return s
    } catch (err) {
      console.error("Failed to load master DB status:", err)
      runningRef.current = false
      setError(err instanceof Error ? err.message : "Failed to load status")
      // Set a fallback status so UI doesn't hang
      setStatus({
        total_games: 0,
        status: "unknown",
        progress: null,
      })
      return null
    }
  }, [])

  // Poll for as long as the panel is mounted. Gating this on the last known
  // status is what previously let the panel freeze on a stale snapshot: if that
  // snapshot said "idle", polling never started and nothing ever corrected it.
  useEffect(() => {
    let cancelled = false
    let timer: ReturnType<typeof setTimeout>

    const tick = async () => {
      await loadStatus()
      if (cancelled) return
      timer = setTimeout(tick, runningRef.current ? POLL_RUNNING_MS : POLL_IDLE_MS)
    }
    tick()

    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [loadStatus])

  // Tick the elapsed clock every second so the panel visibly advances between polls
  useEffect(() => {
    if (status?.status !== "in_progress") {
      setElapsedMs(0)
      return
    }
    const id = setInterval(() => {
      setElapsedMs(runStartedAt.current ? Date.now() - runStartedAt.current : 0)
    }, 1000)
    return () => clearInterval(id)
  }, [status?.status])

  async function handleStart() {
    setLoading(true)
    setError(null)
    
    try {
      const result = await startMasterDbIngestion()
      
      // Refresh either way — "already running" is still a live run we should
      // start showing progress for, not an error to sit on.
      await loadStatus()
      if (result.status === "already_running") {
        setError("Ingestion was already running — showing its progress below.")
      }
    } catch {
      setError("Failed to start ingestion")
    } finally {
      setLoading(false)
    }
  }

  async function handleCancel() {
    setLoading(true)
    setError(null)
    
    try {
      await cancelMasterDbIngestion()
      await loadStatus()
    } catch {
      setError("Failed to cancel ingestion")
    } finally {
      setLoading(false)
    }
  }

  if (!status) {
    return (
      <div className="flex items-center gap-2 text-sm text-text-muted">
        <Loader2 className="h-4 w-4 animate-spin" />
        Loading master database status…
      </div>
    )
  }

  const isRunning = status.status === "in_progress"
  const isComplete = status.status === "complete"
  const isFailed = status.status === "failed"
  const isHeldBack = status.status === "held_back"
  const isIdle = status.status === "idle"

  const percentage = status.progress?.percentage ?? 0

  return (
    <div className="space-y-6">
      {/* Stats */}
      <section className="rounded-xl border border-bg-border bg-bg-surface p-6">
        <div className="flex items-start justify-between gap-4 mb-4">
          <div>
            <h3 className="text-lg font-semibold text-text-primary flex items-center gap-2">
              <Database className="h-5 w-5 text-purple-400" />
              Master Game Database
            </h3>
            <p className="text-sm text-text-muted mt-1">
              Curated collection of high-quality games from all platforms (up to ~10,000) for discover recommendations
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4">
          {/* Total games */}
          <div className="flex items-center justify-between py-3 border-b border-border/30">
            <span className="text-sm text-text-secondary">Total games in database</span>
            <span className="text-lg font-semibold text-text-primary">
              {status.total_games.toLocaleString()}
            </span>
          </div>

          {/* Status indicator */}
          <div className="flex items-start justify-between gap-4 py-3">
            <div className="flex-1 min-w-0">
              <div className="space-y-2">
                {/* Status message */}
                <div className="flex items-center gap-2 text-sm">
                  {isRunning && (
                    <>
                      <span className="relative flex h-2.5 w-2.5 shrink-0">
                        <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-info-400 opacity-75" />
                        <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-info-500" />
                      </span>
                      <span className="text-text-primary font-medium">
                        Ingesting batch {status.progress?.current_batch}/{status.progress?.total_batches}
                      </span>
                      <span className="text-text-muted">
                        ({status.progress?.games_ingested.toLocaleString()} games added)
                      </span>
                    </>
                  )}
                  {isComplete && (
                    <>
                      <CheckCircle2 className="h-4 w-4 text-green-400" />
                      <span className="text-text-primary">
                        Master database complete — {status.total_games.toLocaleString()} curated games ready for recommendations
                      </span>
                    </>
                  )}
                  {isFailed && (
                    <>
                      <XCircle className="h-4 w-4 text-danger-400" />
                      <span className="text-text-primary">
                        Last ingestion failed. Click Resume to retry from the last completed batch.
                      </span>
                    </>
                  )}
                  {isIdle && status.total_games === 0 && (
                    <>
                      <AlertTriangle className="h-4 w-4 text-warning-400" />
                      <span className="text-text-primary">
                        Master database is empty. Click Start to begin importing curated games from IGDB (takes ~3-4 minutes).
                      </span>
                    </>
                  )}
                  {isHeldBack && (
                    <>
                      <AlertTriangle className="h-4 w-4 text-warning-400" />
                      <span className="text-text-primary">
                        Paused by IGDB rate limit — will resume automatically once the limit resets.
                      </span>
                    </>
                  )}
                  {isIdle && status.total_games > 0 && status.total_games < 5000 && (
                    <>
                      <AlertTriangle className="h-4 w-4 text-warning-400" />
                      <span className="text-text-primary">
                        Ingestion incomplete ({status.total_games.toLocaleString()} games so far). Resumes automatically in the background, or click Resume now.
                      </span>
                    </>
                  )}
                  {isIdle && status.total_games >= 5000 && (
                    <>
                      <CheckCircle2 className="h-4 w-4 text-green-400" />
                      <span className="text-text-primary">
                        Master database ready — {status.total_games.toLocaleString()} games available for recommendations
                      </span>
                    </>
                  )}
                </div>

                {/* Progress bar */}
                {isRunning && status.progress && (
                  <div className="space-y-1.5">
                    <div
                      className="h-2 w-full rounded-full bg-bg-elevated overflow-hidden"
                      role="progressbar"
                      aria-valuenow={Math.round(percentage)}
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-label="Master database ingestion progress"
                    >
                      <div
                        className="relative h-full bg-info-500 transition-all duration-500 ease-out"
                        style={{ width: `${Math.max(percentage, 2)}%` }}
                      >
                        {/* Keeps moving between polls, so a slow batch never looks stalled */}
                        <div className="absolute inset-0 animate-pulse bg-linear-to-r from-transparent via-white/30 to-transparent" />
                      </div>
                    </div>
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-text-muted">
                      <span className="font-medium text-info-300 tabular-nums">
                        {percentage.toFixed(1)}%
                      </span>
                      <span className="tabular-nums">{formatDuration(elapsedMs)} elapsed</span>
                      {etaMs !== null && etaMs > 0 && (
                        <span className="tabular-nums">~{formatDuration(etaMs)} left</span>
                      )}
                      <span>can be paused and resumed at any time</span>
                    </div>
                  </div>
                )}

                {/* Error message */}
                {error && (
                  <div className="flex items-center gap-2 text-sm text-danger-400">
                    <XCircle className="h-4 w-4" />
                    {error}
                  </div>
                )}
              </div>
            </div>

            {/* Action buttons */}
            <div className="flex items-center gap-2 shrink-0">
              {isRunning && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={handleCancel}
                  disabled={loading}
                >
                  Cancel
                </Button>
              )}
              {(isIdle || isFailed || isHeldBack) && (
                <Button
                  size="sm"
                  onClick={handleStart}
                  disabled={loading || isComplete}
                  className="gap-1.5"
                >
                  {loading ? (
                    <><Loader2 className="h-3.5 w-3.5 animate-spin" />Starting…</>
                  ) : (
                    <><Play className="h-3.5 w-3.5" />{status.total_games > 0 ? "Resume" : "Start"}</>
                  )}
                </Button>
              )}
            </div>
          </div>
        </div>
      </section>

      {/* Info panel */}
      <section className="rounded-lg border border-info-600/20 bg-info-600/5 px-4 py-3">
        <div className="flex items-start gap-3">
          <Database className="h-4 w-4 text-info-400 mt-0.5 shrink-0" />
          <div className="space-y-1 text-xs text-info-200/80">
            <p className="font-medium text-info-300">About the Master Database</p>
            <ul className="space-y-0.5 list-disc list-inside">
              <li>Up to ~10,000 curated games from all platforms (Steam, PlayStation, Xbox, Nintendo, PC)</li>
              <li>Quality filters: rating ≥60, rating_count ≥10, must have cover image</li>
              <li>Excludes adult content (no erotic themes)</li>
              <li>Ingestion takes ~3-4 minutes and can be paused/resumed at any time</li>
              <li>Progress is preserved across application restarts and resumes automatically when IGDB rate limits allow</li>
            </ul>
          </div>
        </div>
      </section>
    </div>
  )
}
