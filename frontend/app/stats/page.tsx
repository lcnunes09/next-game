"use client"

import Image from "next/image"
import { useState, useEffect } from "react"
import {
  Trophy, Clock, Gamepad2, Library, Star, Zap,
  Target, Award, TrendingUp,
} from "lucide-react"
import { NavBar } from "@/components/NavBar"
import { Skeleton } from "@/components/ui/skeleton"
import { StatCard } from "@/components/StatCard"
import { SectionHeader } from "@/components/ui/section-header"
import { RecommendationHealth } from "@/components/RecommendationHealth"
import { cn, formatPlaytime } from "@/lib/utils"
import { STATUS_CONFIG } from "@/lib/statuses"
import type { LibraryStats, PlayedGameEntry, RecommendationQualityStats } from "@/types"
import { getStats, getRecommendationQualityStats } from "@/lib/api"
import { getSession } from "@/lib/session"

function ProgressRow({
  label, value, max, formatted, color = "purple",
}: {
  label: string; value: number; max: number; formatted: string; color?: string
}) {
  const pct = max > 0 ? Math.min(100, Math.round((value / max) * 100)) : 0
  const bar: Record<string, string> = {
    purple:  "from-purple-600 to-purple-400",
    green:   "from-green-600 to-green-400",
    yellow:  "from-warning-600 to-warning-400",
    amber:   "from-warning-600 to-warning-400",
    red:     "from-danger-600 to-danger-400",
    blue:    "from-info-600 to-info-400",
    muted:   "from-bg-border to-bg-border",
  }
  return (
    <div className="flex items-center gap-3">
      <span className="w-24 text-sm text-text-secondary shrink-0 truncate">{label}</span>
      <div className="flex-1 h-2 rounded-full bg-bg-elevated overflow-hidden">
        <div
          className={cn("h-full rounded-full bg-gradient-to-r transition-all duration-700", bar[color] ?? bar.purple)}
          style={{ width: `${pct}%` }}
        />
      </div>
      <span className="w-28 text-right text-xs text-text-muted shrink-0">{formatted}</span>
    </div>
  )
}

function TopPlayedList({ entries }: { entries: PlayedGameEntry[] }) {
  if (entries.length === 0) {
    return (
      <div className="rounded-xl border border-bg-border bg-bg-card p-5">
        <p className="text-sm text-text-muted text-center py-4">No data available yet.</p>
      </div>
    )
  }
  return (
    <div className="rounded-xl border border-bg-border bg-bg-card overflow-hidden">
      {entries.map((entry, i) => (
        <div
          key={entry.game_id}
          className={cn(
            "flex items-center gap-3 p-3",
            i !== entries.length - 1 && "border-b border-bg-border"
          )}
        >
          <span className="w-5 text-center text-xs font-orbitron text-text-muted">{i + 1}</span>
          {entry.header_image ? (
            <Image
              src={entry.header_image}
              alt={entry.name}
              width={80}
              height={38}
              className="rounded object-cover shrink-0"
              unoptimized
            />
          ) : (
            <div className="w-20 h-10 rounded bg-bg-elevated shrink-0 flex items-center justify-center">
              <Gamepad2 className="h-4 w-4 text-text-muted" />
            </div>
          )}
          <span className="flex-1 text-sm text-text-primary truncate">{entry.name}</span>
          <span className="text-sm font-orbitron font-bold text-green-400 shrink-0">
            {formatPlaytime(entry.playtime_minutes)}
          </span>
        </div>
      ))}
    </div>
  )
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function StatsPage() {
  const [session, setSession] = useState<{ steamId: string; name: string; avatar: string } | null>(null)
  const [steamId, setSteamId] = useState("")
  const [stats, setStats] = useState<LibraryStats | null>(null)
  const [loading, setLoading] = useState(true)
  const [qualityStats, setQualityStats] = useState<RecommendationQualityStats | null>(null)

  useEffect(() => {
    getSession().then((s) => { if (s) { setSession(s); setSteamId(s.steamId) } })
  }, [])

  useEffect(() => {
    if (!steamId) return
    getStats().then(setStats).catch(() => null).finally(() => setLoading(false))
  }, [steamId])

  // Own fetch, own failure mode — a quality-stats error must not blank
  // the rest of the (already-loaded) stats page.
  useEffect(() => {
    if (!steamId) return
    getRecommendationQualityStats().then(setQualityStats).catch(() => null)
  }, [steamId])

  return (
    <>
      {session && <NavBar session={session} />}

      <main data-testid="page-container" className="mx-auto w-full max-w-page px-4 md:px-6 py-6 space-y-6">
        <h1 className="font-orbitron text-2xl font-bold">
          My <span className="gaming-gradient">Stats</span>
        </h1>

        {loading ? <LoadingSkeleton /> : !stats ? (
          <div className="text-center py-20 text-text-muted">
            Sync your library to see stats.
          </div>
        ) : <StatsContent stats={stats} qualityStats={qualityStats} />}
      </main>
    </>
  )
}

function LoadingSkeleton() {
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        {[...Array(8)].map((_, i) => <Skeleton key={i} className="h-24 rounded-xl" />)}
      </div>
      <Skeleton className="h-56 rounded-xl" />
      <Skeleton className="h-48 rounded-xl" />
    </div>
  )
}

function StatsContent({ stats, qualityStats }: { stats: LibraryStats; qualityStats: RecommendationQualityStats | null }) {
  const gamesWithAch = stats.games_with_achievements
  const perfectPct = gamesWithAch > 0
    ? ((stats.perfect_games / gamesWithAch) * 100).toFixed(1)
    : "0"
  const perfectAchPct = stats.total_achievements_possible > 0
    ? ((stats.perfect_games_achievement_count / stats.total_achievements_possible) * 100).toFixed(1)
    : "0"

  const currentYear = new Date().getFullYear()

  return (
    <div className="space-y-8">

      {/* ── Library overview ── */}
      <section>
        <SectionHeader icon={Library} title="Library" />
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <StatCard
            icon={Library}
            label="Games Owned"
            value={stats.total_games.toLocaleString()}
            color="purple"
          />
          <StatCard
            icon={Clock}
            label="Total Playtime"
            value={`${stats.total_playtime_hours.toLocaleString()}h`}
            sub={stats.library_since_year ? `since ${stats.library_since_year}` : undefined}
            color="green"
          />
          <StatCard
            icon={Zap}
            label="Recently Active"
            value={stats.recently_active_count}
            sub="played in last 2 weeks"
            color="green"
          />
          <StatCard
            icon={Gamepad2}
            label="No Ach. System"
            value={stats.games_no_achievement_system}
            sub="played, confirmed by Steam"
            color="muted"
            infoText="Games you've played where Steam confirms there is no achievement system — not games where you simply haven't earned any achievements yet."
          />
        </div>
      </section>

      {/* ── Status distribution ── */}
      <section>
        <SectionHeader icon={TrendingUp} title="Status Breakdown" />
        <div className="rounded-xl border border-bg-border bg-bg-card p-5 space-y-3">
          {STATUS_CONFIG.map(({ value, label }) => {
            const count = (stats as unknown as Record<string, number>)[`${value}_count`] ?? 0
            const colorKey = value === "played" ? "green" : value === "playing" ? "purple" : value === "paused" ? "amber" : value === "abandoned" ? "red" : "blue"
            return (
              <ProgressRow
                key={value}
                label={label}
                value={count}
                max={stats.total_games}
                formatted={`${count} (${stats.total_games > 0 ? Math.round((count / stats.total_games) * 100) : 0}%)`}
                color={colorKey}
              />
            )
          })}
        </div>
      </section>

      {/* ── Achievements ── */}
      <section>
        <SectionHeader icon={Trophy} title="Achievements" />
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-4">
          <StatCard
            icon={Trophy}
            label="Total Unlocked"
            value={stats.total_achievements_unlocked.toLocaleString()}
            sub={`of ${stats.total_achievements_possible.toLocaleString()} possible`}
            color="warning"
          />
          <StatCard
            icon={Award}
            label="Perfect Games"
            value={stats.perfect_games}
            sub={`${perfectPct}% of games with ach.`}
            color="warning"
          />
          <StatCard
            icon={Target}
            label="Avg. Completion"
            value={`${stats.avg_achievement_completion.toFixed(0)}%`}
            sub="games with playtime > 0 that have achievements"
            color="green"
          />
          <StatCard
            icon={Star}
            label="Rarity Score"
            value={stats.avg_rarity_score.toFixed(1)}
            color="purple"
            infoText="Rarity Score weights each achievement by how rare it is across all Steam players. Getting a 0.1% achievement contributes much more than a 90% common one. Scale: 0–100. Higher = you tend to earn harder, rarer achievements."
          />
        </div>

        {/* Perfect games detail */}
        <div className="rounded-xl border border-bg-border bg-bg-card p-5 space-y-4">
          <div className="flex items-center justify-between">
            <span className="text-sm text-text-secondary">Achievements in perfect games</span>
            <span className="text-sm font-orbitron font-bold text-warning-400">
              {stats.perfect_games_achievement_count.toLocaleString()}
              <span className="text-xs text-text-muted font-normal ml-1">({perfectAchPct}% of all possible)</span>
            </span>
          </div>
          <div className="h-2 rounded-full bg-bg-elevated overflow-hidden">
            <div
              className="h-full rounded-full bg-gradient-to-r from-warning-600 to-warning-400 transition-all duration-700"
              style={{ width: `${perfectAchPct}%` }}
            />
          </div>
          <div className="flex items-center justify-between pt-1 text-sm">
            <span className="text-text-secondary">Games with achievement data</span>
            <span className="text-text-primary font-medium">
              {stats.games_with_achievements.toLocaleString()}
              <span className="text-xs text-text-muted ml-1">
                ({stats.total_games > 0 ? Math.round((stats.games_with_achievements / stats.total_games) * 100) : 0}% of library)
              </span>
            </span>
          </div>
        </div>
      </section>

      {/* ── Top Played ── */}
      <section>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <div>
            <SectionHeader icon={Gamepad2} title="Top 5 Most Played" />
            <TopPlayedList entries={stats.top_played} />
          </div>
          <div>
            <SectionHeader icon={Zap} title={`Top 5 Played in ${currentYear}`} />
            <TopPlayedList entries={stats.top_played_this_year} />
            {stats.top_played_this_year.length > 0 && (
              <p className="mt-2 text-xs text-text-muted px-1">
                Based on games last played in {currentYear}. Steam doesn&apos;t provide per-year playtime breakdowns.
              </p>
            )}
          </div>
        </div>
      </section>

      {/* ── Genre chart ── */}
      {stats.top_genres.length > 0 && (
        <section>
          <SectionHeader icon={TrendingUp} title="Top Genres" />
          <div className="rounded-xl border border-bg-border bg-bg-card p-5 space-y-3">
            {stats.top_genres.map(({ genre, count }, i) => {
              const max = stats.top_genres[0]?.count ?? 1
              return (
                <ProgressRow
                  key={genre}
                  label={`${i + 1}. ${genre}`}
                  value={count}
                  max={max}
                  formatted={`${count}`}
                  color="purple"
                />
              )
            })}
          </div>
        </section>
      )}

      {/* ── Recommendation health ── */}
      {qualityStats && <RecommendationHealth stats={qualityStats} />}

    </div>
  )
}
