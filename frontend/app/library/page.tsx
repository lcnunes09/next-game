"use client"

import { useState, useCallback, useEffect } from "react"
import { RefreshCw } from "lucide-react"
import { NavBar } from "@/components/NavBar"
import { FilterBar, type FilterState } from "@/components/FilterBar"
import { GameCard } from "@/components/GameCard"
import { GameDetailModal } from "@/components/GameDetailModal"
import { StatsOverview } from "@/components/StatsOverview"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import type { UserGame, LibraryStats } from "@/types"
import { getLibrary, getStats, triggerSync } from "@/lib/api"

// We need steamId from session — read from a data attribute set by the layout
declare global {
  interface Window {
    __STEAM_ID__: string
  }
}

const DEFAULT_FILTERS: FilterState = {
  search: "",
  status: "",
  sort_by: "playtime",
}

export default function LibraryPage() {
  const [steamId, setSteamId] = useState("")
  const [session, setSession] = useState<{ steamId: string; name: string; avatar: string } | null>(null)
  const [games, setGames] = useState<UserGame[]>([])
  const [stats, setStats] = useState<LibraryStats | null>(null)
  const [filters, setFilters] = useState<FilterState>(DEFAULT_FILTERS)
  const [loading, setLoading] = useState(true)
  const [syncing, setSyncing] = useState(false)
  const [selectedGame, setSelectedGame] = useState<UserGame | null>(null)
  const [modalOpen, setModalOpen] = useState(false)

  useEffect(() => {
    fetch("/api/session")
      .then((r) => r.json())
      .then((s) => {
        if (s?.steamId) {
          setSession(s)
          setSteamId(s.steamId)
        }
      })
      .catch(() => {})
  }, [])

  const loadLibrary = useCallback(
    async (currentFilters: FilterState) => {
      if (!steamId) return
      setLoading(true)
      try {
        const [gamesData, statsData] = await Promise.all([
          getLibrary(steamId, {
            ...currentFilters,
            limit: 500,
          }),
          getStats(steamId).catch(() => null),
        ])
        setGames(gamesData)
        setStats(statsData)
      } catch {
        setGames([])
      } finally {
        setLoading(false)
      }
    },
    [steamId]
  )

  useEffect(() => {
    if (steamId) loadLibrary(filters)
  }, [steamId, loadLibrary])

  function handleFilterChange(newFilters: FilterState) {
    setFilters(newFilters)
    loadLibrary(newFilters)
  }

  async function handleSync() {
    if (!steamId) return
    setSyncing(true)
    try {
      await triggerSync(steamId)
      setTimeout(() => loadLibrary(filters), 3000)
    } finally {
      setSyncing(false)
    }
  }

  function handleGameClick(ug: UserGame) {
    setSelectedGame(ug)
    setModalOpen(true)
  }

  function handleGameUpdate(updated: UserGame) {
    setGames((prev) => prev.map((g) => (g.id === updated.id ? updated : g)))
  }

  return (
    <>
      {session && <NavBar session={session} />}

      <main className="mx-auto max-w-7xl px-4 md:px-6 py-6 space-y-6">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div>
            <h1 className="font-orbitron text-2xl font-bold text-text-primary">
              My <span className="gaming-gradient">Library</span>
            </h1>
            <p className="text-sm text-text-muted mt-0.5">
              {stats ? `${stats.total_games} games · ${stats.total_playtime_hours.toLocaleString()} hours played` : ""}
            </p>
          </div>
          <Button
            onClick={handleSync}
            disabled={syncing}
            variant="secondary"
            size="sm"
            className="gap-2"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${syncing ? "animate-spin" : ""}`} />
            {syncing ? "Syncing…" : "Sync Steam"}
          </Button>
        </div>

        {/* Stats */}
        {stats && <StatsOverview stats={stats} />}

        {/* Filters */}
        <FilterBar
          filters={filters}
          onChange={handleFilterChange}
          totalCount={games.length}
        />

        {/* Grid */}
        {loading ? (
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-4">
            {[...Array(20)].map((_, i) => (
              <div key={i} className="rounded-xl overflow-hidden">
                <Skeleton className="aspect-[460/215] w-full" />
                <div className="p-3 space-y-2 bg-bg-card">
                  <Skeleton className="h-4 w-3/4" />
                  <Skeleton className="h-3 w-1/2" />
                </div>
              </div>
            ))}
          </div>
        ) : games.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-20 text-center">
            <div className="text-5xl mb-4">🎮</div>
            <h3 className="font-orbitron text-lg text-text-primary mb-2">No games found</h3>
            <p className="text-text-muted text-sm max-w-sm">
              {filters.search || filters.status
                ? "Try adjusting your filters."
                : "Click Sync Steam to import your library."}
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-4">
            {games.map((ug, i) => (
              <GameCard
                key={ug.id}
                userGame={ug}
                index={i}
                onClick={() => handleGameClick(ug)}
              />
            ))}
          </div>
        )}
      </main>

      <GameDetailModal
        userGame={selectedGame}
        steamId={steamId}
        open={modalOpen}
        onOpenChange={setModalOpen}
        onUpdate={handleGameUpdate}
      />
    </>
  )
}
