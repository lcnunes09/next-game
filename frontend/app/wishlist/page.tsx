"use client"

import { useEffect, useState, useMemo } from "react"
import { Heart, BookOpen } from "lucide-react"
import { NavBar } from "@/components/NavBar"
import { DiscoverCard } from "@/components/DiscoverCard"
import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"
import { ADDABLE_PLATFORM_CONFIG } from "@/lib/platforms"
import type { WishlistItem, RecommendationFeedback } from "@/types"
import { getWishlist, getFeedbackHistory, enrichCatalogGame } from "@/lib/api"
import { getSession } from "@/lib/session"

interface Session {
  steamId: string
  name: string
  avatar: string
}

export default function WishlistPage() {
  const [session, setSession] = useState<Session | null>(null)
  const [wishlist, setWishlist] = useState<WishlistItem[]>([])
  const [loading, setLoading] = useState(true)
  const [enrichingHltb, setEnrichingHltb] = useState(false)
  const [feedbackMap, setFeedbackMap] = useState<Map<number, RecommendationFeedback>>(new Map())
  const [platformFilter, setPlatformFilter] = useState<string | "all">("all")

  function refreshWishlist() {
    getWishlist().then(setWishlist).catch(() => {})
  }

  /** Auto-enrich HLTB data for wishlisted games missing it (non-blocking). */
  function enrichHltbForWishlist(items: WishlistItem[]) {
    const needsEnrichment = items.filter((item) => item.game && !item.game.hltb_enriched_at && item.game.id)
    if (needsEnrichment.length === 0) return

    setTimeout(async () => {
      setEnrichingHltb(true)
      for (const item of needsEnrichment) {
        try {
          await enrichCatalogGame(item.game!.id)
        } catch {
          // Silently fail for individual games
        }
      }
      try {
        setWishlist(await getWishlist())
      } catch {
        // Silently fail refresh
      } finally {
        setEnrichingHltb(false)
      }
    }, 100)
  }

  useEffect(() => {
    getSession().then(async (s) => {
      if (!s) return
      setSession(s)
      setLoading(true)
      try {
        const [list, feedbacks] = await Promise.all([getWishlist(), getFeedbackHistory()])
        const map = new Map<number, RecommendationFeedback>()
        feedbacks.forEach((f) => {
          if (!f.removed_at) map.set(f.game_id, f)
        })
        setFeedbackMap(map)
        setWishlist(list)
        enrichHltbForWishlist(list)
      } catch {
        setWishlist([])
      } finally {
        setLoading(false)
      }
    })
  }, [])

  /** Grouped by intended platform. "Not set" always included — it's every new item's default landing spot and must stay discoverable. */
  const wishlistSections = useMemo(() => {
    const byPlatform = new Map<string, WishlistItem[]>()
    const notSet: WishlistItem[] = []
    for (const w of wishlist) {
      if (w.intended_platform) {
        const arr = byPlatform.get(w.intended_platform) ?? []
        arr.push(w)
        byPlatform.set(w.intended_platform, arr)
      } else {
        notSet.push(w)
      }
    }
    const sections: { value: string; label: string; items: WishlistItem[] }[] = ADDABLE_PLATFORM_CONFIG
      .filter((p) => byPlatform.has(p.value))
      .map((p) => ({ value: p.value, label: p.label, items: byPlatform.get(p.value)! }))
    sections.push({ value: "", label: "Not set", items: notSet })
    return sections
  }, [wishlist])
  const visibleWishlistSections = useMemo(
    () => (platformFilter === "all" ? wishlistSections : wishlistSections.filter((s) => s.value === platformFilter)),
    [wishlistSections, platformFilter]
  )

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
        <div>
          <h1 className="font-orbitron text-2xl font-bold text-text-primary">
            <span className="gaming-gradient">Wishlist</span>
          </h1>
          <p className="text-sm text-text-muted mt-0.5">
            Games you&apos;ve saved to get later — grouped by which platform you plan to play them on.
          </p>
        </div>

        {enrichingHltb && (
          <div className="flex items-start gap-2.5 rounded-lg border border-catalog-500/20 bg-catalog-500/10 px-4 py-3 text-sm text-catalog-300">
            <BookOpen className="h-4 w-4 mt-0.5 shrink-0 animate-pulse" />
            <span>Enriching HLTB playtime data in background... Cards will update automatically when complete.</span>
          </div>
        )}

        {loading ? (
          <div className="space-y-3">
            {[...Array(6)].map((_, i) => <Skeleton key={i} className="h-32 rounded-xl" />)}
          </div>
        ) : wishlist.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-12 text-center rounded-xl border border-bg-border bg-bg-card">
            <Heart className="h-10 w-10 text-danger-500/30 mb-3" />
            <h3 className="font-orbitron text-lg text-text-primary mb-2">Your wishlist is empty</h3>
            <p className="text-text-muted text-sm max-w-md">
              Tap the heart on a game in the Catalog or the Discover tab to save it here.
            </p>
          </div>
        ) : (
          <div className="space-y-4">
            {/* Filter chips — narrow to one section; "All" restores every section */}
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => setPlatformFilter("all")}
                className={cn(
                  "rounded-full border px-3 py-1 text-xs font-medium transition-colors",
                  platformFilter === "all"
                    ? "border-purple-500/60 bg-purple-500/20 text-purple-200"
                    : "border-bg-border text-text-muted hover:text-text-primary"
                )}
              >
                All ({wishlist.length})
              </button>
              {wishlistSections.map((s) => (
                <button
                  key={s.value || "not-set"}
                  type="button"
                  onClick={() => setPlatformFilter(s.value)}
                  className={cn(
                    "rounded-full border px-3 py-1 text-xs font-medium transition-colors",
                    platformFilter === s.value
                      ? "border-purple-500/60 bg-purple-500/20 text-purple-200"
                      : "border-bg-border text-text-muted hover:text-text-primary"
                  )}
                >
                  {s.label} ({s.items.length})
                </button>
              ))}
            </div>

            {visibleWishlistSections.map((section) => (
              <div key={section.value || "not-set"} className="space-y-3">
                <h3 className="text-sm font-medium text-text-secondary">
                  {section.label} <span className="text-text-muted">({section.items.length})</span>
                </h3>
                {section.items.length === 0 ? (
                  <p className="text-xs text-text-muted">Nothing here yet.</p>
                ) : (
                  <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                  {section.items.map((w, i) => (
                    <DiscoverCard
                      key={w.game_id}
                      item={w}
                      index={i}
                      isInWishlist
                      hideTasteMetrics
                      showPlatformPicker
                      initialFeedback={feedbackMap.get(w.game_id)}
                      onFeedbackChange={(gameId, feedback) => {
                        setFeedbackMap((prev) => {
                          const next = new Map(prev)
                          if (feedback) {
                            next.set(gameId, feedback)
                          } else {
                            next.delete(gameId)
                          }
                          return next
                        })
                      }}
                      onWishlistChange={refreshWishlist}
                    />
                  ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </main>
    </div>
  )
}
