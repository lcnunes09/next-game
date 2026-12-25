"use client"

import { useState } from "react"
import { ThumbsDown, ThumbsUp } from "lucide-react"
import { Button } from "@/components/ui/button"
import type { ChatGameRef } from "@/types"

export interface ChatFeedbackBody {
  turn_id: number
  rating?: 1 | -1
  correction?: string
  correction_game_id?: number
}

const MAX_NOTE = 500

/**
 * Thumbs and a "this is wrong" note under an assistant answer. They are kept
 * on this computer only and are never read back into an answer; they exist so
 * the chat's quality can be measured. Shows nothing when the answer was not
 * saved (learning off, or an error), since there is then nothing to rate.
 */
export function AnswerFeedback({
  turnId,
  games = [],
  onSend,
}: {
  turnId?: number | null
  games?: ChatGameRef[]
  onSend: (body: ChatFeedbackBody) => Promise<void>
}) {
  const [done, setDone] = useState(false)
  const [open, setOpen] = useState(false)
  const [note, setNote] = useState("")
  const [gameId, setGameId] = useState("")
  const [failed, setFailed] = useState<"error" | "off" | null>(null)
  const [busy, setBusy] = useState(false)

  if (turnId == null) return null

  async function submit(body: ChatFeedbackBody) {
    setBusy(true)
    setFailed(null)
    try {
      await onSend(body)
      setDone(true)
    } catch (err) {
      // 409: the player turned learning off since this answer was shown.
      setFailed((err as { status?: number } | null)?.status === 409 ? "off" : "error")
    } finally {
      setBusy(false)
    }
  }

  if (failed === "off") {
    return <p role="alert" className="mt-2 text-xs text-text-muted">Chat learning is turned off, so this was not saved. Turn it on with `next-game data chat on`.</p>
  }

  if (done) return <p className="mt-2 text-xs text-text-muted">Thanks, noted. It stays on this computer.</p>

  return (
    <div className="mt-2">
      <div className="flex items-center gap-1">
        <Button size="sm" variant="ghost" aria-label="Good answer" disabled={busy} onClick={() => submit({ turn_id: turnId, rating: 1 })}>
          <ThumbsUp className="h-3.5 w-3.5" />
        </Button>
        <Button size="sm" variant="ghost" aria-label="Poor answer" disabled={busy} onClick={() => submit({ turn_id: turnId, rating: -1 })}>
          <ThumbsDown className="h-3.5 w-3.5" />
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
          This is wrong
        </Button>
      </div>
      {open && (
        <form
          className="mt-2 space-y-2"
          onSubmit={(e) => {
            e.preventDefault()
            const text = note.trim()
            if (!text) return
            void submit({
              turn_id: turnId,
              rating: -1,
              correction: text,
              ...(gameId ? { correction_game_id: Number(gameId) } : {}),
            })
          }}
        >
          <p className="text-xs text-text-muted">Your note stays on this computer. It is never used to change an answer.</p>
          <label className="block text-xs text-text-secondary">
            What is wrong?
            <textarea
              value={note}
              onChange={(e) => setNote(e.target.value)}
              maxLength={MAX_NOTE}
              rows={2}
              className="mt-1 w-full rounded-md border border-bg-border bg-bg-surface p-2 text-sm text-text-primary"
            />
          </label>
          {games.length > 0 && (
            <label className="block text-xs text-text-secondary">
              Which game was it about? (optional)
              <select
                value={gameId}
                onChange={(e) => setGameId(e.target.value)}
                className="mt-1 w-full rounded-md border border-bg-border bg-bg-surface p-2 text-sm text-text-primary"
              >
                <option value="">None</option>
                {games.map((g) => (
                  <option key={g.game_id} value={g.game_id}>{g.name}</option>
                ))}
              </select>
            </label>
          )}
          <Button type="submit" size="sm" disabled={busy || !note.trim()}>Send note</Button>
        </form>
      )}
      {failed === "error" && <p role="alert" className="mt-1 text-xs text-danger-400">That could not be saved. Try again.</p>}
    </div>
  )
}
