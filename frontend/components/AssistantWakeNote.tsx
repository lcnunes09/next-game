"use client"

import { AlertTriangle, Loader2 } from "lucide-react"
import { useAssistantReadiness } from "@/lib/hooks/useAssistantReadiness"

/**
 * A short note while the chat model loads after a quiet spell
 * (specs/model-lifecycle.md, Phase 2). Mount it only when the AI is on; the
 * AI-off notice covers the other case.
 *
 * Accessibility: `role="status"` announces changes politely to screen
 * readers, and every state has its own words and icon, so meaning never
 * depends on color alone. The spinner is hidden from assistive tech and
 * stops spinning for people who prefer reduced motion.
 */
export function AssistantWakeNote({ className = "" }: { className?: string }) {
  const readiness = useAssistantReadiness()
  if (readiness === "checking" || readiness === "ready") return null

  const problem = readiness === "slow" || readiness === "unavailable"
  return (
    <div
      role="status"
      className={`flex items-start gap-3 rounded-xl border border-border bg-bg-card p-3 text-sm text-text-muted ${className}`}
    >
      {problem ? (
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
      ) : (
        <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin motion-reduce:animate-none" aria-hidden="true" />
      )}
      <p>
        {readiness === "waking" && "Waking up the assistant, the first answer can take a minute."}
        {readiness === "slow" &&
          "The assistant is taking longer than usual to wake up. You can still ask; the answer may be slow."}
        {readiness === "unavailable" && (
          <>
            Can&apos;t reach the assistant right now. Run <code className="text-text-primary">next-game status</code>{" "}
            on
            the computer that runs the app to check it.
          </>
        )}
      </p>
    </div>
  )
}
