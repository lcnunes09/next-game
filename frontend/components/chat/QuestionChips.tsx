import type { ChatChip } from "@/lib/api"

/**
 * Tap-to-answer buttons under a clarifying question (specs/grounded-chat-picks.md,
 * section 5). The backend writes each chip from the player's own library;
 * tapping one sends its `message` like any typed answer, and typing a free
 * answer always works too. They are only offered under the latest question,
 * and not while an answer is on its way.
 */
export function QuestionChips({ chips, disabled, onPick }: {
  chips?: ChatChip[]
  disabled?: boolean
  onPick: (message: string) => void
}) {
  if (!chips || chips.length === 0) return null
  return (
    <div role="group" aria-label="Quick answers" className="mt-3 flex flex-wrap gap-2">
      {chips.map((chip) => (
        <button
          key={chip.label}
          type="button"
          disabled={disabled}
          onClick={() => onPick(chip.message)}
          className="min-h-11 max-w-full break-words rounded-lg border border-bg-border bg-bg-card px-3 text-xs text-text-secondary transition-colors hover:border-purple-600/30 hover:text-text-primary disabled:opacity-50"
        >
          {chip.label}
        </button>
      ))}
    </div>
  )
}
