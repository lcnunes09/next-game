import { badgeLabel, CARD_TITLES } from "@/lib/wrapUp"
import { cn } from "@/lib/utils"
import type { WrapUpCard } from "@/types"
import { memo } from "react"
import { WrapUpCardBody } from "./WrapUpCardBody"

const STATUS_CLASS: Record<WrapUpCard["status"], string> = {
  available: "border-green-500/40 text-green-300",
  partial: "border-warning-500/40 text-warning-300",
  no_data: "border-bg-border text-text-muted",
  needs_data: "border-info-500/40 text-info-300",
}

/** The title row and status badge shared by the page and the story view. */
function WrapUpCardFrameImpl({
  card,
  position,
  year,
  className,
}: {
  card: WrapUpCard
  /** 1-based place in the list, shown in front of the title. */
  position: number
  year: number
  className?: string
}) {
  const headingId = `wrap-up-${card.id}`
  return (
    <article aria-labelledby={headingId} className={cn("min-w-0 rounded-xl border border-bg-border bg-bg-card p-5", className)}>
      <header className="mb-4 flex flex-wrap items-start justify-between gap-x-3 gap-y-2">
        <h2 id={headingId} className="font-orbitron text-xs uppercase tracking-wider text-text-muted">
          {String(position).padStart(2, "0")} · {CARD_TITLES[card.id]}
        </h2>
        <span className={cn("max-w-full rounded-full border px-2 py-0.5 text-2xs", STATUS_CLASS[card.status])} title={card.note}>
          {badgeLabel(card)}
        </span>
      </header>
      <WrapUpCardBody card={card} year={year} />
      {(card.status === "partial" || card.coverage) && <p className="mt-4 text-xs text-text-muted">{card.note}</p>}
      {card.how_counted && (
        <p data-how-counted className="mt-2 text-xs text-text-muted">
          How this is counted: {card.how_counted}
        </p>
      )}
    </article>
  )
}

/** Memoised so the story timer's progress ticks do not repaint a card (the calendar has 365 cells). */
export const WrapUpCardFrame = memo(WrapUpCardFrameImpl)
