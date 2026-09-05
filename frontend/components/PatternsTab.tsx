"use client"

import { useState, useEffect, useCallback } from "react"
import { getPatterns } from "@/lib/api"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { EmptyState } from "@/components/ui/empty-state"
import { SectionHeader } from "@/components/ui/section-header"
import { Card } from "@/components/ui/card"
import { ProgressRow } from "@/components/ui/progress-row"
import type { ProgressColor } from "@/components/ui/progress"
import { AlertCircle, Hourglass, Pause, Package } from "lucide-react"
import { toast } from "sonner"
import type { PatternsRead, PatternStatus, PatternGameRef } from "@/types"

/**
 * One finding: a plain-English headline first, evidence second. The headline
 * is generated on the backend from this user's own numbers — including the
 * honest "no clear pattern" and "not enough data yet" outcomes — so this
 * component never composes a claim itself. The bar chart that used to stand
 * alone here "told me nothing"; the sentence is the point, the bars support it.
 */
function FindingCard({
  icon, title, status, headline, note, children,
}: {
  icon: React.ElementType
  title: string
  status: PatternStatus
  headline: string
  note: string
  children?: React.ReactNode
}) {
  return (
    <section>
      <SectionHeader icon={icon} title={title} />
      <Card className="space-y-4">
        <p className={status === "no_data" ? "text-sm text-text-muted" : "text-base font-medium text-text-primary"}>
          {headline}
        </p>
        {status !== "no_data" && children}
        <p className="text-xs text-text-muted">{note}</p>
      </Card>
    </section>
  )
}

/** A named example with its figure — the thing that makes a finding recognizable. */
function RankedGameRow({ rank, game }: { rank: number; game: PatternGameRef }) {
  return (
    <div className="flex items-center gap-3">
      <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-bg-elevated font-orbitron text-xs font-bold text-text-muted">
        {rank}
      </span>
      <span className="min-w-0 flex-1 truncate text-sm text-text-primary" title={game.name}>{game.name}</span>
      <span className="shrink-0 text-xs text-text-muted">
        {game.hours}h{game.personal_rating != null ? ` · ${game.personal_rating}/10` : ""}
      </span>
    </div>
  )
}

const RECENCY_LABEL: Record<string, string> = {
  active: "Last 30 days",
  recent: "30–90 days",
  stale: "3–12 months",
  shelved: "Over a year",
}
// Color by meaning, never by rank: still-active is good, a year untouched is a real backlog.
const RECENCY_COLOR: Record<string, ProgressColor> = {
  active: "success",
  recent: "purple",
  stale: "warning",
  shelved: "danger",
}

function LengthVsFinishingFinding({ data }: { data: PatternsRead["length_vs_finishing"] }) {
  return (
    <FindingCard icon={Hourglass} title="Length vs. finishing" status={data.status} headline={data.headline} note={data.note}>
      <div className="space-y-2">
        {data.buckets.map((b) => (
          <ProgressRow
            key={b.label}
            label={b.label}
            value={b.finished_pct ?? 0}
            max={100}
            formatted={`${b.finished}/${b.games}${b.avg_rating != null ? ` · ★${b.avg_rating.toFixed(1)}` : " finished"}`}
            color="success"
          />
        ))}
      </div>
    </FindingCard>
  )
}

function ShelvedPlayingFinding({ data }: { data: PatternsRead["shelved_playing"] }) {
  return (
    <FindingCard icon={Pause} title="Shelved, not playing" status={data.status} headline={data.headline} note={data.note}>
      <div className="space-y-2">
        {data.buckets.map((b) => (
          <ProgressRow
            key={b.label}
            label={RECENCY_LABEL[b.label] ?? b.label}
            value={b.games}
            max={data.total_playing}
            formatted={`${b.games} ${b.games === 1 ? "game" : "games"} · ${Math.round(b.hours)}h`}
            color={RECENCY_COLOR[b.label] ?? "purple"}
          />
        ))}
      </div>
      {data.top_shelved.length > 0 && (
        <div className="space-y-2">
          <p className="text-xs font-medium uppercase tracking-wide text-text-secondary">Longest sitting, most hours in</p>
          {data.top_shelved.map((g, i) => (
            <RankedGameRow key={g.game_id} rank={i + 1} game={g} />
          ))}
        </div>
      )}
    </FindingCard>
  )
}

function NeverPlayedFinding({ data }: { data: PatternsRead["never_played"] }) {
  return (
    <FindingCard icon={Package} title="Bought but never played" status={data.status} headline={data.headline} note={data.note}>
      {data.by_genre.length > 0 && (
        <div className="space-y-2">
          {data.by_genre.map((g) => (
            <ProgressRow
              key={g.genre}
              label={g.genre}
              value={g.untouched_pct}
              max={100}
              formatted={`${g.untouched}/${g.owned} unopened`}
              color="danger"
            />
          ))}
        </div>
      )}
    </FindingCard>
  )
}

export default function PatternsTab() {
  const [patterns, setPatterns] = useState<PatternsRead | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError(false)
    try {
      setPatterns(await getPatterns())
    } catch (err) {
      console.error("Failed to load patterns:", err)
      toast.error("Failed to load your patterns")
      setError(true)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  if (loading) {
    return (
      <div className="space-y-6">
        {[...Array(3)].map((_, i) => (
          <div key={i} className="space-y-3">
            <Skeleton className="h-5 w-48" />
            <Skeleton className="h-36 rounded-xl" />
          </div>
        ))}
      </div>
    )
  }

  if (error) {
    return (
      <EmptyState
        icon={AlertCircle}
        title="Couldn't load your patterns"
        description="Something went wrong fetching this. Try again — if the problem persists, the service may be restarting."
        action={<Button onClick={load} variant="secondary" size="sm">Try again</Button>}
      />
    )
  }

  if (!patterns) return null

  return (
    <div className="space-y-8">
      <p className="text-sm text-text-muted">
        What your library reveals about how you actually play — computed from
        your own games, playtime, statuses and ratings, not from likes. Each
        finding says plainly whether a pattern exists.
      </p>
      <LengthVsFinishingFinding data={patterns.length_vs_finishing} />
      <ShelvedPlayingFinding data={patterns.shelved_playing} />
      <NeverPlayedFinding data={patterns.never_played} />
    </div>
  )
}
