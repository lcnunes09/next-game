"use client"

import { useState, useEffect } from "react"
import { BarChart3, Trophy, Clock, Gamepad2 } from "lucide-react"
import { NavBar } from "@/components/NavBar"
import { StatsOverview } from "@/components/StatsOverview"
import { Skeleton } from "@/components/ui/skeleton"
import type { LibraryStats } from "@/types"
import { getStats } from "@/lib/api"

export default function StatsPage() {
  const [session, setSession] = useState<{ steamId: string; name: string; avatar: string } | null>(null)
  const [steamId, setSteamId] = useState("")
  const [stats, setStats] = useState<LibraryStats | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    fetch("/api/session")
      .then((r) => r.json())
      .then((s) => { if (s?.steamId) { setSession(s); setSteamId(s.steamId) } })
  }, [])

  useEffect(() => {
    if (!steamId) return
    getStats(steamId).then(setStats).catch(() => null).finally(() => setLoading(false))
  }, [steamId])

  return (
    <>
      {session && <NavBar session={session} />}

      <main className="mx-auto max-w-5xl px-4 md:px-6 py-6 space-y-6">
        <h1 className="font-orbitron text-2xl font-bold">
          <span className="gaming-gradient">Stats</span>
        </h1>

        {loading ? (
          <div className="space-y-4">
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              {[...Array(4)].map((_, i) => <Skeleton key={i} className="h-24 rounded-xl" />)}
            </div>
            <Skeleton className="h-48 rounded-xl" />
          </div>
        ) : stats ? (
          <>
            <StatsOverview stats={stats} />

            {/* Top Genres */}
            <div className="rounded-xl border border-bg-border bg-bg-card p-5">
              <h2 className="font-orbitron text-base font-semibold mb-4 text-text-primary">Top Genres</h2>
              <div className="space-y-3">
                {stats.top_genres.map(({ genre, count }, i) => {
                  const max = stats.top_genres[0]?.count ?? 1
                  const pct = Math.round((count / max) * 100)
                  return (
                    <div key={genre} className="flex items-center gap-3">
                      <span className="w-4 text-xs text-text-muted font-mono">{i + 1}</span>
                      <span className="w-36 text-sm text-text-secondary truncate">{genre}</span>
                      <div className="flex-1 h-2 rounded-full bg-bg-elevated overflow-hidden">
                        <div
                          className="h-full rounded-full bg-gradient-to-r from-purple-600 to-purple-400 transition-all duration-700"
                          style={{ width: `${pct}%` }}
                        />
                      </div>
                      <span className="w-12 text-right text-xs text-text-muted">{count}</span>
                    </div>
                  )
                })}
              </div>
            </div>
          </>
        ) : (
          <div className="text-center py-20 text-text-muted">
            Sync your library to see stats.
          </div>
        )}
      </main>
    </>
  )
}
