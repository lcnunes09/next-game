"use client"

import { useEffect, useState } from "react"
import { PartyPopper } from "lucide-react"
import { PageHeader } from "@/components/layout/PageHeader"
import { Skeleton } from "@/components/ui/skeleton"
import { SegmentedControl } from "@/components/ui/segmented-control"
import { WrapUpCardFrame } from "@/components/wrap-up/WrapUpCardFrame"
import { WrapUpExport } from "@/components/wrap-up/WrapUpExport"
import { WrapUpStories } from "@/components/wrap-up/WrapUpStories"
import { getWrapUp } from "@/lib/api"
import { cn } from "@/lib/utils"
import { WRAP_UP_PLATFORMS } from "@/lib/wrapUp"
import type { WrapUpCard, WrapUpPlatform, WrapUpRead } from "@/types"

type Mode = "page" | "stories"

const MODES = [
  { value: "page", label: "One page" },
  { value: "stories", label: "Stories" },
]

/** Cards that read better across the full width of the page. */
const WIDE: WrapUpCard["id"][] = ["taste", "completion", "calendar", "comebacks"]

export default function WrapUpPage() {
  const thisYear = new Date().getFullYear()
  const [year, setYear] = useState(thisYear)
  const [platforms, setPlatforms] = useState<WrapUpPlatform[]>(WRAP_UP_PLATFORMS.map((p) => p.value))
  const [mode, setMode] = useState<Mode>("page")
  // The answer is stored with the request it belongs to, so cards for an old
  // year or platform choice are never shown under a new heading while loading.
  const [answer, setAnswer] = useState<{ key: string; data: WrapUpRead } | null>(null)
  const [failedKey, setFailedKey] = useState<string | null>(null)
  const key = `${year}:${platforms.join(",")}`
  const data = answer?.key === key ? answer.data : null
  const failed = failedKey === key

  useEffect(() => {
    let current = true
    getWrapUp(year, platforms)
      .then((result) => current && setAnswer({ key, data: result }))
      .catch(() => current && setFailedKey(key))
    return () => {
      current = false
    }
  }, [year, platforms, key])

  function togglePlatform(platform: WrapUpPlatform) {
    setPlatforms((chosen) => {
      const wanted = chosen.includes(platform) ? chosen.filter((p) => p !== platform) : [...chosen, platform]
      // At least one platform stays on: an empty selection has nothing to show.
      if (wanted.length === 0) return chosen
      return WRAP_UP_PLATFORMS.map((p) => p.value).filter((p) => wanted.includes(p))
    })
  }

  return (
    <>
      <PageHeader
        title={`Your ${year} wrap-up`}
        icon={PartyPopper}
        subtitle="Your year in games, from what is stored on this device. Cards say when a number is partial."
      />

      <div className="mt-6 flex flex-wrap items-center gap-4">
        <SegmentedControl
          semantics="filter"
          label="View"
          items={MODES}
          value={mode}
          onChange={(v) => setMode(v as Mode)}
          size="sm"
        />
        <fieldset className="flex flex-wrap items-center gap-2">
          <legend className="sr-only">Platforms</legend>
          {WRAP_UP_PLATFORMS.map((p) => {
            const on = platforms.includes(p.value)
            return (
              <button
                key={p.value}
                type="button"
                aria-pressed={on}
                onClick={() => togglePlatform(p.value)}
                className={cn(
                  "rounded-full border px-3 py-1 text-xs max-md:min-h-11",
                  on ? "border-purple-600/40 bg-purple-600/15 text-purple-300" : "border-bg-border text-text-muted"
                )}
              >
                {p.label}
              </button>
            )
          })}
        </fieldset>
        <label className="flex items-center gap-2 text-xs text-text-secondary">
          Year
          <select
            value={year}
            onChange={(e) => setYear(Number(e.target.value))}
            className="rounded-md border border-bg-border bg-bg-card px-2 py-1 text-text-primary max-md:min-h-11"
          >
            {[thisYear, thisYear - 1, thisYear - 2].map((y) => (
              <option key={y} value={y}>{y}</option>
            ))}
          </select>
        </label>
      </div>

      {data && <WrapUpExport data={data} />}

      <div className="mt-6">
        {failed ? (
          <p role="alert" className="py-20 text-center text-text-muted">The wrap-up could not be loaded. Try again in a moment.</p>
        ) : !data ? (
          <div className="grid gap-4 md:grid-cols-2" aria-busy="true">
            {[...Array(4)].map((_, i) => <Skeleton key={i} className="h-56 rounded-xl" />)}
          </div>
        ) : !data.has_activity ? (
          <div className="py-20 text-center">
            <h2 className="text-xl font-semibold text-text-primary">A quiet year, so far.</h2>
            <p className="mt-2 text-sm text-text-muted">
              No games were played in {data.year} on the platforms shown. Link a platform, play, and sync. This page fills itself in.
            </p>
          </div>
        ) : mode === "stories" ? (
          <WrapUpStories cards={data.cards} year={data.year} />
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {data.cards.map((card, i) => (
              <WrapUpCardFrame
                key={card.id}
                card={card}
                position={i + 1}
                year={data.year}
                className={WIDE.includes(card.id) ? "md:col-span-2" : undefined}
              />
            ))}
          </div>
        )}
      </div>
    </>
  )
}
