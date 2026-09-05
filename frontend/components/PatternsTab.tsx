"use client"

import { useState, useEffect, useCallback } from "react"
import { getPatterns } from "@/lib/api"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { EmptyState } from "@/components/ui/empty-state"
import { SectionHeader } from "@/components/ui/section-header"
import { Card } from "@/components/ui/card"
import { ProgressRow } from "@/components/ui/progress-row"
import { Badge } from "@/components/ui/badge"
import type { ProgressColor } from "@/components/ui/progress"
import { AlertCircle, Hourglass, Pause, Package, Star, HeartHandshake, ClipboardCheck, Building2, Check, X, Minus } from "lucide-react"
import { toast } from "sonner"
import type { PatternsRead, PatternStatus, PatternGameRef, RatingHistogramBar, RealityVerdict } from "@/types"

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

/**
 * A 1-10 histogram as ten thin columns. The modal score — the pattern the
 * headline names — is the only accented column; every count is also printed
 * as text so the shape is never read from bar height alone.
 */
function RatingHistogram({ bars, modal }: { bars: RatingHistogramBar[]; modal: number | null }) {
  const max = Math.max(1, ...bars.map((b) => b.count))
  const summary = bars.filter((b) => b.count > 0).map((b) => `${b.score}: ${b.count}`).join(", ")
  return (
    <div role="img" aria-label={`Ratings given — ${summary}`} className="flex items-end gap-1.5 sm:gap-2">
      {bars.map((b) => (
        <div key={b.score} className="flex min-w-0 flex-1 flex-col items-center gap-1" title={`${b.count} rated ${b.score}/10`}>
          <span className="text-2xs tabular-nums text-text-muted">{b.count > 0 ? b.count : ""}</span>
          <div className="flex h-16 w-full items-end">
            <div
              className={b.score === modal ? "w-full rounded-t bg-purple-500" : "w-full rounded-t bg-purple-500/35"}
              style={{ height: `${Math.max(b.count > 0 ? 6 : 2, Math.round((b.count / max) * 100))}%` }}
            />
          </div>
          <span className={b.score === modal ? "text-xs font-medium text-text-primary" : "text-xs text-text-muted"}>{b.score}</span>
        </div>
      ))}
    </div>
  )
}

function RatingScaleFinding({ data }: { data: PatternsRead["rating_scale"] }) {
  const critics = data.vs_critics
  return (
    <FindingCard icon={Star} title="Your rating scale" status={data.status} headline={data.headline} note={data.note}>
      <RatingHistogram bars={data.histogram} modal={data.modal_score} />
      <div className="space-y-3 border-t border-bg-border pt-4">
        <p className="text-xs font-medium uppercase tracking-wide text-text-secondary">You vs. critics</p>
        <p className={critics.status === "no_data" ? "text-sm text-text-muted" : "text-sm font-medium text-text-primary"}>
          {critics.headline}
        </p>
        {critics.status !== "no_data" && critics.disagreements.length > 0 && (
          <div className="space-y-2">
            {critics.disagreements.map((d) => (
              <div key={d.game_id} className="flex items-center gap-3">
                <span className="min-w-0 flex-1 truncate text-sm text-text-primary" title={d.name}>{d.name}</span>
                <span className="shrink-0 text-xs tabular-nums text-text-muted">
                  you {d.personal_rating}/10 · IGDB {Math.round(d.igdb_rating)}
                </span>
                <span className="w-10 shrink-0 text-right text-xs font-medium tabular-nums text-text-secondary">
                  {d.delta > 0 ? "+" : ""}{Math.round(d.delta)}
                </span>
              </div>
            ))}
          </div>
        )}
        <p className="text-xs text-text-muted">{critics.note}</p>
      </div>
    </FindingCard>
  )
}

function HoursVsLoveFinding({ data }: { data: PatternsRead["hours_vs_love"] }) {
  return (
    <FindingCard icon={HeartHandshake} title="Hours vs. love" status={data.status} headline={data.headline} note={data.note}>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {data.groups.map((g) => (
          <div key={g.key} className="space-y-2 rounded-lg border border-bg-border p-3">
            <div className="flex items-baseline justify-between gap-2">
              <span className="text-xs font-medium uppercase tracking-wide text-text-secondary">{g.label}</span>
              <span className="font-orbitron text-sm font-bold text-text-primary">{g.count}</span>
            </div>
            {g.examples.length === 0 ? (
              <p className="text-xs text-text-muted">None yet.</p>
            ) : (
              g.examples.map((e) => (
                <div key={e.game_id} className="flex items-center gap-2">
                  <span className="min-w-0 flex-1 truncate text-sm text-text-primary" title={e.name}>{e.name}</span>
                  <span className="shrink-0 text-xs tabular-nums text-text-muted">
                    {e.hours}h{e.personal_rating != null ? ` · ${e.personal_rating}/10` : ""}
                  </span>
                </div>
              ))
            )}
          </div>
        ))}
      </div>
      {data.run_based.length > 0 && (
        <p className="text-xs text-text-muted">
          Built to be replayed, so hours there aren&apos;t time sunk — not counted above:{" "}
          <span className="text-text-secondary">{data.run_based.map((g) => g.name).join(", ")}</span>.
        </p>
      )}
    </FindingCard>
  )
}

// A verdict is an icon + a word, never color alone.
const VERDICT: Record<RealityVerdict, { label: string; variant: "green" | "danger" | "secondary"; icon: React.ElementType }> = {
  matches: { label: "Matches", variant: "green", icon: Check },
  differs: { label: "Differs", variant: "danger", icon: X },
  not_judged: { label: "Not judged", variant: "secondary", icon: Minus },
}

function RealityCheckFinding({ data }: { data: PatternsRead["reality_check"] }) {
  const replay = data.replay
  return (
    <FindingCard icon={ClipboardCheck} title="What you said vs. what you play" status={data.status} headline={data.headline} note={data.note}>
      {data.rows.length > 0 && (
        <div className="divide-y divide-bg-border">
          {data.rows.map((r, i) => {
            const v = VERDICT[r.verdict] ?? VERDICT.not_judged
            const Icon = v.icon
            return (
              <div key={`${r.question_id}-${i}`} className="flex items-start gap-3 py-2.5 first:pt-0 last:pb-0">
                <div className="min-w-0 flex-1 space-y-0.5">
                  <p className="text-sm text-text-primary">
                    <span className="text-text-muted">{r.label} · you said</span>{" "}
                    <span className="font-medium">{r.stated}</span>
                  </p>
                  <p className={r.verdict === "not_judged" ? "text-xs text-text-muted" : "text-sm text-text-secondary"}>{r.observed}</p>
                  {r.examples.length > 0 && (
                    <p className="text-xs text-text-muted">
                      e.g. {r.examples.map((e) => `${e.name} (${e.hours}h)`).join(", ")}
                    </p>
                  )}
                </div>
                <Badge variant={v.variant} className="shrink-0 gap-1">
                  <Icon className="h-3 w-3" aria-hidden />
                  {v.label}
                </Badge>
              </div>
            )
          })}
        </div>
      )}
      {replay && replay.run_based_excluded.length > 0 && (
        <p className="text-xs text-text-muted">
          Built to be replayed, so left out of the replay check:{" "}
          <span className="text-text-secondary">{replay.run_based_excluded.join(", ")}</span>.
        </p>
      )}
    </FindingCard>
  )
}

function LoyaltyAndEraFinding({ data }: { data: PatternsRead["loyalty_and_era"] }) {
  return (
    <FindingCard icon={Building2} title="Studios and eras" status={data.status} headline={data.headline} note={data.note}>
      {data.developers.length > 0 && (
        <div className="space-y-2">
          <p className="text-xs font-medium uppercase tracking-wide text-text-secondary">Studios you return to</p>
          {data.developers.map((d, i) => (
            <div key={d.developer} className="flex items-center gap-3">
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-bg-elevated font-orbitron text-xs font-bold text-text-muted">{i + 1}</span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm text-text-primary" title={d.developer}>{d.developer}</p>
                <p className="truncate text-xs text-text-muted" title={d.examples.join(", ")}>{d.examples.join(", ")}</p>
              </div>
              <span className="shrink-0 text-right text-xs tabular-nums text-text-muted">
                {Math.round(d.hours)}h · {d.finished}/{d.games} finished{d.avg_rating != null ? ` · ★${d.avg_rating.toFixed(1)}` : ""}
              </span>
            </div>
          ))}
        </div>
      )}
      {data.eras.length > 0 && (
        <div className="space-y-2">
          <p className="text-xs font-medium uppercase tracking-wide text-text-secondary">Hours by release era</p>
          {data.eras.map((e) => (
            <ProgressRow
              key={e.label}
              label={e.label}
              value={e.hours_pct}
              max={100}
              formatted={`${Math.round(e.hours)}h · ${e.games} ${e.games === 1 ? "game" : "games"}`}
              color="purple"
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
        {[...Array(7)].map((_, i) => (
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
      <RatingScaleFinding data={patterns.rating_scale} />
      <HoursVsLoveFinding data={patterns.hours_vs_love} />
      <RealityCheckFinding data={patterns.reality_check} />
      <LoyaltyAndEraFinding data={patterns.loyalty_and_era} />
    </div>
  )
}
