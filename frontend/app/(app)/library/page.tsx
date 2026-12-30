"use client"

import { useState, useEffect, useRef, useMemo, useCallback, useId } from "react"
import dynamic from "next/dynamic"
import { useWindowVirtualizer } from "@tanstack/react-virtual"
import { toast } from "sonner"
import { RefreshCw, Loader2, AlertCircle, AlertTriangle, Gamepad2, RotateCcw, Zap, X } from "lucide-react"
import { FilterBar, type FilterState } from "@/components/FilterBar"
import { GameCard } from "@/components/GameCard"
import { ActiveGameCard } from "@/components/ActiveGameCard"
import { EmptyState } from "@/components/ui/empty-state"
import { PageHeader } from "@/components/layout/PageHeader"
import { navIcon } from "@/lib/nav"
import { StatsOverview } from "@/components/StatsOverview"
import { LibrarySourcesCard } from "@/components/LibrarySourcesCard"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import type { UserGame, LibraryStats } from "@/types"
import {
  getLibrary, getCatalogGames, getStats, triggerSync, recalculateStatuses, undoLibraryMerge, ApiError,
  getPlatforms, getPlatformSyncStatus, syncPlatform, type PlatformAccount, type SyncSource,
} from "@/lib/api"
import { useSession } from "@/components/SessionProvider"
import { loadVisibleStatuses, type VisibleCategoryKey } from "@/lib/statuses"
import { availablePlatforms, platformsOf, STEAM_PLATFORM } from "@/lib/platforms"
import { availableSubscriptionFilters, gameMatchesSubscriptionFilter, isSubscriptionFilterValue } from "@/lib/subscriptions"
import { syncTakesOverPage } from "@/lib/syncSources"
import { useSyncStatus } from "@/lib/hooks/useSyncStatus"
import { useSourcesVisibility } from "@/lib/hooks/useSourcesVisibility"
import { useReadyNotice } from "@/lib/hooks/useReadyNotice"
import { useNow } from "@/lib/hooks/useNow"
import { SourcesToggle } from "@/components/SourcesToggle"
import { ReadyNotice } from "@/components/ReadyNotice"

// 1195 lines, only ever needed after a click — code-split it out of this
// page's bundle. Rendered conditionally below (only once modalOpen is
// true), so this also defers the actual chunk fetch, not just the split.
const GameDetailModal = dynamic(
  () => import("@/components/GameDetailModal").then((mod) => mod.GameDetailModal),
  { ssr: false }
)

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
  const { steamId } = useSession()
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
  const [recentMerge, setRecentMerge] = useState<{
    mergeId: number
    loserName: string
    winnerName: string
  } | null>(null)
  const [undoingMerge, setUndoingMerge] = useState(false)
  // One-way flag: GameDetailModal (a code-split, ~1195-line chunk) is only
  // mounted once the user actually opens a card, deferring the chunk fetch
  // — but never unmounted again afterward, so a later close still gets
  // Dialog's own exit handling normally.
  const [hasOpenedModal, setHasOpenedModal] = useState(false)
  const [visibleStatuses, setVisibleStatuses] = useState<VisibleCategoryKey[]>([])
  const [onlyUndatedPlaying, setOnlyUndatedPlaying] = useState(false)
  /** Shown when POST /sync fails to start; background failures show in the sources card */
  const [syncFailureMessage, setSyncFailureMessage] = useState<string | null>(null)
  // Xbox/PSN — linked, available accounts only (steam is handled separately
  // above; an unlinked or "not_configured" platform has nothing to sync).
  const [otherPlatforms, setOtherPlatforms] = useState<PlatformAccount[]>([])
  const [syncingPlatforms, setSyncingPlatforms] = useState<Set<string>>(new Set())
  const platformPollRefs = useRef<Record<string, ReturnType<typeof setInterval>>>({})
  // Polls while a sync this page started is running, and reloads the list in
  // place when any source finishes, so new games appear without a refresh.
  const { status: syncStatus, refresh: refreshSyncStatus } = useSyncStatus(undefined, {
    active: manualSyncing || syncingPlatforms.size > 0,
    // The full-page "syncing" state reloads the library itself once its sync ends.
    onSourceSettled: () => { if (pageState !== "syncing") void loadLibrary({ silent: true }) },
  })
  // Includes a sync running behind the visible game list, reported by the status poll.
  const syncInProgress =
    manualSyncing ||
    pageState === "syncing" ||
    syncingPlatforms.size > 0 ||
    (syncStatus?.sources ?? []).some((s) => s.status === "syncing")
  const sourcesCardId = useId()
  const now = useNow()
  const sourcesCardRef = useRef<HTMLDivElement>(null)
  const sourcesToggleRef = useRef<HTMLButtonElement>(null)
  // After Dismiss, focus goes to the sources card when it is still shown, else to its toggle.
  const readyNoticeFocusTarget = useCallback(
    () => (sourcesCardRef.current && !sourcesCardRef.current.hidden ? sourcesCardRef.current : sourcesToggleRef.current),
    []
  )
  const readyNotice = useReadyNotice(syncStatus, readyNoticeFocusTarget)
  const sourcesCard = useSourcesVisibility(syncStatus, now, readyNotice.notice !== null)

  // ── Tab-switch fade ──────────────────────────────────────────────────────
  const [gridFading, setGridFading] = useState(false)
  const fadeRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const handleFilterChange = useCallback((newFilters: FilterState) => {
    if (newFilters.status !== filters.status) {
      setGridFading(true)
      if (fadeRef.current) clearTimeout(fadeRef.current)
      fadeRef.current = setTimeout(() => setGridFading(false), 80)
      if (newFilters.status !== "playing") setOnlyUndatedPlaying(false)
    }
    setFilters(newFilters)
  }, [filters.status])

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

  const activeGames = useMemo(
    () => sortGames(allGames.filter((g) => Boolean(g.active)), "last_played"),
    [allGames]
  )

  const undatedPlayingGames = useMemo(
    () => allGames.filter((g) => Boolean(g.auto_pause_skipped_no_date)),
    [allGames]
  )

  useEffect(() => {
    if (undatedPlayingGames.length === 0 && onlyUndatedPlaying) {
      setOnlyUndatedPlaying(false)
    }
  }, [undatedPlayingGames.length, onlyUndatedPlaying])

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
    const afterStatus =
      filters.status === "active"
        ? afterFavorites.filter((g) => Boolean(g.active))
        : filters.status
          ? afterFavorites.filter((g) => g.status === filters.status)
          : afterFavorites
    const afterUndated =
      filters.status === "playing" && onlyUndatedPlaying
        ? afterStatus.filter((g) => Boolean(g.auto_pause_skipped_no_date))
        : afterStatus
    // A game owned on two platforms matches either filter — it is one entry
    // with two sources, and hiding it under "Xbox" would be a lie. Same
    // logic extends to a subscription: an Xbox game that's also on Game
    // Pass matches both the "Xbox" and "Game Pass" filters.
    const afterPlatform = filters.platform
      ? afterUndated.filter(
          (g) =>
            platformsOf(g).includes(filters.platform) ||
            gameMatchesSubscriptionFilter(g.subscription_sources, filters.platform)
        )
      : afterUndated
    const afterSearch = filters.search.trim()
      ? afterPlatform.filter((g) => matchesSearch(g, filters.search))
      : afterPlatform
    return sortGames(afterSearch, filters.sort_by)
  }, [allGames, subscriptionCatalogGames, filters, onlyUndatedPlaying])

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
  }, [pageState, activeGames.length, filters.status, undatedPlayingGames.length])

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

  // ── Prefs ─────────────────────────────────────────────────────────────────
  useEffect(() => {
    setVisibleStatuses(loadVisibleStatuses())
  }, [])

  useEffect(() => {
    loadLibrary()
    loadOtherPlatforms()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => () => {
    stopAllPlatformPolling()
    if (fadeRef.current) clearTimeout(fadeRef.current)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // The sources card's status poll also drives this page: while the full-page
  // "syncing" state shows, a finished sync (complete or failed) reloads the
  // library, and an unfinished one updates the progress message.
  useEffect(() => {
    if (pageState !== "syncing" || !syncStatus) return
    if (syncStatus.status === "syncing") {
      setSyncMessage(
        syncStatus.game_count
          ? `Syncing… ${syncStatus.game_count} games imported so far`
          : "Syncing your Steam library — this can take a few minutes for large libraries"
      )
    } else if (syncStatus.status === "complete" || syncStatus.status === "error") {
      setSyncFailureMessage(null)
      void loadLibrary()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [syncStatus, pageState])

  // ── Sync helpers ──────────────────────────────────────────────────────────
  function stopPlatformPolling(platform: string) {
    const handle = platformPollRefs.current[platform]
    if (handle) { clearInterval(handle); delete platformPollRefs.current[platform] }
  }

  function stopAllPlatformPolling() {
    Object.keys(platformPollRefs.current).forEach(stopPlatformPolling)
  }

  /** Linked, available non-Steam accounts; their sync errors show in the sources card. */
  async function loadOtherPlatforms() {
    const list = await getPlatforms().catch(() => null)
    if (!list) return
    setOtherPlatforms(list.filter((p) => p.platform !== "steam" && p.linked && p.available))
  }

  function pollPlatformSync(platform: string) {
    stopPlatformPolling(platform)
    setSyncingPlatforms((prev) => new Set(prev).add(platform))
    platformPollRefs.current[platform] = setInterval(async () => {
      try {
        const s = await getPlatformSyncStatus(platform)
        if (s.status === "error" && s.error) {
          stopPlatformPolling(platform)
          setSyncingPlatforms((prev) => { const next = new Set(prev); next.delete(platform); return next })
          await refreshSyncStatus()
        } else if (s.status === "complete") {
          stopPlatformPolling(platform)
          setSyncingPlatforms((prev) => { const next = new Set(prev); next.delete(platform); return next })
          await loadLibrary({ silent: true })
          await refreshSyncStatus()
        }
      } catch { /* ignore transient errors */ }
    }, 5000)
  }

  async function loadLibrary({ silent = false }: { silent?: boolean } = {}) {
    if (!steamId) return
    if (!silent) setPageState("loading")
    try {
      const [gamesData, statsData] = await Promise.all([
        getLibrary({ limit: 500 }),
        getStats().catch(() => null),
      ])
      setAllGames(gamesData)
      setStats(statsData)
      setPageState("ready")
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        try { await triggerSync() } catch { /* already syncing */ }
        // A fresh status first: the page-state effect below must not read the previous one.
        await refreshSyncStatus()
        if (syncTakesOverPage(allGames.length)) {
          setSyncMessage("Starting your first Steam library sync…")
          setPageState("syncing")
        } else {
          setPageState("ready")
        }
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
      await refreshSyncStatus()
      // Games already on screen stay there: the sources card shows progress.
      if (syncTakesOverPage(allGames.length)) {
        setSyncMessage("Re-syncing your library with Steam…")
        setPageState("syncing")
      }
    } catch (err) {
      if (syncTakesOverPage(allGames.length)) setPageState("ready")
      if (err instanceof ApiError) {
        setSyncFailureMessage(err.message)
      } else {
        setSyncFailureMessage("Could not start sync. Check your connection and try again.")
      }
    } finally {
      setManualSyncing(false)
    }

    // Xbox/PSN run on their own dedicated single-worker queue (never
    // concurrently with each other) — triggering them alongside Steam's
    // own background sync is safe, and each one's own status/error is
    // tracked independently so one platform's expired token never gets
    // hidden behind another platform's success.
    for (const p of otherPlatforms) {
      try {
        await syncPlatform(p.platform)
        pollPlatformSync(p.platform)
      } catch (err) {
        toast.error(err instanceof ApiError ? err.message : `Could not start ${p.label} sync.`)
      }
    }
    void refreshSyncStatus()
  }

  /** The one action on a failing source in the sources card. */
  async function handleSourceAction(source: SyncSource) {
    try {
      if (source.platform === STEAM_PLATFORM) {
        await triggerSync({ force: true })
        await refreshSyncStatus()
        if (syncTakesOverPage(allGames.length)) {
          setSyncMessage("Re-syncing your library with Steam…")
          setPageState("syncing")
        }
      } else {
        await syncPlatform(source.platform)
        pollPlatformSync(source.platform)
      }
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : `Could not start ${source.label} sync.`)
    }
    await refreshSyncStatus()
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

  // Stable handler identities for the memoized GameCard below — a per-card
  // inline closure here would defeat React.memo just as surely as skipping
  // it. onClick/onWishlistToggle now receive the game (or its id + name)
  // back from GameCard itself, so none of these need to close over which
  // specific card they belong to.
  const handleGameUpdate = useCallback((updated: UserGame) => {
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
  }, [])

  const handleCardClick = useCallback((ug: UserGame) => {
    setSelectedGame(ug)
    setModalOpen(true)
    setHasOpenedModal(true)
  }, [])

  const handleWishlistToggle = useCallback((gameId: number, isWishlisted: boolean, gameName: string) => {
    setAllGames((prev) =>
      prev.map((g) => (g.game.id === gameId ? { ...g, is_wishlisted: isWishlisted } : g))
    )
    setSubscriptionCatalogGames((prev) =>
      prev.map((g) => (g.game.id === gameId ? { ...g, is_wishlisted: isWishlisted } : g))
    )
    toast.success(
      isWishlisted ? `Added "${gameName}" to your wishlist` : `Removed "${gameName}" from your wishlist`
    )
  }, [])

  // ── Render ────────────────────────────────────────────────────────────────
  return (
    <>
      <PageHeader
        title="My Library"
        icon={navIcon("/library")}
        subtitle={stats && `${stats.total_games} games · ${stats.total_playtime_hours.toLocaleString()} hours played`}
        actions={
          <div className="flex flex-col items-end gap-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <Button
                onClick={handleRecalculate}
                disabled={recalculating || pageState !== "ready"}
                variant="ghost"
                size="sm"
                className="gap-1.5 text-text-muted hover:text-text-secondary h-8 px-2.5"
                title="Re-apply status logic to existing library data without re-syncing"
              >
                <RotateCcw className={`h-3.5 w-3.5 ${recalculating ? "animate-spin" : ""}`} />
                {recalculating ? "Updating…" : "Update statuses"}
              </Button>
              <Button
                onClick={handleManualSync}
                disabled={syncInProgress}
                variant="secondary"
                size="sm"
                className="gap-2"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${syncInProgress ? "animate-spin" : ""}`} />
                {syncInProgress
                  ? "Syncing…"
                  : otherPlatforms.length > 0 ? "Sync All" : "Sync Steam"}
              </Button>
              {syncStatus && (
                <SourcesToggle
                  ref={sourcesToggleRef}
                  visible={sourcesCard.visible}
                  controls={sourcesCardId}
                  dot={sourcesCard.dot}
                  onToggle={sourcesCard.toggle}
                />
              )}
            </div>
          </div>
        }
      />

      {readyNotice.notice && <ReadyNotice notice={readyNotice.notice} onDismiss={readyNotice.dismiss} />}

      <LibrarySourcesCard
        ref={sourcesCardRef}
        status={syncStatus}
        id={sourcesCardId}
        visible={sourcesCard.visible}
        now={now}
        onAction={handleSourceAction}
      />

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
                <span className="text-text-secondary font-medium">Steam rate limits:</span>{" "}Achievement
                data is fetched at a controlled pace. A library of 500 played games can take up to 2 minutes.
              </p>
            </div>
          </div>
        )}

        {/* ── Error state ── */}
        {pageState === "error" && (
          <EmptyState
            icon={AlertCircle}
            title="Something went wrong"
            description="Something went wrong loading your library. Try syncing again — if the problem persists, the service may be restarting."
            action={<Button onClick={() => void loadLibrary()} variant="secondary" size="sm">Retry</Button>}
          />
        )}

        {/* ── Ready: active shelf + filters + virtual grid ── */}
        {pageState === "ready" && (
          <>
            {activeGames.length > 0 && (
              <section aria-label="Actively Playing" className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Zap className="h-4 w-4 text-purple-400" aria-hidden="true" />
                    <h2 className="font-orbitron text-sm font-semibold uppercase tracking-widest text-text-secondary">
                      Actively Playing
                    </h2>
                    <span className="text-xs text-text-muted">
                      last {stats?.active_window_days ?? 7}{" "}
                      {(stats?.active_window_days ?? 7) === 1 ? "day" : "days"} · {activeGames.length}
                    </span>
                  </div>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3">
                  {activeGames.map((ug) => (
                    <ActiveGameCard
                      key={`active-${ug.game.id}`}
                      userGame={ug}
                      priority
                      onClick={handleCardClick}
                    />
                  ))}
                </div>
              </section>
            )}

            <FilterBar
              filters={filters}
              onChange={handleFilterChange}
              totalCount={visibleGames.length}
              visibleStatuses={visibleStatuses.length > 0 ? visibleStatuses : undefined}
              activeCount={activeGames.length}
              availablePlatforms={platformChoices}
            />

            {filters.status === "playing" && undatedPlayingGames.length > 0 && (
              <div
                role="status"
                className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-warning-500/30 bg-warning-500/10 px-4 py-3 text-sm text-warning-200"
              >
                <div className="flex items-center gap-2">
                  <AlertTriangle className="h-4 w-4 shrink-0 text-warning-400" aria-hidden="true" />
                  <span>
                    {undatedPlayingGames.length} Playing{" "}
                    {undatedPlayingGames.length === 1 ? "game has" : "games have"} no last-played
                    date, so auto-pause skipped{" "}
                    {undatedPlayingGames.length === 1 ? "it" : "them"}.
                  </span>
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => setOnlyUndatedPlaying((prev) => !prev)}
                  className="border-warning-500/40 text-warning-200 hover:bg-warning-500/15"
                >
                  {onlyUndatedPlaying ? "Show all Playing" : "Show only these"}
                </Button>
              </div>
            )}

            {/* Grid wrapper — fades smoothly on status-tab change */}
            <div
              style={{
                opacity: gridFading ? 0 : 1,
                transition: "opacity 160ms ease-in-out",
                minHeight: "200px",
              }}
            >
              {visibleGames.length === 0 ? (
                <EmptyState
                  icon={Gamepad2}
                  title="No games found"
                  description={
                    filters.search || filters.status
                      ? "Try adjusting your filters."
                      : "Your library is empty. Click Sync Steam to import it."
                  }
                />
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
                            onClick={handleCardClick}
                            // Favoriting only makes sense for something you
                            // actually own — a Game-Pass-catalog card that
                            // was never played has no UserGame row for
                            // updateUserGame to find. A real owned row from
                            // GET /api/library never sets in_library at all
                            // (that's a catalog-only field), so only an
                            // explicit `false` (a merged-in, unowned
                            // subscription row) disables this.
                            onFavoriteToggle={ug.in_library !== false ? handleGameUpdate : undefined}
                            onWishlistToggle={handleWishlistToggle}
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
      {recentMerge && (
        <div
          role="status"
          className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-purple-500/30 bg-purple-500/10 px-4 py-3 text-sm text-text-primary"
        >
          <span>
            Merged <strong>{recentMerge.loserName}</strong> into{" "}
            <strong>{recentMerge.winnerName}</strong>.
          </span>
          <div className="flex items-center gap-2">
            <Button
              size="sm"
              variant="outline"
              disabled={undoingMerge}
              onClick={async () => {
                setUndoingMerge(true)
                try {
                  const res = await undoLibraryMerge(recentMerge.mergeId)
                  setSelectedGame(res.winner)
                  setRecentMerge(null)
                  void loadLibrary({ silent: true })
                  toast.success(
                    `Undid merge: restored "${res.restored.game.name}" and "${res.winner.game.name}"`
                  )
                } catch (err) {
                  toast.error(
                    err instanceof ApiError && err.status === 409
                      ? "Could not undo this merge because of a conflict with current library data."
                      : "Failed to undo merge"
                  )
                } finally {
                  setUndoingMerge(false)
                }
              }}
            >
              {undoingMerge ? (
                <Loader2 className="h-3.5 w-3.5 mr-1.5 animate-spin" />
              ) : (
                <RotateCcw className="h-3.5 w-3.5 mr-1.5" />
              )}
              Undo
            </Button>
            <button
              type="button"
              aria-label="Dismiss merge notice"
              onClick={() => setRecentMerge(null)}
              className="rounded p-1 text-text-muted hover:text-text-primary"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}

      {hasOpenedModal && (
        <GameDetailModal
          userGame={selectedGame}
          open={modalOpen}
          onOpenChange={setModalOpen}
          onUpdate={handleGameUpdate}
          libraryGames={allGames}
          onMerge={(survivor, loserName) => {
            setSelectedGame(survivor)
            if (typeof survivor.merge_id === "number") {
              setRecentMerge({
                mergeId: survivor.merge_id,
                loserName: loserName ?? "duplicate entry",
                winnerName: survivor.game.name,
              })
            }
            void loadLibrary({ silent: true })
          }}
        />
      )}
    </>
  )
}
