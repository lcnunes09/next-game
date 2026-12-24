"use client"

import { useEffect } from "react"
import { ChevronLeft, ChevronRight, Pause, Play } from "lucide-react"
import { Button } from "@/components/ui/button"
import { useStoryPlayer } from "@/lib/hooks/useStoryPlayer"
import { CARD_TITLES } from "@/lib/wrapUp"
import type { WrapUpCard } from "@/types"
import { WrapUpCardFrame } from "./WrapUpCardFrame"

const SECONDS_PER_CARD = 8

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true
}

/**
 * The same cards, one at a time. Tap or press the arrow keys to move; the timer
 * is a convenience and starts off for people who asked for reduced motion.
 */
export function WrapUpStories({ cards, year }: { cards: WrapUpCard[]; year: number }) {
  const { index, progress, paused, go, next, previous, togglePause } = useStoryPlayer({
    count: cards.length,
    durationMs: SECONDS_PER_CARD * 1000,
    autoplay: !prefersReducedMotion(),
  })

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      // Arrow keys belong to a focused form control (year list, view switch) and to shortcuts.
      const target = e.target instanceof Element ? e.target : null
      if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return
      if (target?.closest("select, input, textarea, [role=tab], [contenteditable]")) return
      if (e.key === "ArrowRight") next()
      else if (e.key === "ArrowLeft") previous()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [next, previous])

  const card = cards[index]
  return (
    <section aria-label="Year wrap-up stories" className="mx-auto max-w-xl space-y-3">
      <ol className="flex gap-1" aria-label="Cards">
        {cards.map((c, i) => (
          <li key={c.id} className="flex-1">
            <button
              type="button"
              onClick={() => go(i)}
              aria-label={`Go to card ${i + 1} of ${cards.length}: ${CARD_TITLES[c.id]}`}
              aria-current={i === index ? "step" : undefined}
              className="block h-2 w-full overflow-hidden rounded-full bg-bg-elevated"
            >
              <span
                className="block h-full bg-purple-400"
                style={{ width: `${i < index ? 100 : i === index ? progress * 100 : 0}%` }}
              />
            </button>
          </li>
        ))}
      </ol>

      {/* Only announced when paused: a moving timer would read out a new card every few seconds. */}
      <div aria-live={paused ? "polite" : "off"}>
        <WrapUpCardFrame card={card} position={index + 1} year={year} className="min-h-80" />
      </div>

      <div className="flex items-center justify-between">
        <Button variant="ghost" size="sm" onClick={previous} disabled={index === 0} aria-label="Previous card">
          <ChevronLeft className="h-4 w-4" aria-hidden="true" /> Back
        </Button>
        <Button variant="ghost" size="sm" onClick={togglePause} aria-pressed={paused}>
          {paused ? <Play className="h-4 w-4" aria-hidden="true" /> : <Pause className="h-4 w-4" aria-hidden="true" />}
          {paused ? "Play" : "Pause"}
        </Button>
        <Button variant="ghost" size="sm" onClick={next} disabled={index === cards.length - 1} aria-label="Next card">
          Next <ChevronRight className="h-4 w-4" aria-hidden="true" />
        </Button>
      </div>
    </section>
  )
}
