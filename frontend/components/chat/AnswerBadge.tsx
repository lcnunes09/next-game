import { ShieldCheck } from "lucide-react"

/** How the backend made an answer (ChatResponse.source). */
export type AnswerSource = "model" | "model_checked" | "facts_only" | "unreliable" | "notice"

/**
 * A short note under an assistant answer that was changed after the model
 * wrote it. Plain answers get nothing. The meaning is in the words, with an
 * icon as decoration only, so it never depends on colour.
 */
export function AnswerBadge({ source, dropped }: { source?: AnswerSource | string; dropped?: number }) {
  if (source !== "model_checked" && source !== "facts_only" && source !== "unreliable") return null
  const n = dropped ?? 0
  return (
    <p role="note" className="mt-2 flex items-start gap-1.5 text-xs text-text-muted">
      <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      {source === "unreliable" ? (
        <span>
          Nothing the assistant wrote could be matched to your library data, so no answer is shown. Try asking in a
          simpler way.
        </span>
      ) : source === "facts_only" ? (
        <span>
          From your library data only: the assistant&apos;s own wording could not be matched to your library, so this
          is the plain facts.
        </span>
      ) : (
        <span>
          Checked against your library: {n} {n === 1 ? "sentence was" : "sentences were"} removed because{" "}
          {n === 1 ? "it" : "they"} did not match your data.
        </span>
      )}
    </p>
  )
}
