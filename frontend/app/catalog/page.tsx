"use client"

import { useEffect, useState, useMemo } from "react"
import { NavBar } from "@/components/NavBar"
import { GameCard } from "@/components/GameCard"
import { GameDetailModal } from "@/components/GameDetailModal"
import { Skeleton } from "@/components/ui/skeleton"
import { Input } from "@/components/ui/input"
import { Search, Database } from "lucide-react"
import { getSession } from "@/lib/session"
import { getCatalogGames } from "@/lib/api"
import type { UserGame } from "@/types"

interface Session {
  steamId: string
  name: string
  avatar: string
}

export default function CatalogPage() {
  const [session, setSession] = useState<Session | null>(null)
  const [games, setGames] = useState<UserGame[]>([])
  const [loading, setLoading] = useState(true)
  const [searchQuery, setSearchQuery] = useState("")
  const [selectedGame, setSelectedGame] = useState<UserGame | null>(null)

  useEffect(() => {
    getSession().then(setSession)
  }, [])

  useEffect(() => {
    if (!session?.steamId) return
    setLoading(true)
    getCatalogGames(session.steamId)
      .then((data) => {
        console.log(`Catalog: received ${data.length} games`)
        setGames(data)
      })
      .catch((err) => {
        console.error("Failed to load catalog:", err)
      })
      .finally(() => setLoading(false))
  }, [session?.steamId])

  const filteredGames = useMemo(() => {
    console.log(`Filtering ${games.length} games...`)
    
    // Deduplicate by name (case-insensitive) - prefer games with steam_appid
    const seen = new Map<string, UserGame>()
    for (const game of games) {
      const key = game.name.toLowerCase().trim()
      const existing = seen.get(key)
      if (!existing || (game.steam_appid && !existing.steam_appid)) {
        seen.set(key, game)
      }
    }
    
    const deduplicated = Array.from(seen.values())
    console.log(`After deduplication: ${deduplicated.length} games`)
    
    if (!searchQuery.trim()) return deduplicated
    const q = searchQuery.toLowerCase()
    return deduplicated.filter(g => g.name.toLowerCase().includes(q))
  }, [games, searchQuery])

  if (!session) {
    return (
      <div className="min-h-screen bg-bg-base flex items-center justify-center">
        <div className="text-text-muted">Loading...</div>
      </div>
    )
  }

  return (
    <div className="min-h-screen bg-bg-base">
      <NavBar session={session} />

      <main className="mx-auto max-w-7xl px-4 py-8">
        {/* Header */}
        <div className="mb-6">
          <div className="flex items-center gap-3 mb-2">
            <Database className="h-8 w-8 text-purple-400" />
            <h1 className="text-3xl font-orbitron font-bold text-text-primary">
              Game Catalog
            </h1>
          </div>
          <p className="text-text-muted text-sm">
            Browse {games.length.toLocaleString()} curated games from all platforms
          </p>
        </div>

        {/* Search */}
        <div className="mb-6">
          <div className="relative max-w-md">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-text-muted" />
            <Input
              type="text"
              placeholder="Search catalog..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="pl-10"
            />
          </div>
          {searchQuery && (
            <p className="text-xs text-text-muted mt-2">
              {filteredGames.length.toLocaleString()} game{filteredGames.length !== 1 ? "s" : ""} found
            </p>
          )}
        </div>

        {/* Games Grid */}
        {loading ? (
          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-4">
            {Array.from({ length: 20 }).map((_, i) => (
              <Skeleton key={i} className="aspect-[3/4] w-full" />
            ))}
          </div>
        ) : filteredGames.length === 0 ? (
          <div className="text-center py-12">
            <Database className="h-12 w-12 text-text-muted mx-auto mb-4" />
            <p className="text-text-muted">
              {searchQuery ? "No games found matching your search" : "No games in catalog"}
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-4">
            {filteredGames.map((game) => (
              <GameCard
                key={game.game_id || game.steam_appid || game.game?.igdb_id}
                userGame={game}
                onClick={() => setSelectedGame(game)}
                hideBadge={true}
                usePortraitCover={true}
              />
            ))}
          </div>
        )}
      </main>

      {selectedGame && (
        <GameDetailModal
          userGame={selectedGame}
          onClose={() => setSelectedGame(null)}
          onUpdate={(updated) => {
            setGames(games.map(g =>
              g.steam_appid === updated.steam_appid ? updated : g
            ))
            setSelectedGame(updated)
          }}
        />
      )}
    </div>
  )
}
