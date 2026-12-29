"use client"

import { useEffect, useId, useState } from "react"
import { AlertTriangle, CheckCircle2, Clock } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { SectionHeader } from "@/components/ui/section-header"
import { cn } from "@/lib/utils"
import {
  getAutoPausePreview,
  updateProfile,
  type AutoPausePreview,
  type UserProfile,
} from "@/lib/api"

const MIN_ACTIVE_DAYS = 1
const MAX_ACTIVE_DAYS = 90
const MIN_PAUSE_MONTHS = 1
const MAX_PAUSE_MONTHS = 24

function parseStrictInt(raw: string): number | null {
  const trimmed = raw.trim()
  if (!/^\d+$/.test(trimmed)) return null
  return Number.parseInt(trimmed, 10)
}

interface ActivitySettingsCardProps {
  profile: UserProfile
  onSaved: (updated: UserProfile) => void
}

/**
 * Activity window & opt-in auto-pause configuration (see specs/active-status.md).
 * Fetches a read-only server preview as settings change so the user sees how
 * many games will move to Paused or stay skipped before saving.
 */
export function ActivitySettingsCard({ profile, onSaved }: ActivitySettingsCardProps) {
  const activeDaysId = useId()
  const pauseMonthsId = useId()

  const savedDays = profile.active_window_days ?? 7
  const savedEnabled = profile.auto_pause_enabled ?? false
  const savedMonths = profile.auto_pause_months ?? 2
  const savedRequireOther = profile.auto_pause_require_other_game ?? true

  const [activeWindowDays, setActiveWindowDays] = useState(String(savedDays))
  const [autoPauseEnabled, setAutoPauseEnabled] = useState(savedEnabled)
  const [autoPauseMonths, setAutoPauseMonths] = useState(String(savedMonths))
  const [requireOtherGame, setRequireOtherGame] = useState(savedRequireOther)

  const [preview, setPreview] = useState<AutoPausePreview | null>(null)
  const [previewVersion, setPreviewVersion] = useState(0)
  const [saving, setSaving] = useState(false)
  const [saveState, setSaveState] = useState<"idle" | "saved" | "error">("idle")

  useEffect(() => {
    setActiveWindowDays(String(profile.active_window_days ?? 7))
    setAutoPauseEnabled(profile.auto_pause_enabled ?? false)
    setAutoPauseMonths(String(profile.auto_pause_months ?? 2))
    setRequireOtherGame(profile.auto_pause_require_other_game ?? true)
  }, [
    profile.active_window_days,
    profile.auto_pause_enabled,
    profile.auto_pause_months,
    profile.auto_pause_require_other_game,
  ])

  const parsedDays = parseStrictInt(activeWindowDays)
  const parsedMonths = parseStrictInt(autoPauseMonths)

  const daysValid =
    parsedDays !== null && parsedDays >= MIN_ACTIVE_DAYS && parsedDays <= MAX_ACTIVE_DAYS
  const monthsValid =
    parsedMonths !== null && parsedMonths >= MIN_PAUSE_MONTHS && parsedMonths <= MAX_PAUSE_MONTHS
  const isValid = daysValid && monthsValid

  const isDirty =
    parsedDays !== savedDays ||
    autoPauseEnabled !== savedEnabled ||
    parsedMonths !== savedMonths ||
    requireOtherGame !== savedRequireOther

  useEffect(() => {
    if (!isValid || parsedDays === null || parsedMonths === null) return
    let live = true
    getAutoPausePreview({
      auto_pause_enabled: autoPauseEnabled,
      auto_pause_months: parsedMonths,
      auto_pause_require_other_game: requireOtherGame,
      active_window_days: parsedDays,
    })
      .then((result) => {
        if (live) setPreview(result)
      })
      .catch(() => {
        if (live) setPreview(null)
      })
    return () => {
      live = false
    }
  }, [autoPauseEnabled, parsedDays, parsedMonths, requireOtherGame, isValid, previewVersion])

  async function handleSave() {
    if (!isValid || parsedDays === null || parsedMonths === null) return
    setSaving(true)
    setSaveState("idle")
    try {
      const updated = await updateProfile({
        active_window_days: parsedDays,
        auto_pause_enabled: autoPauseEnabled,
        auto_pause_months: parsedMonths,
        auto_pause_require_other_game: requireOtherGame,
      })
      onSaved(updated)
      setPreviewVersion((v) => v + 1)
      setSaveState("saved")
    } catch {
      setSaveState("error")
    } finally {
      setSaving(false)
    }
  }

  return (
    <Card className="p-6 space-y-5">
      <div>
        <SectionHeader icon={Clock} title="Activity & Auto-Pause" className="mb-2" />
        <p className="text-sm text-text-muted">
          Choose how recently a game must be played to count as{" "}
          <strong className="text-text-primary">Actively Playing</strong>, and optionally pause
          stale games automatically. Auto-paused games stay unlocked, so playing them again moves
          them back to Playing.
        </p>
      </div>

      {/* Actively Playing window */}
      <div className="space-y-1.5">
        <label htmlFor={activeDaysId} className="block text-sm font-medium text-text-primary">
          Actively Playing window (days)
        </label>
        <div className="flex items-center gap-3">
          <Input
            id={activeDaysId}
            type="number"
            min={MIN_ACTIVE_DAYS}
            max={MAX_ACTIVE_DAYS}
            value={activeWindowDays}
            onChange={(e) => {
              setActiveWindowDays(e.target.value)
              setSaveState("idle")
            }}
            aria-invalid={!daysValid}
            className="w-24"
          />
          <span className="text-xs text-text-muted">
            1 to 90 days (default: 7).
          </span>
        </div>
        {!daysValid && (
          <p role="alert" className="text-xs text-danger-400">
            Enter a whole number between 1 and 90 days.
          </p>
        )}
      </div>

      {/* Auto-pause main toggle */}
      <div className="flex items-start justify-between gap-4 border-t border-bg-border pt-4">
        <div className="space-y-1">
          <p className="text-sm font-medium text-text-primary">
            Automatically pause inactive games
          </p>
          <p className="text-xs text-text-muted">
            Off by default. When enabled, unlocked Playing games untouched past the cutoff move to
            Paused (never changes manually locked statuses or hidden games).
          </p>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={autoPauseEnabled}
          aria-label="Automatically pause inactive games"
          onClick={() => {
            setAutoPauseEnabled((prev) => !prev)
            setSaveState("idle")
          }}
          className={cn(
            "relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200",
            autoPauseEnabled ? "bg-purple-600" : "bg-bg-elevated",
          )}
        >
          <span
            className={cn(
              "pointer-events-none inline-block h-4 w-4 rounded-full bg-white shadow transform transition-transform duration-200",
              autoPauseEnabled ? "translate-x-4" : "translate-x-0",
            )}
          />
        </button>
      </div>

      {/* Auto-pause rules (only shown when enabled) */}
      {autoPauseEnabled && (
        <div className="space-y-4 rounded-lg border border-bg-border bg-bg-base p-4">
          <div className="space-y-1.5">
            <label htmlFor={pauseMonthsId} className="block text-sm font-medium text-text-primary">
              Pause after (months without playing)
            </label>
            <div className="flex items-center gap-3">
              <Input
                id={pauseMonthsId}
                type="number"
                min={MIN_PAUSE_MONTHS}
                max={MAX_PAUSE_MONTHS}
                value={autoPauseMonths}
                onChange={(e) => {
                  setAutoPauseMonths(e.target.value)
                  setSaveState("idle")
                }}
                aria-invalid={!monthsValid}
                className="w-24"
              />
              <span className="text-xs text-text-muted">
                1 to 24 months (30 days per month).
              </span>
            </div>
            {!monthsValid && (
              <p role="alert" className="text-xs text-danger-400">
                Enter a whole number between 1 and 24 months.
              </p>
            )}
          </div>

          <div className="flex items-start justify-between gap-4 border-t border-bg-border pt-4">
            <div className="space-y-1">
              <p className="text-sm font-medium text-text-primary">
                Only if already playing another game
              </p>
              <p className="text-xs text-text-muted">
                Prevents a break from gaming from pausing your whole list — requires at least one
                other game played within the same {parsedMonths ?? savedMonths}-month window.
              </p>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={requireOtherGame}
              aria-label="Only auto-pause if already playing another game"
              onClick={() => {
                setRequireOtherGame((prev) => !prev)
                setSaveState("idle")
              }}
              className={cn(
                "relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200",
                requireOtherGame ? "bg-purple-600" : "bg-bg-elevated",
              )}
            >
              <span
                className={cn(
                  "pointer-events-none inline-block h-4 w-4 rounded-full bg-white shadow transform transition-transform duration-200",
                  requireOtherGame ? "translate-x-4" : "translate-x-0",
                )}
              />
            </button>
          </div>
        </div>
      )}

      {/* Live preview */}
      {preview && isValid && parsedDays !== null && parsedMonths !== null && (
        <div className="space-y-1.5 rounded-lg border border-bg-border bg-bg-elevated/40 px-4 py-3 text-xs text-text-secondary">
          <p>
            <strong className="text-text-primary">{preview.active_count}</strong>{" "}
            {preview.active_count === 1 ? "game" : "games"} played in the last{" "}
            {parsedDays} {parsedDays === 1 ? "day" : "days"}.
          </p>
          {autoPauseEnabled ? (
            <>
              {preview.would_pause > 0 ? (
                <p>
                  <strong className="text-text-primary">{preview.would_pause}</strong>{" "}
                  Playing {preview.would_pause === 1 ? "game" : "games"} will move to Paused.
                </p>
              ) : requireOtherGame && !preview.has_recent_other_game ? (
                <p>
                  No other game played in the last {parsedMonths}{" "}
                  {parsedMonths === 1 ? "month" : "months"}, so nothing will auto-pause right now.
                </p>
              ) : (
                <p>No Playing games would move to Paused right now.</p>
              )}
              {preview.skipped_no_date > 0 && (
                <p className="flex items-center gap-1.5 text-warning-300">
                  <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-warning-400" />
                  <span>
                    {preview.skipped_no_date} Playing{" "}
                    {preview.skipped_no_date === 1 ? "game has" : "games have"} no last-played date
                    and will stay untouched.
                  </span>
                </p>
              )}
            </>
          ) : (
            preview.would_resume > 0 && (
              <p>
                <strong className="text-text-primary">{preview.would_resume}</strong>{" "}
                auto-paused {preview.would_resume === 1 ? "game" : "games"} will return to Playing
                (manually paused games stay untouched).
              </p>
            )
          )}
        </div>
      )}

      {/* Save bar */}
      <div className="flex flex-wrap items-center gap-3">
        <Button size="sm" onClick={handleSave} disabled={!isDirty || saving || !isValid}>
          {saving ? "Saving…" : "Save"}
        </Button>
        {saveState === "saved" && (
          <span role="status" className="inline-flex items-center gap-1 text-sm text-green-400">
            <CheckCircle2 className="h-4 w-4" />
            Saved
          </span>
        )}
        {saveState === "error" && (
          <span role="alert" className="text-sm text-danger-400">
            Could not save. Please try again.
          </span>
        )}
      </div>
    </Card>
  )
}
