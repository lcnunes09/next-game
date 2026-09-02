"use client"

import { useEffect, useState, useMemo, useCallback } from "react"
import Image from "next/image"
import { NavBar } from "@/components/NavBar"
import { GameCard } from "@/components/GameCard"
import { GameDetailModal } from "@/components/GameDetailModal"
import { Skeleton } from "@/components/ui/skeleton"
import { Input } from "@/components/ui/input"
import { Button } from "@/components/ui/button"
import { Search, Database, Loader2, ArrowRight, Heart, Gamepad2 } from "lucide-react"
import Link from "next/link"
import { toast } from "sonner"
import { getSession } from "@/lib/session"
import { cn } from "@/lib/utils"
import {
  getCatalogGames,
  enrichCatalogGame,
  getMasterDbStatus,
  addCatalogGame,
  searchIgdb,
  addCatalogGameFromIgdb,
  addToWishlist,
  removeFromWishlist,
  type MasterDbStatus,
} from "@/lib/api"
import { dedupeCatalogGames } from "@/lib/catalog"
import type { UserGame, IgdbSearchResult } from "@/types"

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
  const [ingestion, setIngestion] = useState<MasterDbStatus | null>(null)
  // Bumped when an ingestion finishes, to pull the freshly imported games in
  const [reloadKey, setReloadKey] = useState(0)
  const [enrichingGameId, setEnrichingGameId] = useState<number | null>(null)
  const [showAddGame, setShowAddGame] = useState(false)
  // Search-as-you-type against IGDB — the primary "add a game" path.
  const [addGameQuery, setAddGameQuery] = useState("")
  const [debouncedAddGameQuery, setDebouncedAddGameQuery] = useState("")
  const [igdbResults, setIgdbResults] = useState<IgdbSearchResult[]>([])
  // igdb_id -> catalog game id, present once a search result has been
  // wishlisted this session — an IgdbSearchResult has no catalog id (and no
  // is_wishlisted flag) until addCatalogGameFromIgdb() creates the row, so
  // this can't be derived from the result itself and needs its own state.
  const [igdbWishlisted, setIgdbWishlisted] = useState<Record<number, number>>({})
  const [searchingIgdb, setSearchingIgdb] = useState(false)
  // Which result (by igdb_id) is mid-request — disables both its buttons
  // without disabling every other result in the list.
  const [resolvingIgdbId, setResolvingIgdbId] = useState<number | null>(null)
  // Paste-a-Steam-link stays as a fallback for when IGDB's name search
  // ranks the right result poorly, or turns up nothing at all.
  const [showSteamLinkFallback, setShowSteamLinkFallback] = useState(false)
  const [addGameUrl, setAddGameUrl] = useState("")
  const [submittingAddGame, setSubmittingAddGame] = useState(false)

  useEffect(() => {
    getSession().then(setSession)
  }, [])

  // Watch the master-database import from here too, so progress is visible
  // without having to sit on the settings page.
  useEffect(() => {
    let cancelled = false
    let timer: ReturnType<typeof setTimeout>
    let wasRunning = false

    const tick = async () => {
      try {
        const s = await getMasterDbStatus()
        if (cancelled) return
        setIngestion(s)
        setTotalCatalogGames(s.total_games)

        const isRunning = s.status === "in_progress"
        if (wasRunning && !isRunning) setReloadKey((k) => k + 1) // just finished
        wasRunning = isRunning

        timer = setTimeout(tick, isRunning ? 2000 : 15000)
      } catch {
        if (cancelled) return
        setTotalCatalogGames(null)
        timer = setTimeout(tick, 15000)
      }
    }
    tick()

    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [])

  // Debounce search input (300ms delay)
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(searchQuery)
    }, 300)
    return () => clearTimeout(timer)
  }, [searchQuery])

  // Debounce the IGDB "add a game" search a little more conservatively
  // (400ms vs. 300ms for the local catalog search above) since this one
  // hits a real rate-limited external API instead of the local DB — the
  // shared igdb bucket refills at 3.5/sec, so waiting for a pause in
  // typing rather than firing on every keystroke keeps this well under
  // what even the background enrichment jobs already draw from it.
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedAddGameQuery(addGameQuery), 400)
    return () => clearTimeout(timer)
  }, [addGameQuery])

  useEffect(() => {
    const query = debouncedAddGameQuery.trim()
    if (query.length < 2) {
      setIgdbResults([])
      setSearchingIgdb(false)
      return
    }
    let cancelled = false
    setSearchingIgdb(true)
    searchIgdb(query)
      .then((results) => {
        if (!cancelled) setIgdbResults(results)
      })
      .catch(() => {
        if (!cancelled) setIgdbResults([])
      })
      .finally(() => {
        if (!cancelled) setSearchingIgdb(false)
      })
    return () => {
      cancelled = true
    }
  }, [debouncedAddGameQuery])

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
        const freshGames = await getCatalogGames({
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
    getCatalogGames({ 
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
  }, [session?.steamId, debouncedSearch, reloadKey])

  // Load more games
  const loadMore = useCallback(async () => {
    if (!session?.steamId || loadingMore || !hasMore) return
    
    setLoadingMore(true)
    try {
      const newGames = await getCatalogGames({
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
  const uniqueGames = useMemo(() => dedupeCatalogGames(games), [games])

  // The escape hatch for a game the search box can't find at all — e.g.
  // owned only on a platform the catalog has no other way to identify it
  // from. Opens the new game's modal directly rather than making the user
  // re-search for the title they already just told us via the link, since
  // this endpoint is idempotent — an appid already in the catalog is
  // returned as-is, so this also works as "find my game by Steam link"
  // even when a name search would have found it too.
  // Shared by every "add a game" path (Steam link, IGDB pick) — opens the
  // new game's detail modal directly instead of making the user re-search
  // for the title they just identified, with a synthetic in_library:false
  // wrapper matching the shape GET /api/catalog itself uses for an
  // unowned row (see backend _catalog_entry), so GameDetailModal's own
  // inLibrary gating and Ownership section behave identically either way.
  function openGameInLibraryModal(game: import("@/types").Game) {
    setSelectedGame({
      id: 0,
      playtime_minutes: 0,
      playtime_2weeks: 0,
      achievement_count: 0,
      achievement_unlocked: 0,
      achievement_score: 0,
      status: "catalog",
      status_locked: false,
      is_favorite: false,
      hidden: false,
      personal_rating: null,
      notes: null,
      last_played: null,
      in_library: false,
      sources: [],
      game,
    })
  }

  function closeAddGamePanel() {
    setShowAddGame(false)
    setAddGameQuery("")
    setDebouncedAddGameQuery("")
    setIgdbResults([])
    setShowSteamLinkFallback(false)
    setAddGameUrl("")
  }

  async function handleAddCatalogGame() {
    if (submittingAddGame || !addGameUrl.trim()) return
    setSubmittingAddGame(true)
    try {
      const game = await addCatalogGame(addGameUrl.trim())
      closeAddGamePanel()
      openGameInLibraryModal(game)
    } catch {
      toast.error("Couldn't find that game on Steam — check the link and try again.")
    } finally {
      setSubmittingAddGame(false)
    }
  }

  // The result the user actually meant is picked from IGDB search now
  // (see the two debounced effects above) rather than requiring a pasted
  // link — search-igdb only returns unmatched hits, so this step is what
  // actually creates the catalog entry, same idempotent-by-igdb_id
  // contract as the Steam-link path has by steam_appid.
  async function handleAddToLibraryFromIgdb(result: IgdbSearchResult) {
    if (resolvingIgdbId !== null) return
    setResolvingIgdbId(result.igdb_id)
    try {
      const game = await addCatalogGameFromIgdb(result.igdb_id)
      closeAddGamePanel()
      openGameInLibraryModal(game)
    } catch {
      toast.error(`Couldn't add "${result.name}"`)
    } finally {
      setResolvingIgdbId(null)
    }
  }

  // Purpose 2 of "add a game": not owned, not released (or just not
  // bought yet) — reuses the existing Discover wishlist (UserWishlist),
  // same table and endpoints the recommendations page's own wishlist tab
  // already reads from, so a game added here shows up there too.
  async function handleAddToWishlistFromIgdb(result: IgdbSearchResult) {
    if (resolvingIgdbId !== null) return
    setResolvingIgdbId(result.igdb_id)
    try {
      const wishlistedGameId = igdbWishlisted[result.igdb_id]
      if (wishlistedGameId) {
        await removeFromWishlist(wishlistedGameId)
        setIgdbWishlisted((prev) => {
          const next = { ...prev }
          delete next[result.igdb_id]
          return next
        })
        toast.success(`Removed "${result.name}" from your wishlist`)
      } else {
        const game = await addCatalogGameFromIgdb(result.igdb_id)
        await addToWishlist(game.id)
        setIgdbWishlisted((prev) => ({ ...prev, [result.igdb_id]: game.id }))
        toast.success(`Added "${result.name}" to your wishlist`)
      }
    } catch {
      toast.error(`Couldn't update "${result.name}"'s wishlist status`)
    } finally {
      setResolvingIgdbId(null)
    }
  }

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

      <main data-testid="page-container" className="mx-auto w-full max-w-page px-4 md:px-6 py-6 space-y-6">
        {/* Header */}
        <div className="mb-6">
          <div className="flex items-center gap-3 mb-2">
            <Database className="h-8 w-8 text-purple-500" />
            {/* the previous heading utilities were never defined — this title
                rendered as unstyled Inter. Same recipe as every other page. */}
            <h1 className="font-orbitron text-2xl font-bold text-text-primary">
              <span className="gaming-gradient">Game Catalog</span>
            </h1>
          </div>
          <p className="text-text-secondary">
            {totalCatalogGames === null
              ? "Games from all platforms, with the ones you own marked"
              : `${totalCatalogGames.toLocaleString()} games in the master database`}
            {totalCatalogGames !== null && uniqueGames.length > 0 && uniqueGames.length < totalCatalogGames && (
              <> | <span className="text-purple-400">{uniqueGames.length.toLocaleString()} loaded</span></>
            )}
          </p>
        </div>

        {/* Live ingestion progress */}
        {ingestion?.status === "in_progress" && (
          <div className="mb-6 rounded-xl border border-info-500/30 bg-info-500/10 p-4">
            <div className="flex items-center gap-2.5 mb-2">
              <span className="relative flex h-2.5 w-2.5 shrink-0">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-info-400 opacity-75" />
                <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-info-500" />
              </span>
              <p className="text-sm font-medium text-text-primary">
                Building the catalog — batch {ingestion.progress?.current_batch}/
                {ingestion.progress?.total_batches}
              </p>
              <span className="text-sm tabular-nums text-info-300">
                {(ingestion.progress?.percentage ?? 0).toFixed(0)}%
              </span>
            </div>
            <div
              className="h-2 w-full overflow-hidden rounded-full bg-bg-elevated"
              role="progressbar"
              aria-valuenow={Math.round(ingestion.progress?.percentage ?? 0)}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-label="Catalog import progress"
            >
              <div
                className="relative h-full bg-info-500 transition-all duration-500 ease-out"
                style={{ width: `${Math.max(ingestion.progress?.percentage ?? 0, 2)}%` }}
              >
                <div className="absolute inset-0 animate-pulse bg-linear-to-r from-transparent via-white/30 to-transparent" />
              </div>
            </div>
            <p className="mt-2 text-xs text-text-muted">
              {ingestion.progress?.games_ingested.toLocaleString()} games imported so far — this page
              fills in automatically when the import finishes.
            </p>
          </div>
        )}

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
              <div className="mx-auto max-w-md">
                <p className="text-text-muted mb-3">No games found matching your search</p>
                {!showAddGame ? (
                  <button
                    type="button"
                    onClick={() => setShowAddGame(true)}
                    className="text-sm text-purple-400 hover:text-purple-300 hover:underline"
                  >
                    Can&apos;t find it? Search IGDB to add it
                  </button>
                ) : (
                  <div className="text-left">
                    <p className="mb-2 text-center text-xs text-text-muted">
                      Own it physically, or want to track a game that hasn&apos;t released yet?
                      Search for it and add it to your library or wishlist.
                    </p>
                    <div className="relative">
                      <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-text-muted" />
                      <input
                        type="text"
                        value={addGameQuery}
                        onChange={(e) => setAddGameQuery(e.target.value)}
                        placeholder="Search for a game..."
                        autoFocus
                        className="w-full rounded border border-bg-border bg-bg-elevated py-1.5 pl-8 pr-2 text-xs text-text-primary focus:outline-none focus:ring-1 focus:ring-purple-500"
                      />
                    </div>

                    {searchingIgdb && (
                      <div className="flex items-center justify-center gap-1.5 py-3 text-xs text-text-muted">
                        <Loader2 className="h-3 w-3 animate-spin" />
                        Searching...
                      </div>
                    )}

                    {!searchingIgdb && igdbResults.length > 0 && (
                      <ul className="mt-2 max-h-80 space-y-1 overflow-y-auto">
                        {igdbResults.map((result) => {
                          const busy = resolvingIgdbId === result.igdb_id
                          const isWishlisted = result.igdb_id in igdbWishlisted
                          return (
                            <li
                              key={result.igdb_id}
                              className="flex items-center gap-2 rounded-lg border border-bg-border bg-bg-elevated p-2"
                            >
                              <div className="relative h-12 w-9 shrink-0 overflow-hidden rounded bg-bg-base">
                                {result.cover_image && (
                                  <Image
                                    src={result.cover_image}
                                    alt=""
                                    fill
                                    sizes="36px"
                                    className="object-cover"
                                    unoptimized
                                  />
                                )}
                              </div>
                              <div className="min-w-0 flex-1">
                                <p className="truncate text-xs font-medium text-text-primary">{result.name}</p>
                                <p className="text-2xs text-text-muted">
                                  {result.release_year ?? "Unreleased"}
                                </p>
                              </div>
                              <div className="flex shrink-0 items-center gap-1">
                                <button
                                  type="button"
                                  onClick={() => handleAddToWishlistFromIgdb(result)}
                                  disabled={busy}
                                  title={isWishlisted ? "Remove from wishlist" : "Add to wishlist"}
                                  aria-label={`${isWishlisted ? "Remove" : "Add"} ${result.name} ${isWishlisted ? "from" : "to"} wishlist`}
                                  className={cn(
                                    "rounded-full p-1.5 disabled:opacity-50 disabled:cursor-not-allowed",
                                    isWishlisted
                                      ? "text-wishlist-400"
                                      : "text-text-muted hover:bg-wishlist-500/20 hover:text-wishlist-400"
                                  )}
                                >
                                  <Heart className={cn("h-3.5 w-3.5", isWishlisted && "fill-wishlist-400")} />
                                </button>
                                <button
                                  type="button"
                                  onClick={() => handleAddToLibraryFromIgdb(result)}
                                  disabled={busy}
                                  title="Add to library"
                                  aria-label={`Add ${result.name} to library`}
                                  className="rounded-full p-1.5 text-text-muted hover:bg-purple-500/20 hover:text-purple-400 disabled:opacity-50 disabled:cursor-not-allowed"
                                >
                                  <Gamepad2 className="h-3.5 w-3.5" />
                                </button>
                              </div>
                            </li>
                          )
                        })}
                      </ul>
                    )}

                    {!searchingIgdb && debouncedAddGameQuery.trim().length >= 2 && igdbResults.length === 0 && (
                      <p className="py-3 text-center text-xs text-text-muted">Nothing found on IGDB either</p>
                    )}

                    <div className="mt-3 flex items-center justify-between border-t border-bg-border pt-2">
                      {!showSteamLinkFallback ? (
                        <button
                          type="button"
                          onClick={() => setShowSteamLinkFallback(true)}
                          className="text-2xs text-text-muted hover:text-text-secondary hover:underline"
                        >
                          Or paste a Steam link instead
                        </button>
                      ) : (
                        <div className="flex w-full items-center gap-1.5">
                          <input
                            type="text"
                            value={addGameUrl}
                            onChange={(e) => setAddGameUrl(e.target.value)}
                            onKeyDown={(e) => e.key === "Enter" && handleAddCatalogGame()}
                            placeholder="https://store.steampowered.com/app/..."
                            className="min-w-0 flex-1 rounded border border-bg-border bg-bg-elevated px-2 py-1.5 text-xs text-text-primary focus:outline-none focus:ring-1 focus:ring-purple-500"
                          />
                          <Button
                            onClick={handleAddCatalogGame}
                            disabled={submittingAddGame || !addGameUrl.trim()}
                            size="sm"
                          >
                            {submittingAddGame ? "Adding…" : "Add"}
                          </Button>
                        </div>
                      )}
                      <button
                        type="button"
                        onClick={closeAddGamePanel}
                        className="shrink-0 pl-2 text-2xs text-text-muted hover:text-text-secondary"
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div className="mx-auto max-w-md">
                <p className="text-text-primary font-medium mb-1">
                  The master database hasn&apos;t been built yet
                </p>
                <p className="text-sm text-text-muted mb-5">
                  The catalog browses a curated set of games imported from IGDB,
                  so it needs a one-off import. It takes about 3-4 minutes and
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
                        const response = await enrichCatalogGame(game.game.id)
                        
                        if (response.status === "enriched" || response.status === "already_enriched") {
                          // Immediately refetch this specific game to get updated HLTB data
                          const freshGames = await getCatalogGames({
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
                  onWishlistToggle={(gameId, isWishlisted) => {
                    setGames((prev) =>
                      prev.map((g) => (g.game.id === gameId ? { ...g, is_wishlisted: isWishlisted } : g))
                    )
                    toast.success(
                      isWishlisted ? `Added "${game.game.name}" to your wishlist` : `Removed "${game.game.name}" from your wishlist`
                    )
                  }}
                  onFeedbackChange={(gameId, feedbackType) => {
                    setGames((prev) =>
                      prev.map((g) => (g.game.id === gameId ? { ...g, feedback_type: feedbackType } : g))
                    )
                    if (feedbackType === "like") toast.success(`Liked "${game.game.name}" — we'll recommend more like this`)
                    else if (feedbackType === "dislike") toast.success(`Disliked "${game.game.name}" — we'll recommend less like this`)
                    else toast.success("Feedback removed")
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
          open={!!selectedGame}
          onOpenChange={(open) => {
            if (!open) {
              setSelectedGame(null)
              // Refetch catalog to get any newly enriched HLTB data
              if (session?.steamId) {
                getCatalogGames({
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
