"use client"

import { useState, useEffect, useRef, useMemo, useCallback } from "react"
import { useWindowVirtualizer } from "@tanstack/react-virtual"
import { toast } from "sonner"
import { RefreshCw, Loader2, AlertCircle, Gamepad2, RotateCcw } from "lucide-react"
import { NavBar } from "@/components/NavBar"
import { FilterBar, type FilterState } from "@/components/FilterBar"
import { GameCard } from "@/components/GameCard"
import { GameDetailModal } from "@/components/GameDetailModal"
import { StatsOverview } from "@/components/StatsOverview"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import type { UserGame, LibraryStats, GameStatus } from "@/types"
import { getLibrary, getCatalogGames, getStats, triggerSync, getSyncStatus, recalculateStatuses, ApiError } from "@/lib/api"
import { getSession } from "@/lib/session"
import { loadVisibleStatuses } from "@/lib/statuses"
import { availablePlatforms, platformsOf } from "@/lib/platforms"
import { availableSubscriptionFilters, gameMatchesSubscriptionFilter, isSubscriptionFilterValue } from "@/lib/subscriptions"
import { formatLocalDate } from "@/lib/utils"

const DEFAULT_FILTERS: FilterState = {
  search: "",
  status: "",
  sort_by: "last_played",
  favorites_only: false,
  platform: "",
}

type PageState = "loading" | "syncing" | "ready" | "error"

// ── Helpers ───────────────────────────────────────────────────────────────────

function matchesSearch(ug: UserGame, query: string): boolean {
  const terms = query.toLowerCase().trim().split(/\s+/).filter(Boolean)
  if (terms.length === 0) return true
  const haystack = [ug.game.name, ug.game.developer ?? ""].join(" ").toLowerCase()
  return terms.every((t) => haystack.includes(t))
}

function sortGames(games: UserGame[], sortBy: FilterState["sort_by"]): UserGame[] {
  const copy = [...games]
  switch (sortBy) {
    case "playtime":
      return copy.sort((a, b) => b.playtime_minutes - a.playtime_minutes)
    case "name":
      return copy.sort((a, b) => a.game.name.localeCompare(b.game.name))
    case "rating":
      return copy.sort((a, b) => (b.personal_rating ?? -1) - (a.personal_rating ?? -1))
    case "last_played":
      return copy.sort((a, b) => {
        const at = a.last_played ? new Date(a.last_played).getTime() : 0
        const bt = b.last_played ? new Date(b.last_played).getTime() : 0
        return bt - at
      })
  }
}

/** Must stay in sync with `useWindowVirtualizer` `estimateSize` below. */
const LIBRARY_VIRTUAL_ROW_HEIGHT = 268

function useColumnCount(): number {
  const [cols, setCols] = useState(5)
  useEffect(() => {
    const update = () => {
      const w = window.innerWidth
      if (w >= 1280) setCols(5)
      else if (w >= 1024) setCols(4)
      else if (w >= 640) setCols(3)
      else setCols(2)
    }
    update()
    window.addEventListener("resize", update, { passive: true })
    return () => window.removeEventListener("resize", update)
  }, [])
  return cols
}

/**
 * How many virtual rows should use `priority` on cover images — approximates
 * “above the fold” from viewport height and grid offset so LCP stays correct
 * after resize and when more than one row is visible.
 */
function usePriorityVirtualRowCount(
  scrollMargin: number,
  gridReady: boolean,
  rowCount: number
): number {
  const [n, setN] = useState(1)
  useEffect(() => {
    if (!gridReady || rowCount === 0) return
    const update = () => {
      const vh = window.innerHeight
      const overhead = scrollMargin + 140
      const visible = Math.max(160, vh - overhead)
      const rowsVisible = Math.max(1, Math.ceil(visible / LIBRARY_VIRTUAL_ROW_HEIGHT))
      const want = Math.min(rowsVisible + 1, rowCount, 15)
      setN(Math.max(1, want))
    }
    update()
    window.addEventListener("resize", update, { passive: true })
    return () => window.removeEventListener("resize", update)
  }, [scrollMargin, gridReady, rowCount])
  return n
}

// ── Component ─────────────────────────────────────────────────────────────────

export default function LibraryPage() {
  const [steamId, setSteamId] = useState("")
  const [session, setSession] = useState<{ steamId: string; name: string; avatar: string } | null>(null)
  const [allGames, setAllGames] = useState<UserGame[]>([])
  // Populated only while a subscription tab (Game Pass, PS Plus) is
  // selected — the whole catalog for that subscription, so the filter can
  // show titles never played, not just the overlap with owned games.
  const [subscriptionCatalogGames, setSubscriptionCatalogGames] = useState<UserGame[]>([])
  const [stats, setStats] = useState<LibraryStats | null>(null)
  const [filters, setFilters] = useState<FilterState>(DEFAULT_FILTERS)
  const [pageState, setPageState] = useState<PageState>("loading")
  const [syncMessage, setSyncMessage] = useState("Importing your Steam library…")
  const [manualSyncing, setManualSyncing] = useState(false)
  const [recalculating, setRecalculating] = useState(false)
  const [selectedGame, setSelectedGame] = useState<UserGame | null>(null)
  const [modalOpen, setModalOpen] = useState(false)
  const [visibleStatuses, setVisibleStatuses] = useState<GameStatus[]>([])
  const [lastSyncAt, setLastSyncAt] = useState<string | null>(null)
  /** Shown when POST /sync fails or GET /sync-status reports a background sync error */
  const [syncFailureMessage, setSyncFailureMessage] = useState<string | null>(null)

  // ── Tab-switch fade ──────────────────────────────────────────────────────
  const [gridFading, setGridFading] = useState(false)
  const fadeRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const handleFilterChange = useCallback((newFilters: FilterState) => {
    if (newFilters.status !== filters.status) {
      setGridFading(true)
      if (fadeRef.current) clearTimeout(fadeRef.current)
      fadeRef.current = setTimeout(() => setGridFading(false), 80)
    }
    setFilters(newFilters)
  }, [filters.status])

  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const gridRef = useRef<HTMLDivElement>(null)
  const columns = useColumnCount()

  // Fetch the full subscription catalog only when that filter tab is
  // active — a real platform or "All" never needs it, and switching to a
  // different subscription simply replaces this state.
  useEffect(() => {
    if (!isSubscriptionFilterValue(filters.platform)) {
      setSubscriptionCatalogGames([])
      return
    }
    let cancelled = false
    getCatalogGames({ subscription: filters.platform, limit: 1000 })
      .then((games) => {
        if (!cancelled) setSubscriptionCatalogGames(games)
      })
      .catch(() => {
        if (!cancelled) setSubscriptionCatalogGames([])
      })
    return () => {
      cancelled = true
    }
  }, [filters.platform])

  // ── Client-side filter + search + sort ────────────────────────────────────
  const visibleGames = useMemo(() => {
    // A subscription filter browses the whole catalog, not just what's
    // already owned — the catalog fetch already reports in_library
    // correctly, so the owned version (real playtime/status/platforms,
    // already in allGames) is never duplicated. allGames itself never sets
    // in_library at all (only the catalog endpoint does) — stamping it
    // true here, only in this browse context, is what lets GameCard's
    // existing "In Library" badge (built for the Catalog page) show up
    // on an owned game while browsing Game Pass/PS Plus, same as there.
    const baseGames = isSubscriptionFilterValue(filters.platform)
      ? [
          ...allGames.map((g) => ({ ...g, in_library: true })),
          ...subscriptionCatalogGames.filter((g) => !g.in_library),
        ]
      : allGames
    const afterFavorites = filters.favorites_only
      ? baseGames.filter((g) => g.is_favorite)
      : baseGames
    const afterStatus = filters.status
      ? afterFavorites.filter((g) => g.status === filters.status)
      : afterFavorites
    // A game owned on two platforms matches either filter — it is one entry
    // with two sources, and hiding it under "Xbox" would be a lie. Same
    // logic extends to a subscription: an Xbox game that's also on Game
    // Pass matches both the "Xbox" and "Game Pass" filters.
    const afterPlatform = filters.platform
      ? afterStatus.filter(
          (g) =>
            platformsOf(g).includes(filters.platform) ||
            gameMatchesSubscriptionFilter(g.subscription_sources, filters.platform)
        )
      : afterStatus
    const afterSearch = filters.search.trim()
      ? afterPlatform.filter((g) => matchesSearch(g, filters.search))
      : afterPlatform
    return sortGames(afterSearch, filters.sort_by)
  }, [allGames, subscriptionCatalogGames, filters])

  // From the whole library, not the filtered view: deriving these from
  // visibleGames would make the tabs vanish the moment one was selected.
  // Subscription chips (Game Pass, PS Plus) trail the real platforms,
  // matching how they were asked for.
  const platformChoices = useMemo(
    () => [...availablePlatforms(allGames), ...availableSubscriptionFilters(allGames)],
    [allGames]
  )

  const rows = useMemo<UserGame[][]>(() => {
    const result: UserGame[][] = []
    for (let i = 0; i < visibleGames.length; i += columns) {
      result.push(visibleGames.slice(i, i + columns))
    }
    return result
  }, [visibleGames, columns])

  // ── Virtual scrolling ─────────────────────────────────────────────────────
  const [scrollMargin, setScrollMargin] = useState(0)
  useEffect(() => {
    if (gridRef.current) setScrollMargin(gridRef.current.offsetTop)
  }, [pageState])

  const rowVirtualizer = useWindowVirtualizer({
    count: rows.length,
    estimateSize: () => LIBRARY_VIRTUAL_ROW_HEIGHT,
    overscan: 2,
    scrollMargin,
  })

  const priorityVirtualRows = usePriorityVirtualRowCount(
    scrollMargin,
    pageState === "ready" && rows.length > 0,
    rows.length
  )

  // ── Session + prefs ───────────────────────────────────────────────────────
  useEffect(() => {
    getSession().then((s) => { if (s) { setSession(s); setSteamId(s.steamId) } })
    setVisibleStatuses(loadVisibleStatuses())
  }, [])

  useEffect(() => {
    if (!steamId) return
    loadLibrary()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [steamId])

  useEffect(() => () => {
    stopPolling()
    if (fadeRef.current) clearTimeout(fadeRef.current)
  }, [])

  // ── Sync helpers ──────────────────────────────────────────────────────────
  function stopPolling() {
    if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null }
  }

  function startPolling() {
    stopPolling()
    pollRef.current = setInterval(async () => {
      try {
        const s = await getSyncStatus()
        if (s.status === "error" && s.error) {
          stopPolling()
          setSyncFailureMessage(s.error)
          setPageState("ready")
          if (s.last_sync_at) setLastSyncAt(s.last_sync_at)
          await loadLibrary()
        } else if (s.status === "complete") {
          stopPolling()
          setSyncFailureMessage(null)
          if (s.last_sync_at) setLastSyncAt(s.last_sync_at)
          await loadLibrary()
        } else if (s.status === "syncing") {
          setSyncMessage(
            s.game_count
              ? `Syncing… ${s.game_count} games imported so far`
              : "Syncing your Steam library — this can take a few minutes for large libraries"
          )
        }
      } catch { /* ignore transient errors */ }
    }, 5000)
  }

  async function loadLibrary() {
    if (!steamId) return
    setPageState("loading")
    try {
      const [gamesData, statsData, syncStatus] = await Promise.all([
        getLibrary({ limit: 500 }),
        getStats().catch(() => null),
        getSyncStatus().catch(() => null),
      ])
      setAllGames(gamesData)
      setStats(statsData)
      if (syncStatus?.last_sync_at) setLastSyncAt(syncStatus.last_sync_at)
      if (syncStatus?.status === "error" && syncStatus.error) {
        setSyncFailureMessage(syncStatus.error)
      } else if (syncStatus?.status === "complete") {
        setSyncFailureMessage(null)
      }
      setPageState("ready")
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setPageState("syncing")
        setSyncMessage("Starting your first Steam library sync…")
        try { await triggerSync() } catch { /* already syncing */ }
        startPolling()
      } else {
        setPageState("error")
      }
    }
  }

  async function handleManualSync() {
    if (!steamId) return
    setManualSyncing(true)
    setSyncFailureMessage(null)
    try {
      await triggerSync({ force: true })
      setPageState("syncing")
      setSyncMessage("Re-syncing your library with Steam…")
      startPolling()
    } catch (err) {
      setPageState("ready")
      if (err instanceof ApiError) {
        setSyncFailureMessage(err.message)
      } else {
        setSyncFailureMessage("Could not start sync. Check your connection and try again.")
      }
    } finally {
      setManualSyncing(false)
    }
  }

  async function handleRecalculate() {
    if (!steamId) return
    setRecalculating(true)
    try {
      await recalculateStatuses()
      // Reload library to reflect updated statuses
      await loadLibrary()
    } finally {
      setRecalculating(false)
    }
  }

  function handleGameUpdate(updated: UserGame) {
    setAllGames((prev) =>
      updated.hidden
        ? prev.filter((g) => g.id !== updated.id)
        : prev.map((g) => (g.id === updated.id ? updated : g))
    )
    // A status/rating/favorite edit can shift the status-breakdown counts
    // (and anything else derived from them) in the stats header — it was
    // left showing whatever was fetched at page load until the next full
    // reload, silently stale after every single edit made from the modal.
    getStats().then(setStats).catch(() => null)
  }

  // ── Render ────────────────────────────────────────────────────────────────
  return (
    <>
      {session && <NavBar session={session} />}

      <main data-testid="page-container" className="mx-auto w-full max-w-page px-4 md:px-6 py-6 space-y-6">
        {/* Header */}
        {/* Stacks under sm: title + two sync buttons side by side overflowed a
            390px viewport once the heading font actually applied. */}
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
          <div className="min-w-0">
            <h1 className="font-orbitron text-2xl font-bold text-text-primary">
              My <span className="gaming-gradient">Library</span>
            </h1>
            {stats && (
              <p className="text-sm text-text-muted mt-0.5">
                {stats.total_games} games · {stats.total_playtime_hours.toLocaleString()} hours played
              </p>
            )}
          </div>

          {/* Sync controls */}
          <div className="flex flex-col gap-1.5 sm:shrink-0 sm:items-end">
            <div className="flex flex-wrap items-center gap-2">
              <Button
                onClick={handleRecalculate}
                disabled={recalculating || pageState !== "ready"}
                variant="ghost"
                size="sm"
                className="gap-1.5 text-text-muted hover:text-text-secondary h-8 px-2.5"
                title="Re-apply status logic to existing data without re-fetching from Steam"
              >
                <RotateCcw className={`h-3.5 w-3.5 ${recalculating ? "animate-spin" : ""}`} />
                {recalculating ? "Updating…" : "Update statuses"}
              </Button>
              <Button
                onClick={handleManualSync}
                disabled={manualSyncing || pageState === "syncing"}
                variant="secondary"
                size="sm"
                className="gap-2"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${manualSyncing || pageState === "syncing" ? "animate-spin" : ""}`} />
                {manualSyncing || pageState === "syncing" ? "Syncing…" : "Sync Steam"}
              </Button>
            </div>
            {lastSyncAt && (
              <span className="text-xs text-text-muted">
                Last sync: {formatLocalDate(lastSyncAt)}
              </span>
            )}
          </div>
        </div>

        {stats && <StatsOverview stats={stats} />}

        {syncFailureMessage && pageState === "ready" && (
          <div
            role="alert"
            className="flex items-start gap-3 rounded-lg border border-danger-500/40 bg-danger-950/30 px-4 py-3 text-sm text-text-primary"
          >
            <AlertCircle className="h-5 w-5 text-danger-400 shrink-0 mt-0.5" aria-hidden />
            <div className="min-w-0 flex-1 space-y-2">
              <p className="font-medium text-danger-200">Steam sync issue</p>
              <p className="text-text-muted wrap-break-word">{syncFailureMessage}</p>
              <button
                type="button"
                className="text-xs text-text-secondary underline hover:text-text-primary"
                onClick={() => setSyncFailureMessage(null)}
              >
                Dismiss
              </button>
            </div>
          </div>
        )}

        {/* ── Loading skeleton ── */}
        {pageState === "loading" && (
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-4">
            {[...Array(20)].map((_, i) => (
              <div key={i} className="rounded-xl overflow-hidden">
                <Skeleton className="aspect-460/215 w-full" />
                <div className="p-3 space-y-2 bg-bg-card">
                  <Skeleton className="h-4 w-3/4" />
                  <Skeleton className="h-3 w-1/2" />
                </div>
              </div>
            ))}
          </div>
        )}

        {/* ── Syncing state ── */}
        {pageState === "syncing" && (
          <div className="flex flex-col items-center justify-center py-24 text-center space-y-6">
            <div className="relative">
              <Gamepad2 className="h-16 w-16 text-purple-500 opacity-20" />
              <Loader2 className="h-8 w-8 text-purple-500 animate-spin absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2" />
            </div>
            <div className="space-y-2">
              <h2 className="font-orbitron text-xl font-bold text-text-primary">Syncing your Steam library</h2>
              <p className="text-text-muted text-sm max-w-md">{syncMessage}</p>
            </div>
            <div className="flex items-start gap-2 bg-bg-card border border-bg-border rounded-lg px-4 py-3 max-w-md text-left">
              <AlertCircle className="h-4 w-4 text-warning-400 shrink-0 mt-0.5" />
              <p className="text-xs text-text-muted">
                <span className="text-text-secondary font-medium">Steam rate limits:</span> Achievement
                data is fetched at a controlled pace. A library of 500 played games can take up to 2 minutes.
              </p>
            </div>
          </div>
        )}

        {/* ── Error state ── */}
        {pageState === "error" && (
          <div className="flex flex-col items-center justify-center py-20 text-center space-y-4">
            <AlertCircle className="h-12 w-12 text-danger-500 opacity-60" />
            <h2 className="font-orbitron text-lg text-text-primary">Something went wrong</h2>
            <p className="text-text-muted text-sm">Something went wrong loading your library. Try syncing again — if the problem persists, the service may be restarting.</p>
            <Button onClick={loadLibrary} variant="secondary" size="sm">Retry</Button>
          </div>
        )}

        {/* ── Ready: filters + virtual grid ── */}
        {pageState === "ready" && (
          <>
            <FilterBar
              filters={filters}
              onChange={handleFilterChange}
              totalCount={visibleGames.length}
              visibleStatuses={visibleStatuses.length > 0 ? visibleStatuses : undefined}
              availablePlatforms={platformChoices}
            />

            {/* Grid wrapper — fades smoothly on status-tab change */}
            <div
              style={{
                opacity: gridFading ? 0 : 1,
                transition: "opacity 160ms ease-in-out",
                minHeight: "200px",
              }}
            >
              {visibleGames.length === 0 ? (
                <div className="flex flex-col items-center justify-center py-20 text-center">
                  <div className="text-5xl mb-4">🎮</div>
                  <h2 className="font-orbitron text-lg text-text-primary mb-2">No games found</h2>
                  <p className="text-text-muted text-sm max-w-sm">
                    {filters.search || filters.status
                      ? "Try adjusting your filters."
                      : "Your library is empty. Click Sync Steam to import it."}
                  </p>
                </div>
              ) : (
                <div
                  ref={gridRef}
                  style={{ height: `${rowVirtualizer.getTotalSize()}px`, position: "relative" }}
                >
                  {rowVirtualizer.getVirtualItems().map((vRow) => (
                    <div
                      key={vRow.key}
                      data-index={vRow.index}
                      ref={rowVirtualizer.measureElement}
                      style={{
                        position: "absolute",
                        top: 0,
                        left: 0,
                        width: "100%",
                        transform: `translateY(${vRow.start - scrollMargin}px)`,
                      }}
                    >
                      <div
                        className="grid gap-4 pb-4"
                        style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}
                      >
                        {rows[vRow.index].map((ug) => (
                          <GameCard
                            key={ug.game.id}
                            userGame={ug}
                            priority={vRow.index < priorityVirtualRows}
                            // A landscape Steam banner cropped into a
                            // portrait frame just loses a bit off the
                            // sides — tolerable, and how Catalog's grid
                            // already treats every card uniformly. Mixing
                            // per-card aspect ratios instead left rows
                            // visibly jagged wherever a landscape card
                            // (Steam) sat next to a portrait one (IGDB
                            // cover, or Xbox/PSN's own square icons —
                            // confirmed square, not landscape, by fetching
                            // real examples), since each row's height
                            // follows its tallest card.
                            usePortraitCover
                            onClick={() => { setSelectedGame(ug); setModalOpen(true) }}
                            // Favoriting only makes sense for something you
                            // actually own — a Game-Pass-catalog card that
                            // was never played has no UserGame row for
                            // updateUserGame to find. A real owned row from
                            // GET /api/library never sets in_library at all
                            // (that's a catalog-only field), so only an
                            // explicit `false` (a merged-in, unowned
                            // subscription row) disables this.
                            onFavoriteToggle={ug.in_library !== false ? (updated) => handleGameUpdate(updated) : undefined}
                            onWishlistToggle={(gameId, isWishlisted) => {
                              setAllGames((prev) =>
                                prev.map((g) => (g.game.id === gameId ? { ...g, is_wishlisted: isWishlisted } : g))
                              )
                              setSubscriptionCatalogGames((prev) =>
                                prev.map((g) => (g.game.id === gameId ? { ...g, is_wishlisted: isWishlisted } : g))
                              )
                              toast.success(
                                isWishlisted
                                  ? `Added "${ug.game.name}" to your wishlist`
                                  : `Removed "${ug.game.name}" from your wishlist`
                              )
                            }}
                          />
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </>
        )}
      </main>

      <GameDetailModal
        userGame={selectedGame}
        open={modalOpen}
        onOpenChange={setModalOpen}
        onUpdate={handleGameUpdate}
      />
    </>
  )
}
