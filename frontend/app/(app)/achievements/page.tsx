"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import { RefreshCw, Trophy } from "lucide-react"
import { toast } from "sonner"
import { Skeleton } from "@/components/ui/skeleton"
import { GameDetailModal } from "@/components/GameDetailModal"
import { PlatformSummaryCards } from "@/components/achievements/PlatformSummaryCards"
import { AchievementHighlightStrip } from "@/components/achievements/AchievementHighlightStrip"
import { ActiveTrophyHuntsShelf } from "@/components/achievements/ActiveTrophyHuntsShelf"
import { AchievementGameCard } from "@/components/achievements/AchievementGameCard"
import { getAchievementsHub, getUserGame } from "@/lib/api"
import { cn } from "@/lib/utils"
import type { AchievementsHubResponse, HubPlatform, UserGame } from "@/types"

const PLATFORM_LABELS: Record<HubPlatform, string> = {
  playstation: "PlayStation",
  xbox: "Xbox",
  steam: "Steam",
}

export default function AchievementsPage() {
  const [activePlatform, setActivePlatform] = useState<HubPlatform | null>(null)
  const [data, setData] = useState<AchievementsHubResponse | null>(null)
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [selectedUserGame, setSelectedUserGame] = useState<UserGame | null>(null)
  const [modalOpen, setModalOpen] = useState(false)
  const requestIdRef = useRef(0)

  const loadHub = useCallback(async (platform: HubPlatform | null) => {
    const requestId = ++requestIdRef.current
    setLoading(true)
    setLoadingMore(false)
    setError(null)
    try {
      const res = await getAchievementsHub({ platform })
      if (requestId !== requestIdRef.current) return
      setData(res)
      setPage(res.page)
    } catch {
      if (requestId !== requestIdRef.current) return
      setError("Could not load your trophies and achievements.")
    } finally {
      if (requestId === requestIdRef.current) {
        setLoading(false)
      }
    }
  }, [])

  useEffect(() => {
    void loadHub(activePlatform)
  }, [activePlatform, loadHub])

  const handleSelectPlatform = (platform: HubPlatform) => {
    setActivePlatform((prev) => (prev === platform ? null : platform))
  }

  const handleLoadMore = async () => {
    if (!data || loadingMore || loading || data.games.length >= data.total_games) return
    const nextPage = page + 1
    const requestId = ++requestIdRef.current
    setLoadingMore(true)
    setError(null)
    try {
      const res = await getAchievementsHub({ platform: activePlatform, page: nextPage })
      if (requestId !== requestIdRef.current) return
      setData((prev) =>
        prev
          ? {
              ...res,
              games: [...prev.games, ...res.games],
            }
          : res,
      )
      setPage(res.page)
    } catch {
      if (requestId !== requestIdRef.current) return
      toast.error("Couldn't load more games")
    } finally {
      if (requestId === requestIdRef.current) {
        setLoadingMore(false)
      }
    }
  }

  const handleOpenGame = async (gameId: number) => {
    try {
      const ug = await getUserGame(gameId)
      setSelectedUserGame(ug)
      setModalOpen(true)
    } catch {
      toast.error("Couldn't load game details")
    }
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-purple-500/30 bg-purple-600/15 text-purple-300">
            <Trophy className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <h1 className="font-orbitron text-2xl font-bold tracking-tight text-text-primary">
              Trophies &amp; Achievements
            </h1>
            <p className="text-xs text-text-secondary">
              Select a platform card to focus, or click it again to view all three.
            </p>
          </div>
        </div>
        {data && (
          <p className="text-xs text-text-muted tabular-nums">
            {data.total_games} {data.total_games === 1 ? "game" : "games"}
          </p>
        )}
      </header>

      {error && !data && (
        <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-danger-500/30 bg-bg-card p-8 text-center">
          <p className="text-sm text-danger-300">{error}</p>
          <button
            type="button"
            onClick={() => void loadHub(activePlatform)}
            className="inline-flex items-center gap-2 rounded-lg border border-bg-border bg-bg-elevated px-4 py-2 text-xs font-semibold text-text-primary transition-colors hover:border-purple-500/50"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Retry
          </button>
        </div>
      )}

      {!data && loading && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-44 w-full rounded-xl" />
            ))}
          </div>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {[0, 1].map((i) => (
              <Skeleton key={i} className="h-20 w-full rounded-xl" />
            ))}
          </div>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
            {[0, 1, 2, 3, 4, 5].map((i) => (
              <Skeleton key={i} className="h-64 w-full rounded-xl" />
            ))}
          </div>
        </div>
      )}

      {data && (
        <>
          <PlatformSummaryCards
            summaries={data.summaries}
            activePlatform={activePlatform}
            onSelectPlatform={handleSelectPlatform}
          />

          <AchievementHighlightStrip
            highlights={data.highlights}
            activePlatform={activePlatform}
          />

          <ActiveTrophyHuntsShelf
            hunts={data.active_hunts ?? []}
            onOpen={handleOpenGame}
          />

          {error && (
            <div className="flex items-center justify-between rounded-xl border border-danger-500/30 bg-bg-card px-4 py-3 text-xs text-danger-300">
              <span>{error}</span>
              <button
                type="button"
                onClick={() => void loadHub(activePlatform)}
                className="font-semibold underline hover:text-danger-200"
              >
                Retry
              </button>
            </div>
          )}

          {data.games.length === 0 ? (
            <div className="flex flex-col items-center justify-center gap-2 rounded-xl border border-bg-border bg-bg-card p-12 text-center">
              <Trophy className="h-8 w-8 text-text-muted opacity-60" aria-hidden="true" />
              <h2 className="text-sm font-semibold text-text-primary">
                {activePlatform
                  ? `No games found for ${PLATFORM_LABELS[activePlatform]}`
                  : "No trophies or achievements synced yet"}
              </h2>
              <p className="max-w-md text-xs text-text-muted">
                {activePlatform
                  ? `Sync your ${PLATFORM_LABELS[activePlatform]} library from Settings or select the ${PLATFORM_LABELS[activePlatform]} card again to view all platforms.`
                  : "Sync your PlayStation, Xbox, or Steam library from Settings to track your unlocks and rarity here. Nintendo Switch is excluded because it has no achievement system."}
              </p>
            </div>
          ) : (
            <div className="space-y-4">
              <section
                aria-label="Games with trophies and achievements"
                aria-busy={loading}
                className={cn(
                  "grid grid-cols-1 gap-4 transition-opacity md:grid-cols-2 xl:grid-cols-3",
                  loading && "opacity-60",
                )}
              >
                {data.games.map((card) => (
                  <AchievementGameCard
                    key={`${card.platform}-${card.game_id}`}
                    card={card}
                    onOpen={handleOpenGame}
                  />
                ))}
              </section>

              {data.games.length < data.total_games && (
                <div className="flex flex-col items-center gap-2 pt-2">
                  <p className="text-xs text-text-muted tabular-nums">
                    Showing {data.games.length} of {data.total_games}
                  </p>
                  <button
                    type="button"
                    disabled={loadingMore || loading}
                    onClick={() => void handleLoadMore()}
                    className="inline-flex items-center gap-2 rounded-lg border border-bg-border bg-bg-elevated px-5 py-2 text-xs font-semibold text-text-primary transition-colors hover:border-purple-500/50 disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    {loadingMore ? "Loading..." : "Load more"}
                  </button>
                </div>
              )}
            </div>
          )}
        </>
      )}

      <GameDetailModal
        userGame={selectedUserGame}
        open={modalOpen}
        onOpenChange={setModalOpen}
        onLibraryChanged={() => {
          void loadHub(activePlatform)
        }}
      />
    </div>
  )
}
