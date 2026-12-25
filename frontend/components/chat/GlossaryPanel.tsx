"use client"

import { useState } from "react"
import { Trash2 } from "lucide-react"
import { Button } from "@/components/ui/button"

export interface GlossaryEntryRow {
  id: number
  phrase: string
  kind: string
  target_label: string | null
  state: string
}

/**
 * The words the player has taught the chat, with a way to remove each one.
 * Everything here stays on this computer; with chat learning turned off the
 * saved words are not used and none are added.
 */
export function GlossaryPanel({
  enabled,
  entries,
  onDelete,
}: {
  enabled: boolean
  entries: GlossaryEntryRow[]
  onDelete: (id: number) => Promise<void>
}) {
  const [failed, setFailed] = useState(false)

  async function remove(id: number) {
    setFailed(false)
    try {
      await onDelete(id)
    } catch {
      setFailed(true)
    }
  }

  return (
    <div className="space-y-3 text-sm text-text-secondary">
      {!enabled && (
        <p className="rounded-md border border-bg-border bg-bg-surface p-2 text-xs">
          Chat learning is turned off, so saved words are not used and new ones are not saved. Turn it on with{" "}
          <code>next-game data chat on</code>.
        </p>
      )}
      {entries.length === 0 ? (
        <p>Nothing saved yet. When the chat does not recognise a word, it will offer to remember what it means.</p>
      ) : (
        <ul className="space-y-2">
          {entries.map((e) => (
            <li key={e.id} className="flex items-center justify-between gap-2 rounded-md border border-bg-border p-2">
              <span>
                <strong className="text-text-primary">{e.phrase}</strong> means{" "}
                <span className="text-text-primary">{e.target_label}</span> <span className="text-xs">({e.kind})</span>
                {e.state === "no_longer_matches" && <span className="ml-2 text-xs text-warning-400">no longer matches your library</span>}
              </span>
              <Button size="sm" variant="ghost" aria-label={`Remove ${e.phrase}`} onClick={() => remove(e.id)}>
                <Trash2 className="h-3.5 w-3.5" />
              </Button>
            </li>
          ))}
        </ul>
      )}
      {failed && <p role="alert" className="text-xs text-danger-400">That could not be removed. Try again.</p>}
    </div>
  )
}
