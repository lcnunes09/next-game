"use client"

import { useId, useMemo, useState } from "react"
import { ArrowLeftRight, AlertTriangle, Loader2, Merge, Search } from "lucide-react"
import { toast } from "sonner"
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { ApiError, mergeLibraryGames } from "@/lib/api"
import { formatPlaytime } from "@/lib/utils"
import { platformConfig, platformsOf } from "@/lib/platforms"
import type { LibraryMergeResponse, UserGame } from "@/types"

interface MergeGameDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  currentGame: UserGame
  libraryGames: UserGame[]
  onMerged: (survivor: LibraryMergeResponse, loserName?: string) => void
}

interface ParsedConflict {
  platformLabel: string | null
  loserIds: string[]
  winnerIds: string[]
  fallbackMessage: string
}

const CONFLICT_MESSAGE_RE =
  /owned separately on ([a-z0-9_-]+):\s*\[([^\]]*)\]\s+and\s+\[([^\]]*)\]/i

function parseIdList(raw: string): string[] {
  return raw
    .split(",")
    .map((item) => item.trim().replace(/^['"]|['"]$/g, ""))
    .filter(Boolean)
}

function extractConflictMessage(raw: string): string {
  const fallback =
    "Both entries appear to be separate purchases on the same platform. Confirm to merge them anyway."
  if (!raw || /^API error(\s+\d+)?:\s*$/.test(raw)) return fallback
  const jsonStart = raw.indexOf("{")
  if (jsonStart !== -1) {
    try {
      const parsed = JSON.parse(raw.slice(jsonStart)) as { detail?: { message?: string } | string }
      if (typeof parsed.detail === "string" && parsed.detail.trim()) return parsed.detail
      if (parsed.detail && typeof parsed.detail === "object" && parsed.detail.message) {
        return parsed.detail.message
      }
    } catch {
      // Fall through to returning the raw string if it is not JSON.
    }
  }
  return raw
}

function parseConflictDetails(raw: string): ParsedConflict {
  const fallbackMessage = extractConflictMessage(raw)
  const match = CONFLICT_MESSAGE_RE.exec(fallbackMessage)
  if (!match) {
    return { platformLabel: null, loserIds: [], winnerIds: [], fallbackMessage }
  }
  const [, platform, rawLoserIds, rawWinnerIds] = match
  const loserIds = parseIdList(rawLoserIds)
  const winnerIds = parseIdList(rawWinnerIds)
  if (loserIds.length === 0 || winnerIds.length === 0) {
    return { platformLabel: null, loserIds: [], winnerIds: [], fallbackMessage }
  }
  return {
    platformLabel: platformConfig(platform)?.label ?? platform,
    loserIds,
    winnerIds,
    fallbackMessage,
  }
}

function summarizeGame(ug: UserGame): string {
  const parts: string[] = []
  const plats = platformsOf(ug)
    .map((p) => platformConfig(p)?.label ?? p)
    .join(", ")
  if (plats) parts.push(plats)
  if (ug.playtime_minutes > 0) parts.push(formatPlaytime(ug.playtime_minutes))
  if (ug.achievement_count > 0) {
    parts.push(`${ug.achievement_unlocked}/${ug.achievement_count} trophies`)
  }
  return parts.join(" · ") || "No synced stats yet"
}

export function MergeGameDialog({
  open,
  onOpenChange,
  currentGame,
  libraryGames,
  onMerged,
}: MergeGameDialogProps) {
  const conflictAckId = useId()
  const [query, setQuery] = useState("")
  const [otherGameId, setOtherGameId] = useState<number | null>(null)
  const [keepCurrent, setKeepCurrent] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [conflict, setConflict] = useState<ParsedConflict | null>(null)
  const [conflictAcknowledged, setConflictAcknowledged] = useState(false)

  const candidates = useMemo(() => {
    const q = query.trim().toLowerCase()
    const others = libraryGames.filter((ug) => ug.game.id !== currentGame.game.id && ug.in_library !== false)
    const filtered = q
      ? others.filter((ug) => ug.game.name.toLowerCase().includes(q))
      : others
    return filtered.slice(0, 12)
  }, [libraryGames, currentGame.game.id, query])

  const selectedOther = useMemo(
    () => libraryGames.find((ug) => ug.game.id === otherGameId) ?? null,
    [libraryGames, otherGameId]
  )

  const winner = keepCurrent ? currentGame : selectedOther
  const loser = keepCurrent ? selectedOther : currentGame

  function clearConflict() {
    setConflict(null)
    setConflictAcknowledged(false)
  }

  function resetAndClose(nextOpen: boolean) {
    if (!nextOpen) {
      setQuery("")
      setOtherGameId(null)
      setKeepCurrent(true)
      clearConflict()
    }
    onOpenChange(nextOpen)
  }

  async function handleConfirmMerge(allowConflict: boolean) {
    if (!winner || !loser) return
    setSubmitting(true)
    try {
      const survivor = await mergeLibraryGames({
        winner_game_id: winner.game.id,
        loser_game_id: loser.game.id,
        allow_same_platform_conflict: allowConflict,
      })
      toast.success(`Merged "${loser.game.name}" into "${survivor.game.name}"`)
      onMerged(survivor, loser.game.name)
      resetAndClose(false)
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setConflict(parseConflictDetails(err.message))
        setConflictAcknowledged(false)
      } else {
        toast.error("Failed to merge games")
      }
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={resetAndClose}>
      <DialogContent className="max-w-lg p-6">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Merge className="h-4 w-4 text-purple-400" aria-hidden="true" />
            Merge duplicate game
          </DialogTitle>
          <DialogDescription>
            Combine two library entries for the same game into one. Your ratings, notes,
            reviews, playtime history, and platform copies are preserved.
          </DialogDescription>
        </DialogHeader>

        <div className="mt-4 space-y-4">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-text-muted" aria-hidden="true" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search another game in your library…"
              aria-label="Search another game in your library"
              className="w-full rounded-lg border border-bg-border bg-bg-elevated py-2 pl-9 pr-3 text-sm text-text-primary placeholder:text-text-muted focus:outline-none focus:ring-1 focus:ring-purple-500"
            />
          </div>

          <div className="max-h-48 overflow-y-auto rounded-lg border border-bg-border bg-bg-elevated/40 divide-y divide-bg-border/50">
            {candidates.length === 0 ? (
              <p className="p-3 text-xs text-text-muted">No matching games found.</p>
            ) : (
              candidates.map((ug) => {
                const selected = ug.game.id === otherGameId
                return (
                  <button
                    key={ug.game.id}
                    type="button"
                    onClick={() => {
                      setOtherGameId(ug.game.id)
                      clearConflict()
                    }}
                    className={`w-full px-3 py-2 text-left transition-colors ${
                      selected
                        ? "bg-purple-600/20 text-text-primary"
                        : "hover:bg-bg-elevated text-text-secondary"
                    }`}
                  >
                    <p className="text-sm font-medium text-text-primary truncate">{ug.game.name}</p>
                    <p className="text-xs text-text-muted truncate">{summarizeGame(ug)}</p>
                  </button>
                )
              })
            )}
          </div>

          {selectedOther && winner && loser && (
            <div className="space-y-2 rounded-lg border border-bg-border bg-bg-elevated/60 p-3">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-text-secondary">Merge preview</span>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    setKeepCurrent((v) => !v)
                    clearConflict()
                  }}
                  className="h-7 gap-1 text-xs"
                >
                  <ArrowLeftRight className="h-3 w-3" aria-hidden="true" />
                  Swap keep / merge
                </Button>
              </div>
              <div className="space-y-1 text-xs">
                <p>
                  <span className="font-semibold text-green-400">Keep:</span>{" "}
                  <span className="text-text-primary">{winner.game.name}</span>{" "}
                  <span className="text-text-muted">({summarizeGame(winner)})</span>
                </p>
                <p>
                  <span className="font-semibold text-warning-400">Merge into it:</span>{" "}
                  <span className="text-text-primary">{loser.game.name}</span>{" "}
                  <span className="text-text-muted">({summarizeGame(loser)})</span>
                </p>
              </div>
            </div>
          )}

          {conflict && (
            <div
              role="alert"
              className="space-y-2.5 rounded-lg border border-warning-500/30 bg-warning-500/10 p-3 text-xs text-warning-200"
            >
              <div className="flex items-start gap-2">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning-400" aria-hidden="true" />
                {conflict.platformLabel ? (
                  <div className="space-y-1.5">
                    <p className="font-medium text-warning-100">
                      These entries appear to be separate purchases on {conflict.platformLabel}.
                    </p>
                    <ul className="space-y-1 text-warning-200/90">
                      <li>
                        <span className="font-semibold text-green-300">Keep ({winner?.game.name}):</span>{" "}
                        <span className="font-mono">{conflict.winnerIds.join(", ")}</span>
                      </li>
                      <li>
                        <span className="font-semibold text-warning-300">Merge into it ({loser?.game.name}):</span>{" "}
                        <span className="font-mono">{conflict.loserIds.join(", ")}</span>
                      </li>
                    </ul>
                  </div>
                ) : (
                  <span>{conflict.fallbackMessage}</span>
                )}
              </div>
              <label
                htmlFor={conflictAckId}
                className="flex cursor-pointer items-start gap-2 rounded border border-warning-500/20 bg-warning-500/5 px-2.5 py-2 text-warning-100"
              >
                <input
                  id={conflictAckId}
                  type="checkbox"
                  checked={conflictAcknowledged}
                  onChange={(e) => setConflictAcknowledged(e.target.checked)}
                  className="mt-0.5 h-3.5 w-3.5 shrink-0 accent-warning-400"
                />
                <span>
                  I understand these are separate entries on{" "}
                  {conflict.platformLabel ?? "this platform"} and merging deletes one.
                </span>
              </label>
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-1">
            <Button type="button" variant="outline" size="sm" onClick={() => resetAndClose(false)}>
              Cancel
            </Button>
            {conflict ? (
              <Button
                type="button"
                size="sm"
                disabled={!conflictAcknowledged || submitting || !winner || !loser}
                onClick={() => handleConfirmMerge(true)}
                className="gap-1.5"
              >
                {submitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                Merge anyway
              </Button>
            ) : (
              <Button
                type="button"
                size="sm"
                disabled={submitting || !winner || !loser}
                onClick={() => handleConfirmMerge(false)}
                className="gap-1.5"
              >
                {submitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                Merge games
              </Button>
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
