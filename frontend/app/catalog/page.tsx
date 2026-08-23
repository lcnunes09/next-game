"use client"

import { useEffect, useState, useMemo, useCallback } from "react"
import { NavBar } from "@/components/NavBar"
import { GameCard } from "@/components/GameCard"
import { GameDetailModal } from "@/components/GameDetailModal"
import { Skeleton } from "@/components/ui/skeleton"
import { Input } from "@/components/ui/input"
import { Button } from "@/components/ui/button"
import { Search, Database, Loader2, ArrowRight } from "lucide-react"
import Link from "next/link"
import { getSession } from "@/lib/session"
import { getCatalogGames, enrichCatalogGame, getMasterDbStatus } from "@/lib/api"
import type { UserGame } from "@/types"

interface Session {
  steamId: string
  name: string
  avatar: string
}

const ITEMS_PER_PAGE = 50

export default function CatalogPage() {
  const [session, setSession] = useState<Session | null>(null)
  const [games, setGames] = useState<UserGame[]>([])
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [searchQuery, setSearchQuery] = useState("")
  const [debouncedSearch, setDebouncedSearch] = useState("")
  const [hasMore, setHasMore] = useState(true)
  const [selectedGame, setSelectedGame] = useState<UserGame | null>(null)
  const [loadTime, setLoadTime] = useState<number | null>(null)
  const [searchTime, setSearchTime] = useState<number | null>(null)
  // Real size of the master database. Never hardcode this: claiming games exist
  // when the DB is empty makes a correct empty state look like a bug.
  const [totalCatalogGames, setTotalCatalogGames] = useState<number | null>(null)
  const [enrichingGameId, setEnrichingGameId] = useState<number | null>(null)

  useEffect(() => {
    getSession().then(setSession)
  }, [])

  useEffect(() => {
    getMasterDbStatus()
      .then((s) => setTotalCatalogGames(s.total_games))
      .catch(() => setTotalCatalogGames(null))
  }, [])

  // Debounce search input (300ms delay)
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(searchQuery)
    }, 300)
    return () => clearTimeout(timer)
  }, [searchQuery])

  // Poll for HLTB enrichment completion
  useEffect(() => {
    if (!enrichingGameId || !session?.steamId) return

    let attempts = 0
    const maxAttempts = 15 // Poll for up to 30 seconds (15 * 2s)
    const currentGameId = enrichingGameId
    const currentSearch = debouncedSearch
    const currentLimit = games.length
    
    const pollInterval = setInterval(async () => {
      attempts++
      
      try {
        // Refetch just the first page to check if this game got enriched
        const freshGames = await getCatalogGames(session.steamId, {
          search: currentSearch,
          limit: currentLimit,
          offset: 0
        })
        
        const enrichedGame = freshGames.find(g => g.game.id === currentGameId)
        
        if (enrichedGame?.game.hltb_enriched_at) {
          // Enrichment complete
          setGames(freshGames)
          setSelectedGame(enrichedGame) // Update modal with fresh data
          setEnrichingGameId(null)
          clearInterval(pollInterval)
        } else if (attempts >= maxAttempts) {
          setEnrichingGameId(null)
          clearInterval(pollInterval)
        }
      } catch {
        if (attempts >= maxAttempts) {
          setEnrichingGameId(null)
          clearInterval(pollInterval)
        }
      }
    }, 2000) // Poll every 2 seconds

    return () => clearInterval(pollInterval)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enrichingGameId, session?.steamId])

  // Load initial games or search results
  useEffect(() => {
    if (!session?.steamId) return
    setLoading(true)
    setGames([])
    setHasMore(true)
    
    const startTime = performance.now()
    getCatalogGames(session.steamId, { 
      search: debouncedSearch, 
      limit: ITEMS_PER_PAGE, 
      offset: 0 
    })
      .then((data) => {
        const elapsed = performance.now() - startTime
        setGames(data)
        setHasMore(data.length === ITEMS_PER_PAGE)
        
        // Track timing
        if (debouncedSearch) {
          setSearchTime(elapsed)
        } else {
          setLoadTime(elapsed)
        }
        
        // Store metrics in sessionStorage for PerformancePanel
        if (typeof window !== "undefined") {
          window.sessionStorage.setItem("catalog_metrics", JSON.stringify({
            totalCatalogGames: totalCatalogGames,
            catalogGamesLoaded: data.length,
            catalogSearchActive: !!debouncedSearch,
            catalogSearchTerm: debouncedSearch,
            catalogLoadTime: debouncedSearch ? null : elapsed,
            catalogSearchTime: debouncedSearch ? elapsed : null,
          }))
        }
      })
      .catch(() => {
        // Silently fail
      })
      .finally(() => setLoading(false))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session?.steamId, debouncedSearch])

  // Load more games
  const loadMore = useCallback(async () => {
    if (!session?.steamId || loadingMore || !hasMore) return
    
    setLoadingMore(true)
    try {
      const newGames = await getCatalogGames(session.steamId, {
        search: debouncedSearch,
        limit: ITEMS_PER_PAGE,
        offset: games.length
      })
      const updatedGames = [...games, ...newGames]
      setGames(updatedGames)
      setHasMore(newGames.length === ITEMS_PER_PAGE)
      
      // Update sessionStorage with new count
      if (typeof window !== "undefined") {
        window.sessionStorage.setItem("catalog_metrics", JSON.stringify({
          totalCatalogGames: totalCatalogGames,
          catalogGamesLoaded: updatedGames.length,
          catalogSearchActive: !!debouncedSearch,
          catalogSearchTerm: debouncedSearch,
          catalogLoadTime: loadTime,
          catalogSearchTime: searchTime,
        }))
      }
    } catch {
      // Silently fail
    } finally {
      setLoadingMore(false)
    }
  }, [session?.steamId, debouncedSearch, games, loadingMore, hasMore, totalCatalogGames, loadTime, searchTime])

  // Deduplicate games (backend might return duplicates across pages)
  const uniqueGames = useMemo(() => {
    const seen = new Map<string, UserGame>()
    for (const userGame of games) {
      const key = userGame.game.name.toLowerCase().trim()
      const existing = seen.get(key)
      if (!existing || (userGame.game.steam_appid && !existing.game.steam_appid)) {
        seen.set(key, userGame)
      }
    }
    return Array.from(seen.values())
  }, [games])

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
            <Database className="h-8 w-8 text-purple-500" />
            <h1 className="text-4xl font-bold font-heading text-gradient">
              Game Catalog
            </h1>
          </div>
          <p className="text-text-secondary">
            {totalCatalogGames === null
              ? "Games from all platforms, outside your library"
              : `${totalCatalogGames.toLocaleString()} games in the master database`}
            {totalCatalogGames !== null && uniqueGames.length > 0 && uniqueGames.length < totalCatalogGames && (
              <> | <span className="text-purple-400">{uniqueGames.length.toLocaleString()} loaded</span></>
            )}
          </p>
        </div>

        {/* Search */}
        <div className="mb-6">
          <div className="relative max-w-md">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-text-muted" />
            <Input
              type="text"
              placeholder="Search catalog..."
              aria-label="Search games in catalog"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="pl-10"
            />
          </div>
          {debouncedSearch && (
            <p className="text-xs text-text-muted mt-2">
              {uniqueGames.length.toLocaleString()} game{uniqueGames.length !== 1 ? "s" : ""} found
              {hasMore && " (showing first results)"}
            </p>
          )}
        </div>

        {/* Games Grid */}
        {loading ? (
          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-4">
            {Array.from({ length: 20 }).map((_, i) => (
              <Skeleton key={i} className="aspect-3/4 w-full" />
            ))}
          </div>
        ) : uniqueGames.length === 0 ? (
          <div className="text-center py-12">
            <Database className="h-12 w-12 text-text-muted mx-auto mb-4" />
            {debouncedSearch ? (
              <p className="text-text-muted">No games found matching your search</p>
            ) : (
              <div className="mx-auto max-w-md">
                <p className="text-text-primary font-medium mb-1">
                  The master database hasn&apos;t been built yet
                </p>
                <p className="text-sm text-text-muted mb-5">
                  The catalog shows games outside your library, so it needs a one-off
                  import of curated games from IGDB. It takes about 3-4 minutes and
                  only has to run once.
                </p>
                <Link
                  href="/settings?tab=master-db"
                  className="inline-flex items-center gap-1.5 rounded-lg bg-purple-600 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-purple-500"
                >
                  Build the catalog
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
            )}
          </div>
        ) : (
          <>
            <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-4">
              {uniqueGames.map((game) => (
                <GameCard
                  key={game.game.id || game.game.steam_appid || game.game.igdb_id}
                  userGame={game}
                  onClick={async () => {
                    setSelectedGame(game)
                    // Trigger HLTB enrichment if not already enriched
                    if (session?.steamId && !game.game.hltb_enriched_at) {
                      setEnrichingGameId(game.game.id)
                      try {
                        const response = await enrichCatalogGame(session.steamId, game.game.id)
                        
                        if (response.status === "enriched" || response.status === "already_enriched") {
                          // Immediately refetch this specific game to get updated HLTB data
                          const freshGames = await getCatalogGames(session.steamId, {
                            search: debouncedSearch,
                            limit: games.length,
                            offset: 0
                          })
                          const enrichedGame = freshGames.find(g => g.game.id === game.game.id)
                          if (enrichedGame) {
                            setGames(freshGames)
                            setSelectedGame(enrichedGame) // Update modal immediately
                          }
                        }
                        setEnrichingGameId(null)
                      } catch {
                        setEnrichingGameId(null)
                      }
                    }
                  }}
                  hideBadge={true}
                  usePortraitCover={true}
                />
              ))}
            </div>

            {/* Load More Button */}
            {hasMore && (
              <div className="flex justify-center mt-8">
                <Button
                  onClick={loadMore}
                  disabled={loadingMore}
                  variant="outline"
                  size="lg"
                  className="min-w-[200px]"
                >
                  {loadingMore ? (
                    <>
                      <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                      Loading...
                    </>
                  ) : (
                    `Load More Games`
                  )}
                </Button>
              </div>
            )}

            {!hasMore && uniqueGames.length > 0 && (
              <p className="text-center text-text-muted text-sm mt-8">
                {debouncedSearch 
                  ? "No more results for this search" 
                  : "You've reached the end of the catalog"}
              </p>
            )}
          </>
        )}
      </main>

        <GameDetailModal
          userGame={selectedGame}
          steamId={session?.steamId || ""}
          open={!!selectedGame}
          onOpenChange={(open) => {
            if (!open) {
              setSelectedGame(null)
              // Refetch catalog to get any newly enriched HLTB data
              if (session?.steamId) {
                getCatalogGames(session.steamId, {
                  search: debouncedSearch,
                  limit: games.length, // Refetch all currently loaded games
                  offset: 0
                }).then((freshGames) => {
                  setGames(freshGames)
                }).catch(() => {
                  // Silently fail
                })
              }
            }
          }}
          onUpdate={(updated) => {
            setGames(games.map(g =>
              g.game.id === updated.game.id ? updated : g
            ))
            setSelectedGame(updated)
          }}
        />
    </div>
  )
}
