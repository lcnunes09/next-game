"use client"

import Image from "next/image"
import { useState, useEffect } from "react"
import {
  Trophy, Clock, Gamepad2, Library, Star, Zap,
  Target, Award, TrendingUp, Info, X,
} from "lucide-react"
import { NavBar } from "@/components/NavBar"
import { Skeleton } from "@/components/ui/skeleton"
import { cn, formatPlaytime } from "@/lib/utils"
import { STATUS_CONFIG } from "@/lib/statuses"
import type { LibraryStats, PlayedGameEntry } from "@/types"
import { getStats } from "@/lib/api"
import { getSession } from "@/lib/session"

// ── Primitives ────────────────────────────────────────────────────────────────

function StatCard({
  icon: Icon,
  label,
  value,
  sub,
  color = "purple",
  infoText,
}: {
  icon: React.ElementType
  label: string
  value: string | number
  sub?: string
  color?: "purple" | "green" | "yellow" | "amber" | "red" | "muted"
  infoText?: string
}) {
  const [showInfo, setShowInfo] = useState(false)
  const bg: Record<string, string> = {
    purple: "bg-purple-600/15 border-purple-600/20",
    green:  "bg-green-500/15  border-green-500/20",
    yellow: "bg-yellow-500/15 border-yellow-500/20",
    amber:  "bg-amber-500/15  border-amber-500/20",
    red:    "bg-red-600/15    border-red-600/20",
    muted:  "bg-bg-elevated   border-bg-border",
  }
  const fg: Record<string, string> = {
    purple: "text-purple-400",
    green:  "text-green-400",
    yellow: "text-yellow-400",
    amber:  "text-amber-400",
    red:    "text-red-400",
    muted:  "text-text-muted",
  }
  return (
    <div className="rounded-xl border border-bg-border bg-bg-card p-4 flex items-start gap-3 relative">
      <div className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border", bg[color])}>
        <Icon className={cn("h-4 w-4", fg[color])} />
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1">
          <p className="text-xs text-text-muted truncate">{label}</p>
          {infoText && (
            <button
              aria-label="Show more information"
              onClick={() => setShowInfo(!showInfo)}
              className="text-text-muted hover:text-text-secondary transition-colors shrink-0"
            >
              <Info className="h-3 w-3" />
            </button>
          )}
        </div>
        <p className="text-xl font-orbitron font-bold text-text-primary">{value}</p>
        {sub && <p className="text-xs text-text-muted mt-0.5">{sub}</p>}
      </div>
      {showInfo && infoText && (
        <div className="absolute top-full left-0 right-0 mt-1 z-20 rounded-lg border border-bg-border bg-bg-card shadow-lg p-3">
          <div className="flex items-start justify-between gap-2">
            <p className="text-xs text-text-secondary leading-relaxed">{infoText}</p>
            <button aria-label="Close" onClick={() => setShowInfo(false)} className="text-text-muted hover:text-text-secondary shrink-0">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      )}
    </div>
  )
}

function SectionHeader({ icon: Icon, title }: { icon: React.ElementType; title: string }) {
  return (
    <div className="flex items-center gap-2 mb-4">
      <Icon className="h-4 w-4 text-purple-400" />
      <h2 className="font-orbitron text-sm font-semibold uppercase tracking-widest text-text-secondary">
        {title}
      </h2>
    </div>
  )
}

function ProgressRow({
  label, value, max, formatted, color = "purple",
}: {
  label: string; value: number; max: number; formatted: string; color?: string
}) {
  const pct = max > 0 ? Math.min(100, Math.round((value / max) * 100)) : 0
  const bar: Record<string, string> = {
    purple:  "from-purple-600 to-purple-400",
    green:   "from-green-600 to-green-400",
    yellow:  "from-yellow-600 to-yellow-400",
    amber:   "from-amber-600 to-amber-400",
    red:     "from-red-600 to-red-400",
    blue:    "from-blue-600 to-blue-400",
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
          key={entry.steam_appid}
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

  useEffect(() => {
    getSession().then((s) => { if (s) { setSession(s); setSteamId(s.steamId) } })
  }, [])

  useEffect(() => {
    if (!steamId) return
    getStats(steamId).then(setStats).catch(() => null).finally(() => setLoading(false))
  }, [steamId])

  return (
    <>
      {session && <NavBar session={session} />}

      <main className="mx-auto max-w-5xl px-4 md:px-6 py-6 space-y-8">
        <h1 className="font-orbitron text-2xl font-bold">
          My <span className="gaming-gradient">Stats</span>
        </h1>

        {loading ? <LoadingSkeleton /> : !stats ? (
          <div className="text-center py-20 text-text-muted">
            Sync your library to see stats.
          </div>
        ) : <StatsContent stats={stats} />}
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

function StatsContent({ stats }: { stats: LibraryStats }) {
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
            color="yellow"
          />
          <StatCard
            icon={Award}
            label="Perfect Games"
            value={stats.perfect_games}
            sub={`${perfectPct}% of games with ach.`}
            color="yellow"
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
            <span className="text-sm font-orbitron font-bold text-yellow-400">
              {stats.perfect_games_achievement_count.toLocaleString()}
              <span className="text-xs text-text-muted font-normal ml-1">({perfectAchPct}% of all possible)</span>
            </span>
          </div>
          <div className="h-2 rounded-full bg-bg-elevated overflow-hidden">
            <div
              className="h-full rounded-full bg-gradient-to-r from-yellow-600 to-yellow-400 transition-all duration-700"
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

    </div>
  )
}
