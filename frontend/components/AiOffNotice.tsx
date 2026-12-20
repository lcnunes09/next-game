import { Bot } from "lucide-react"

/**
 * Shown where an AI feature would be while the AI is turned off
 * (`next-game ai off`). One wording everywhere, so it is easy to recognise
 * and to change.
 */
export function AiOffNotice({ feature }: { feature: string }) {
  return (
    <div className="flex items-start gap-3 rounded-xl border border-border bg-bg-card p-4 text-sm text-text-muted">
      <Bot className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
      <p>
        AI is turned off, so {feature} is paused. Everything else works as usual. To use it,
        run <code className="text-text-primary">next-game ai on</code> on the computer that runs the app.
      </p>
    </div>
  )
}
