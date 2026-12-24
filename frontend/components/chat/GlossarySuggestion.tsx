"use client"

import { useEffect, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import type { ChatGameRef } from "@/types"

export interface GlossaryOptions {
  genres: string[]
  statuses: string[]
  platforms: string[]
}

export interface GlossaryEntryBody {
  phrase: string
  kind: "genre" | "status" | "platform" | "game"
  target?: string
  game_id?: number
}

type Kind = GlossaryEntryBody["kind"]

/** The plain message of a refused entry, from the backend's error body. */
function refusalMessage(err: unknown): string {
  const text = err instanceof Error ? err.message : ""
  const start = text.indexOf("{")
  if (start >= 0) {
    try {
      const detail = (JSON.parse(text.slice(start)) as { detail?: { message?: string } }).detail
      if (detail?.message) return detail.message
    } catch {
      /* fall through to the generic message */
    }
  }
  return "That could not be saved. Try again."
}

/**
 * Offered under an answer when the chat did not recognise a word the player
 * used ("deckbuilder"). Nothing is saved until the player picks what the word
 * means and presses Save; the choices are things the chat already understands,
 * never free text, and a nickname can only point at a game the answer named.
 */
export function GlossarySuggestion({
  word,
  games = [],
  loadOptions,
  onSave,
  onDone,
}: {
  word?: string | null
  games?: ChatGameRef[]
  loadOptions: () => Promise<GlossaryOptions>
  onSave: (body: GlossaryEntryBody) => Promise<void>
  /** Called once the player saved the word or said no thanks, so it is not offered again. */
  onDone?: () => void
}) {
  const [open, setOpen] = useState(false)
  const [dismissed, setDismissed] = useState(false)
  const [saved, setSaved] = useState<string | null>(null)
  const [options, setOptions] = useState<GlossaryOptions | null>(null)
  const [kind, setKind] = useState<Kind>("genre")
  const [target, setTarget] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const firstField = useRef<HTMLSelectElement>(null)

  useEffect(() => {
    if (open) firstField.current?.focus()
  }, [open])

  function dismiss() {
    setDismissed(true)
    onDone?.()
  }

  if (saved) return <p role="status" className="mt-2 text-xs text-text-muted">Remembered. I will understand &ldquo;{saved}&rdquo; from now on.</p>
  if (!word || dismissed) return null

  async function start() {
    setOpen(true)
    setError(null)
    try {
      setOptions(await loadOptions())
    } catch {
      setError("The choices could not be loaded. Try again.")
    }
  }

  const choices: { value: string; label: string }[] =
    kind === "genre" ? (options?.genres ?? []).map((g) => ({ value: g, label: g }))
    : kind === "status" ? (options?.statuses ?? []).map((s) => ({ value: s, label: s }))
    : kind === "platform" ? (options?.platforms ?? []).map((p) => ({ value: p, label: p }))
    : games.map((g) => ({ value: String(g.game_id), label: g.name }))

  async function save() {
    if (!target || !word) return
    setBusy(true)
    setError(null)
    try {
      await onSave(kind === "game" ? { phrase: word, kind, game_id: Number(target) } : { phrase: word, kind, target })
      setSaved(word)
      onDone?.()
    } catch (err) {
      setError(refusalMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="mt-3 rounded-lg border border-bg-border bg-bg-surface p-3 text-xs text-text-secondary">
      <p>I didn&apos;t recognise &ldquo;<strong>{word}</strong>&rdquo;. Want me to remember what it means? It stays on this computer.</p>
      {!open ? (
        <div className="mt-2 flex gap-2">
          <Button size="sm" onClick={start}>Remember it</Button>
          <Button size="sm" variant="ghost" onClick={dismiss}>No thanks</Button>
        </div>
      ) : (
        <form className="mt-2 space-y-2" onSubmit={(e) => { e.preventDefault(); void save() }}>
          <label className="block">
            Kind
            <select ref={firstField} value={kind} onChange={(e) => { setKind(e.target.value as Kind); setTarget("") }}
              className="mt-1 w-full rounded-md border border-bg-border bg-bg-card p-2 text-sm text-text-primary">
              <option value="genre">A genre or tag</option>
              <option value="status">A status</option>
              <option value="platform">A platform</option>
              {games.length > 0 && <option value="game">A game from this answer</option>}
            </select>
          </label>
          <label className="block">
            &ldquo;{word}&rdquo; means
            <select value={target} onChange={(e) => setTarget(e.target.value)}
              className="mt-1 w-full rounded-md border border-bg-border bg-bg-card p-2 text-sm text-text-primary">
              <option value="">Choose…</option>
              {choices.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
            </select>
          </label>
          <div className="flex gap-2">
            <Button type="submit" size="sm" disabled={busy || !target}>Save</Button>
            <Button type="button" size="sm" variant="ghost" onClick={dismiss}>No thanks</Button>
          </div>
        </form>
      )}
      {error && (
        <div role="alert" className="mt-2 text-danger-400">
          <p>{error}</p>
          {!options && <Button type="button" size="sm" variant="ghost" onClick={start}>Try again</Button>}
        </div>
      )}
    </div>
  )
}
