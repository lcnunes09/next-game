"use client"

import { useEffect, useState } from "react"
import { MessageSquareText } from "lucide-react"
import { Card } from "@/components/ui/card"
import { SectionHeader } from "@/components/ui/section-header"
import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"
import { getChatLearning, setChatLearning, type ChatLearningState } from "@/lib/api"

/**
 * The one switch for chat learning. The chat keeps its questions, answers and
 * thumbs on this computer only so its quality can be measured. Turning it off
 * keeps what is already saved; removing it is a command run on this computer
 * (`next-game data chat delete`), on purpose not a button here
 * (specs/cli-command-groups.md).
 */
export function ChatLearningCard() {
  const [state, setState] = useState<ChatLearningState | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveFailed, setSaveFailed] = useState(false)

  useEffect(() => {
    let live = true
    getChatLearning()
      .then((s) => live && setState(s))
      .catch(() => live && setLoadFailed(true))
    return () => {
      live = false
    }
  }, [])

  async function toggle() {
    if (!state) return
    setSaving(true)
    setSaveFailed(false)
    try {
      setState(await setChatLearning(!state.enabled))
    } catch {
      setSaveFailed(true)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Card className="p-6">
      <SectionHeader icon={MessageSquareText} title="Chat learning" />
      {loadFailed ? (
        <p className="text-sm text-text-secondary">The chat learning setting could not be loaded.</p>
      ) : !state ? (
        <Skeleton className="h-14 w-full" />
      ) : (
        <div className="space-y-3 text-sm text-text-secondary">
          <div className="flex items-start justify-between gap-4">
            <p>
              The chat keeps your questions, its answers and your thumbs on this computer only, so its quality can be measured.
              Nothing is sent anywhere. Entries older than {state.retention_months} months are removed on their own.
            </p>
            <button
              onClick={toggle}
              disabled={saving}
              role="switch"
              aria-checked={state.enabled}
              aria-label="Keep chat questions and answers for learning"
              className={cn(
                "relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 disabled:opacity-50",
                state.enabled ? "bg-purple-600" : "bg-bg-elevated",
              )}
            >
              <span
                className={cn(
                  "pointer-events-none inline-block h-4 w-4 rounded-full bg-white shadow transform transition-transform duration-200",
                  state.enabled ? "translate-x-4" : "translate-x-0",
                )}
              />
            </button>
          </div>
          <p>
            Saved now: {state.turns} answers, {state.feedback} thumbs or notes, {state.glossary} taught words.
          </p>
          {!state.enabled && <p>Learning is off. What is already saved is kept and no new answers are saved.</p>}
          {saveFailed && (
            <p role="alert" className="text-danger-400">
              The setting could not be changed. Nothing was changed.
            </p>
          )}
          <p className="text-xs">
            To delete everything that is saved, run <code>next-game data chat delete</code> in a terminal on this computer.
          </p>
        </div>
      )}
    </Card>
  )
}
