"use client"

import { useCallback, useEffect, useId, useState } from "react"
import { History, Loader2, RotateCcw } from "lucide-react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Badge } from "@/components/ui/badge"
import { SectionHeader } from "@/components/ui/section-header"
import {
  ApiError,
  getRecentMerges,
  undoLibraryMerge,
  updateProfile,
  type UserProfile,
} from "@/lib/api"
import { formatLocalDate } from "@/lib/utils"
import type { MergeHistoryEntry } from "@/types"

const MIN_RETENTION_DAYS = 0
const MAX_RETENTION_DAYS = 3650

function parseStrictInt(raw: string): number | null {
  const trimmed = raw.trim()
  if (!/^\d+$/.test(trimmed)) return null
  return Number.parseInt(trimmed, 10)
}

function extractUndoErrorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    const jsonStart = err.message.indexOf("{")
    if (jsonStart !== -1) {
      try {
        const parsed = JSON.parse(err.message.slice(jsonStart)) as {
          detail?: string | { message?: string }
        }
        if (typeof parsed.detail === "string" && parsed.detail.trim()) {
          return parsed.detail
        }
        if (parsed.detail && typeof parsed.detail === "object" && parsed.detail.message) {
          return parsed.detail.message
        }
      } catch {
        // Fall through to generic message
      }
    }
    if (err.status === 409) {
      return "Could not undo this merge because of a conflict with current library data."
    }
  }
  return "Failed to undo merge."
}

interface MergeHistorySettingsCardProps {
  profile: UserProfile
  onSaved: (updated: UserProfile) => void
}

/**
 * Recent manual merges with one-click Undo and configurable snapshot retention
 * (see specs/merge-safety-and-undo.md Phase 3).
 */
export function MergeHistorySettingsCard({ profile, onSaved }: MergeHistorySettingsCardProps) {
  const retentionId = useId()
  const savedRetention = profile.merge_history_retention_days ?? 90

  const [retentionInput, setRetentionInput] = useState(String(savedRetention))
  const [savingRetention, setSavingRetention] = useState(false)
  const [saveState, setSaveState] = useState<"idle" | "saved" | "error">("idle")

  const [merges, setMerges] = useState<MergeHistoryEntry[]>([])
  const [loadingMerges, setLoadingMerges] = useState(true)
  const [undoingId, setUndoingId] = useState<number | null>(null)

  useEffect(() => {
    setRetentionInput(String(profile.merge_history_retention_days ?? 90))
  }, [profile.merge_history_retention_days])

  const loadMerges = useCallback(async () => {
    setLoadingMerges(true)
    try {
      const rows = await getRecentMerges({ includeUndone: true, limit: 20 })
      setMerges(Array.isArray(rows) ? rows : [])
    } catch {
      setMerges([])
    } finally {
      setLoadingMerges(false)
    }
  }, [])

  useEffect(() => {
    void loadMerges()
  }, [loadMerges])

  const parsedRetention = parseStrictInt(retentionInput)
  const retentionValid =
    parsedRetention !== null &&
    parsedRetention >= MIN_RETENTION_DAYS &&
    parsedRetention <= MAX_RETENTION_DAYS
  const isDirty = parsedRetention !== savedRetention

  async function handleSaveRetention() {
    if (!retentionValid || parsedRetention === null) return
    setSavingRetention(true)
    setSaveState("idle")
    try {
      const updated = await updateProfile({ merge_history_retention_days: parsedRetention })
      onSaved(updated)
      setSaveState("saved")
    } catch {
      setSaveState("error")
    } finally {
      setSavingRetention(false)
    }
  }

  async function handleUndo(entry: MergeHistoryEntry) {
    setUndoingId(entry.id)
    try {
      await undoLibraryMerge(entry.id)
      toast.success(`Restored "${entry.loser_name}" and "${entry.winner_name}"`)
      await loadMerges()
    } catch (err) {
      toast.error(extractUndoErrorMessage(err))
    } finally {
      setUndoingId(null)
    }
  }

  return (
    <Card className="p-6 space-y-5">
      <div>
        <SectionHeader icon={History} title="Recent Merges" className="mb-2" />
        <p className="text-sm text-text-muted">
          Manual merges keep a restorable snapshot so you can undo an accidental merge. Post-merge
          edits to the surviving game are preserved when you undo.
        </p>
      </div>

      {/* Retention setting */}
      <div className="space-y-1.5 border-b border-bg-border pb-4">
        <label htmlFor={retentionId} className="block text-sm font-medium text-text-primary">
          Merge history retention (days)
        </label>
        <div className="flex flex-wrap items-center gap-3">
          <Input
            id={retentionId}
            type="number"
            min={MIN_RETENTION_DAYS}
            max={MAX_RETENTION_DAYS}
            value={retentionInput}
            onChange={(e) => {
              setRetentionInput(e.target.value)
              setSaveState("idle")
            }}
            aria-invalid={!retentionValid}
            className="w-28"
          />
          <Button
            size="sm"
            onClick={handleSaveRetention}
            disabled={!retentionValid || !isDirty || savingRetention}
          >
            {savingRetention && <Loader2 className="h-3.5 w-3.5 mr-1.5 animate-spin" />}
            Save
          </Button>
          {saveState === "saved" && (
            <span className="text-xs text-green-400">Saved</span>
          )}
          {saveState === "error" && (
            <span className="text-xs text-danger-400">Failed to save</span>
          )}
        </div>
        <p className="text-xs text-text-muted">
          Default: 90 days. Set to 0 to never prune merge snapshots.
        </p>
        {!retentionValid && (
          <p role="alert" className="text-xs text-danger-400">
            Enter a whole number between 0 and 3650 days.
          </p>
        )}
      </div>

      {/* Recent merge rows */}
      {loadingMerges ? (
        <div className="flex items-center gap-2 text-sm text-text-muted">
          <Loader2 className="h-4 w-4 animate-spin" />
          Loading recent merges…
        </div>
      ) : merges.length === 0 ? (
        <p className="text-sm text-text-muted">No recent merges recorded yet.</p>
      ) : (
        <ul className="divide-y divide-bg-border">
          {merges.map((entry) => (
            <li
              key={entry.id}
              className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0 last:pb-0"
            >
              <div className="min-w-0 space-y-1">
                <p className="text-sm text-text-primary">
                  <span className="font-medium">{entry.loser_name}</span>
                  <span className="mx-1.5 text-text-muted">→</span>
                  <span className="font-medium">{entry.winner_name}</span>
                </p>
                <div className="flex flex-wrap items-center gap-2 text-xs text-text-muted">
                  {entry.created_at && <span>{formatLocalDate(entry.created_at)}</span>}
                  <Badge variant="outline" className="text-2xs capitalize">
                    {entry.merge_source}
                  </Badge>
                  {entry.undone_at && (
                    <Badge variant="secondary" className="text-2xs">
                      Undone
                    </Badge>
                  )}
                </div>
              </div>

              {entry.can_undo && !entry.undone_at && (
                <Button
                  size="sm"
                  variant="outline"
                  disabled={undoingId === entry.id}
                  onClick={() => handleUndo(entry)}
                >
                  {undoingId === entry.id ? (
                    <Loader2 className="h-3.5 w-3.5 mr-1.5 animate-spin" />
                  ) : (
                    <RotateCcw className="h-3.5 w-3.5 mr-1.5" />
                  )}
                  Undo
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}
