"use client"

import { useEffect, useState } from "react"
import { Database, Loader2, CheckCircle2, AlertTriangle, Play, XCircle } from "lucide-react"
import { Button } from "@/components/ui/button"
import {
  getMasterDbStatus,
  startMasterDbIngestion,
  cancelMasterDbIngestion,
  type MasterDbStatus,
} from "@/lib/api"

export function MasterDatabaseSection() {
  const [status, setStatus] = useState<MasterDbStatus | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Load initial status
  useEffect(() => {
    loadStatus()
  }, [])

  // Poll while in progress
  useEffect(() => {
    if (status?.status !== "in_progress") return
    
    const interval = setInterval(() => {
      loadStatus()
    }, 3000)
    
    return () => clearInterval(interval)
  }, [status?.status])

  async function loadStatus() {
    try {
      const s = await getMasterDbStatus()
      setStatus(s)
      setError(null)
    } catch (err) {
      console.error("Failed to load master DB status:", err)
      setError(err instanceof Error ? err.message : "Failed to load status")
      // Set a fallback status so UI doesn't hang
      setStatus({
        total_games: 0,
        status: "unknown",
        progress: null,
      })
    }
  }

  async function handleStart() {
    setLoading(true)
    setError(null)
    
    try {
      const result = await startMasterDbIngestion()
      
      if (result.status === "already_running") {
        setError("Ingestion is already running")
      } else {
        // Immediately reload status
        await loadStatus()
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
              Curated collection of ~5,500 high-quality games from all platforms for discover recommendations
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
                      <Loader2 className="h-4 w-4 animate-spin text-blue-400" />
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
                      <XCircle className="h-4 w-4 text-red-400" />
                      <span className="text-text-primary">
                        Last ingestion failed. Click Resume to retry from the last completed batch.
                      </span>
                    </>
                  )}
                  {isIdle && status.total_games === 0 && (
                    <>
                      <AlertTriangle className="h-4 w-4 text-amber-400" />
                      <span className="text-text-primary">
                        Master database is empty. Click Start to begin ingesting ~5,500 curated games (takes ~3-4 minutes).
                      </span>
                    </>
                  )}
                  {isIdle && status.total_games > 0 && status.total_games < 5000 && (
                    <>
                      <AlertTriangle className="h-4 w-4 text-amber-400" />
                      <span className="text-text-primary">
                        Ingestion incomplete ({status.total_games.toLocaleString()}/~5,500 games). Click Resume to continue.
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
                  <div className="space-y-1">
                    <div className="h-2 w-full rounded-full bg-bg-elevated overflow-hidden">
                      <div
                        className="h-full bg-blue-500 transition-all duration-500"
                        style={{ width: `${percentage}%` }}
                      />
                    </div>
                    <p className="text-xs text-text-muted">
                      {percentage.toFixed(1)}% complete — ingestion can be paused and resumed at any time
                    </p>
                  </div>
                )}

                {/* Error message */}
                {error && (
                  <div className="flex items-center gap-2 text-sm text-red-400">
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
              {(isIdle || isFailed) && (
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
      <section className="rounded-lg border border-blue-600/20 bg-blue-600/5 px-4 py-3">
        <div className="flex items-start gap-3">
          <Database className="h-4 w-4 text-blue-400 mt-0.5 shrink-0" />
          <div className="space-y-1 text-xs text-blue-200/80">
            <p className="font-medium text-blue-300">About the Master Database</p>
            <ul className="space-y-0.5 list-disc list-inside">
              <li>~5,500 curated games from all platforms (Steam, PlayStation, Xbox, Nintendo, PC)</li>
              <li>Quality filters: rating ≥60, rating_count ≥10, must have cover image</li>
              <li>Excludes adult content (no erotic themes)</li>
              <li>Ingestion takes ~3-4 minutes and can be paused/resumed at any time</li>
              <li>Progress is preserved across application restarts</li>
            </ul>
          </div>
        </div>
      </section>
    </div>
  )
}
