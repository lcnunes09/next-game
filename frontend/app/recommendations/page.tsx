"use client"

import { useState, useEffect, useRef, useMemo } from "react"
import { Sparkles, RefreshCw, MessageSquare, AlertCircle, CheckCircle2, BookOpen, Compass, Heart, Hourglass } from "lucide-react"
import { NavBar } from "@/components/NavBar"
import { RecommendationCard } from "@/components/RecommendationCard"
import { DiscoverCard } from "@/components/DiscoverCard"
import { ContinuePlayingCard } from "@/components/ContinuePlayingCard"
import { OnboardingModal, type OnboardingData } from "@/components/OnboardingModal"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"
import { ADDABLE_PLATFORM_CONFIG } from "@/lib/platforms"
import type { Recommendation, DiscoverItem, WishlistItem, UserGame, RecommendationFeedback, ContinuePlayingItem } from "@/types"
import {
  getRecommendations,
  refreshRecommendations,
  refreshDiscover,
  getRefreshStatus,
  moodSearch,
  getDiscoverRecommendations,
  getWishlist,
  getContinuePlaying,
  enrichCatalogGame,
  getProfile,
  submitQuestionnaire,
  updateProfile,
  getLibrary,
  getFeedbackHistory,
} from "@/lib/api"
import { getSession } from "@/lib/session"
import { SimpleMarkdown } from "@/components/SimpleMarkdown"

type Banner = { type: "info" | "warn" | "success" | "error"; message: string }

export default function RecommendationsPage() {
  const [session, setSession] = useState<{ steamId: string; name: string; avatar: string } | null>(null)
  const [steamId, setSteamId] = useState("")
  const [recs, setRecs] = useState<Recommendation[]>([])
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [banner, setBanner] = useState<Banner | null>(null)
  const [moodQuery, setMoodQuery] = useState("")
  const [moodResult, setMoodResult] = useState("")
  const [moodLoading, setMoodLoading] = useState(false)
  const [activeTab, setActiveTab] = useState<"library" | "discover" | "wishlist" | "continuing">("library")
  const [discoverItems, setDiscoverItems] = useState<DiscoverItem[]>([])
  const [wishlist, setWishlist] = useState<WishlistItem[]>([])
  const [continuePlaying, setContinuePlaying] = useState<ContinuePlayingItem[]>([])
  const [loadingContinuePlaying, setLoadingContinuePlaying] = useState(false)
  /** Main Discover list hides games pinned to wishlist (instant UX + matches backend exclusion). */
  const discoverItemsForMainList = useMemo(() => {
    const wl = new Set(wishlist.map((w) => w.game_id))
    return discoverItems.filter((d) => !wl.has(d.game_id))
  }, [discoverItems, wishlist])
  const [platformFilter, setPlatformFilter] = useState<string | "all">("all")
  /** Wishlist grouped by intended platform. "Not set" always included — it's every new item's default landing spot and must stay discoverable. */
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
  const [loadingDiscover, setLoadingDiscover] = useState(false)
  const [discoverRefreshing, setDiscoverRefreshing] = useState(false)
  const [enrichingHltb, setEnrichingHltb] = useState(false)
  const [enrichingDiscoverHltb, setEnrichingDiscoverHltb] = useState(false)
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)
  
  // Phase 1: Onboarding state
  const [showOnboarding, setShowOnboarding] = useState(false)
  const [userGames, setUserGames] = useState<UserGame[]>([])
  
  // Feedback state - fetched once at page level
  const [feedbackMap, setFeedbackMap] = useState<Map<number, RecommendationFeedback>>(new Map())

  // Auto-enrich HLTB data for recommendations (non-blocking)
  function enrichHltbForRecommendations(steamId: string, recommendations: Recommendation[]) {
    const needsEnrichment = recommendations.filter(
      (rec) => rec.game && !rec.game.hltb_enriched_at && rec.game.id
    )
    
    if (needsEnrichment.length === 0) return
    
    // Run enrichment in background without blocking the UI
    setTimeout(async () => {
      setEnrichingHltb(true)
      
      // Enrich in batches to avoid overwhelming the API
      for (const rec of needsEnrichment) {
        try {
          await enrichCatalogGame(rec.game!.id)
        } catch {
          // Silently fail for individual games
        }
      }
      
      // Refresh recommendations to show updated HLTB data
      try {
        const updated = await getRecommendations(20)
        setRecs(updated)
      } catch {
        // Silently fail refresh
      } finally {
        setEnrichingHltb(false)
      }
    }, 100) // Small delay to let UI render first
  }

  // Auto-enrich HLTB data for discover items (non-blocking)
  function enrichHltbForDiscoverItems(steamId: string, items: DiscoverItem[]) {
    const needsEnrichment = items.filter(
      (item) => item.game && !item.game.hltb_enriched_at && item.game.id
    )
    
    if (needsEnrichment.length === 0) return
    
    // Run enrichment in background without blocking the UI
    setTimeout(async () => {
      setEnrichingDiscoverHltb(true)
      
      // Enrich in batches
      for (const item of needsEnrichment) {
        try {
          await enrichCatalogGame(item.game!.id)
        } catch {
          // Silently fail for individual games
        }
      }
      
      // Refresh discover + wishlist to show updated HLTB data
      try {
        const [updated, wl] = await Promise.all([getDiscoverRecommendations(20), getWishlist()])
        const wishlistIds = new Set(wl.map((w) => w.game_id))
        setDiscoverItems(updated.filter((d) => !wishlistIds.has(d.game_id)))
        setWishlist(wl)
      } catch {
        // Silently fail refresh
      } finally {
        setEnrichingDiscoverHltb(false)
      }
    }, 100) // Small delay to let UI render first
  }

  useEffect(() => {
    getSession().then(async (s) => {
      if (!s) return
      setSession(s)
      setSteamId(s.steamId)

      // Check if user needs onboarding. The modal renders as an overlay on
      // top of the page (see the JSX below), not in place of it — it used to
      // `return` here before ever loading recs, so dismissing the modal left
      // an empty page behind it even though persisted recs existed. Onboarding
      // and rec-loading are independent now: both always run.
      try {
        const profile = await getProfile()
        if (!profile.questionnaire_completed_at) {
          const library = await getLibrary()
          setUserGames(library)
          setShowOnboarding(true)
        }
      } catch (error) {
        console.error("Failed to check onboarding status:", error)
      }

      // Load existing recs and feedback in parallel
      setLoading(true)
      try {
        const [existing, feedbacks] = await Promise.all([
          getRecommendations(20),
          getFeedbackHistory()
        ])
        // Build feedback map and filter out dismissed (defense in depth: backend should already filter)
        const map = new Map<number, RecommendationFeedback>()
        const dismissedIds = new Set<number>()
        feedbacks.forEach(f => {
          if (!f.removed_at) {
            map.set(f.game_id, f)
            if (f.feedback_type === "dismiss") dismissedIds.add(f.game_id)
          }
        })
        setFeedbackMap(map)
        setRecs(existing.filter(r => !dismissedIds.has(r.game_id)))
        
        // Auto-enrich HLTB data for recommendations without it
        enrichHltbForRecommendations(s.steamId, existing.filter(r => !dismissedIds.has(r.game_id)))
      } catch {
        setRecs([])
      } finally {
        setLoading(false)
      }

      // Check enrichment status on mount and warn if games are unenriched
      try {
        const status = await getRefreshStatus()
        if (!status.running && status.igdb_total > 0 && status.igdb_enriched < status.igdb_total) {
          const missing = status.igdb_total - status.igdb_enriched
          setBanner({
            type: "warn",
            message: `${missing} game${missing > 1 ? "s" : ""} in your library don't have metadata yet. Click "Generate Recommendations" to fetch it and update your picks.`,
          })
        }
      } catch {
        // non-critical
      }
    })
  }, [])

  useEffect(() => () => { if (pollRef.current) clearInterval(pollRef.current) }, [])

  async function handleOnboardingComplete(data: OnboardingData) {
    if (!steamId) return
    
    try {
      // Submit questionnaire
      await submitQuestionnaire(data.questionnaireResponses)
      
      // Update taste description if provided
      if (data.tasteDescription.trim()) {
        await updateProfile({ taste_description: data.tasteDescription })
      }
      
      // Mark selected games as favorites
      // TODO: Add API endpoint to bulk-update favorites once library API supports it
      
      setShowOnboarding(false)
      
      // Load recommendations and feedback now that profile is complete
      setLoading(true)
      try {
        const [existing, feedbacks] = await Promise.all([
          getRecommendations(20),
          getFeedbackHistory()
        ])
        const dismissedIds = new Set(feedbacks.filter(f => !f.removed_at && f.feedback_type === "dismiss").map(f => f.game_id))
        const map = new Map<number, RecommendationFeedback>()
        feedbacks.forEach(f => {
          if (!f.removed_at) map.set(f.game_id, f)
        })
        setFeedbackMap(map)
        setRecs(existing.filter(r => !dismissedIds.has(r.game_id)))
        enrichHltbForRecommendations(steamId, existing.filter(r => !dismissedIds.has(r.game_id)))
      } catch {
        setRecs([])
      } finally {
        setLoading(false)
      }
      
      setBanner({
        type: "success",
        message: "Profile setup complete! Your recommendations will improve as you use the app.",
      })
    } catch (error) {
      console.error("Failed to complete onboarding:", error)
      alert("Failed to save your preferences. Please try again.")
    }
  }

  useEffect(() => {
    if ((activeTab !== "discover" && activeTab !== "wishlist") || !steamId) return
    setLoadingDiscover(true)
    Promise.all([getDiscoverRecommendations(20), getWishlist(), getFeedbackHistory()])
      .then(([discover, list, feedbacks]) => {
        const dismissedIds = new Set(feedbacks.filter(f => !f.removed_at && f.feedback_type === "dismiss").map(f => f.game_id))
        const wishlistIds = new Set(list.map((w) => w.game_id))
        const filtered = discover.filter(
          (d) => !dismissedIds.has(d.game_id) && !wishlistIds.has(d.game_id),
        )
        setDiscoverItems(filtered)
        setWishlist(list)
        setFeedbackMap(prev => {
          const next = new Map(prev)
          feedbacks.forEach(f => {
            if (!f.removed_at) next.set(f.game_id, f)
          })
          return next
        })
        const forEnrichment: DiscoverItem[] = [...filtered]
        const seen = new Set(filtered.map((d) => d.game_id))
        for (const w of list) {
          if (!seen.has(w.game_id)) {
            seen.add(w.game_id)
            forEnrichment.push(w)
          }
        }
        enrichHltbForDiscoverItems(steamId, forEnrichment)
      })
      .catch(() => {
        setDiscoverItems([])
        setWishlist([])
      })
      .finally(() => setLoadingDiscover(false))
  }, [activeTab, steamId])

  useEffect(() => {
    if (activeTab !== "continuing" || !steamId) return
    setLoadingContinuePlaying(true)
    getContinuePlaying(10)
      .then(setContinuePlaying)
      .catch(() => setContinuePlaying([]))
      .finally(() => setLoadingContinuePlaying(false))
  }, [activeTab, steamId])

  /** Caps the auto-retry below at one extra attempt — without this, a refresh
   * that always ends in zero recs (e.g. a save failing server-side) retried
   * itself every 2s forever, stuck showing "Finalising recommendations…"
   * indefinitely instead of ever surfacing a real error. */
  const MAX_AUTO_RETRIES = 1

  function startPolling(autoRetryCount = 0) {
    if (pollRef.current) clearInterval(pollRef.current)

    pollRef.current = setInterval(async () => {
      try {
        const { running, igdb_enriched, igdb_total } = await getRefreshStatus()

        if (running) {
          if (igdb_enriched < igdb_total) {
            setBanner({ type: "info", message: `Fetching game metadata… ${igdb_enriched} / ${igdb_total} games enriched.` })
          } else {
            setBanner({ type: "info", message: "Training recommendation model from your library…" })
          }
          return
        }

        // Job done — fetch fresh recs
        clearInterval(pollRef.current!)
        pollRef.current = null

        const fresh = await getRecommendations(20)
        setRecs(fresh)
        setRefreshing(false)

        if (fresh.length > 0) {
          setBanner({ type: "success", message: `${fresh.length} recommendations generated from your backlog.` })
        } else if (igdb_enriched === 0) {
          setBanner({
            type: "error",
            message: "Game metadata couldn't be fetched — check your IGDB credentials in .env, then try again.",
          })
        } else if (autoRetryCount < MAX_AUTO_RETRIES) {
          // All enriched but still no recs → try one more time automatically
          setBanner({ type: "info", message: "Finalising recommendations…" })
          try {
            await refreshRecommendations()
            startPolling(autoRetryCount + 1)
          } catch {
            setBanner({ type: "warn", message: "Couldn't generate recommendations. Make sure you have unplayed games in your backlog." })
            setRefreshing(false)
          }
        } else {
          setBanner({
            type: "error",
            message: "Couldn't generate recommendations after retrying. Please try again later.",
          })
          setRefreshing(false)
        }
      } catch {
        // transient — keep polling
      }
    }, 2000)
  }

  async function handleRefresh() {
    if (!steamId) return

    if (activeTab === "library") {
      if (refreshing) return
      setRefreshing(true)
      setBanner({ type: "info", message: "Refreshing library recommendations…" })
      try {
        await refreshRecommendations()
        startPolling()
      } catch {
        setRefreshing(false)
        setBanner({ type: "error", message: "Couldn't start. Please try again." })
      }
      return
    }

    if (activeTab === "discover" || activeTab === "wishlist") {
      if (discoverRefreshing) return
      setDiscoverRefreshing(true)
      const onWishlistTab = activeTab === "wishlist"
      try {
        await refreshDiscover()
        setBanner({
          type: "info",
          message: onWishlistTab
            ? "Catalog is refreshing in the background (1–2 min). Your wishlist will reload when complete."
            : "Discover catalog is refreshing in the background (1–2 min). Will auto-reload when complete.",
        })

        setTimeout(async () => {
          try {
            const [discover, list, feedbacks] = await Promise.all([
              getDiscoverRecommendations(20),
              getWishlist(),
              getFeedbackHistory(),
            ])
            const dismissedIds = new Set(
              feedbacks.filter((f) => !f.removed_at && f.feedback_type === "dismiss").map((f) => f.game_id),
            )
            const wishlistIds = new Set(list.map((w) => w.game_id))
            setDiscoverItems(
              discover.filter((d) => !dismissedIds.has(d.game_id) && !wishlistIds.has(d.game_id)),
            )
            setWishlist(list)
            setBanner({
              type: "success",
              message: onWishlistTab
                ? "Catalog refreshed. Wishlist is up to date."
                : "Discover catalog refreshed successfully!",
            })
          } catch {
            setBanner({
              type: "warn",
              message: onWishlistTab
                ? "Refresh finished, but couldn't reload data. Try refreshing the page."
                : "Discover refresh completed, but couldn't reload data. Try refreshing the page.",
            })
          } finally {
            setDiscoverRefreshing(false)
          }
        }, 120000)
      } catch {
        setDiscoverRefreshing(false)
        setBanner({
          type: "error",
          message: onWishlistTab
            ? "Couldn't start catalog refresh. Check that Celery is running."
            : "Couldn't start discover refresh. Check that Celery is running.",
        })
      }
      return
    }

    if (activeTab === "continuing") {
      if (loadingContinuePlaying) return
      setLoadingContinuePlaying(true)
      try {
        setContinuePlaying(await getContinuePlaying(10))
      } catch {
        setBanner({ type: "error", message: "Couldn't reload. Please try again." })
      } finally {
        setLoadingContinuePlaying(false)
      }
    }
  }

  async function handleMoodSearch() {
    if (!steamId || !moodQuery.trim()) return
    setMoodLoading(true)
    setMoodResult("")
    try {
      const { response } = await moodSearch(moodQuery)
      setMoodResult(response)
    } catch {
      setMoodResult("The AI assistant is unavailable right now. Try again in a moment.")
    } finally {
      setMoodLoading(false)
    }
  }

  const bannerColors: Record<string, string> = {
    info:    "bg-purple-600/10 border-purple-600/20 text-purple-300",
    warn:    "bg-amber-500/10  border-amber-500/20  text-amber-300",
    success: "bg-green-500/10  border-green-500/20  text-green-300",
    error:   "bg-red-600/10   border-red-600/20   text-red-300",
  }

  const isRefreshingCurrentTab =
    activeTab === "library"
      ? refreshing
      : activeTab === "continuing"
        ? loadingContinuePlaying
        : discoverRefreshing

  return (
    <>
      {session && <NavBar session={session} />}
      
      {/* Onboarding Modal */}
      {showOnboarding && steamId && (
        <OnboardingModal
          isOpen={showOnboarding}
          onClose={() => setShowOnboarding(false)}
          onComplete={handleOnboardingComplete}
          userGames={userGames}
        />
      )}

      <main className="mx-auto max-w-4xl px-4 md:px-6 py-6 space-y-6">
        {/* Header */}
        <div className="flex items-start justify-between">
          <div>
            <h1 className="font-orbitron text-2xl font-bold text-text-primary">
              <span className="gaming-gradient">For You</span>
            </h1>
            <p className="text-sm text-text-muted mt-0.5">
              Backlog picks tailored to your taste — based on what you&apos;ve played and loved
            </p>
          </div>
          <Button
            onClick={handleRefresh}
            disabled={isRefreshingCurrentTab}
            variant="secondary"
            size="sm"
            className="gap-2 shrink-0"
            aria-label={
              activeTab === "library"
                ? refreshing
                  ? "Generating recommendations"
                  : "Refresh library recommendations"
                : activeTab === "continuing"
                  ? loadingContinuePlaying
                    ? "Reloading"
                    : "Reload continue playing"
                  : discoverRefreshing
                    ? activeTab === "wishlist"
                      ? "Refreshing catalog"
                      : "Refreshing discover catalog"
                    : activeTab === "wishlist"
                      ? "Refresh catalog for wishlist"
                      : "Refresh discover catalog"
            }
          >
            <RefreshCw className={cn("h-3.5 w-3.5", isRefreshingCurrentTab && "animate-spin")} />
            {activeTab === "library"
              ? refreshing
                ? "Generating…"
                : "Refresh"
              : activeTab === "continuing"
                ? loadingContinuePlaying
                  ? "Reloading…"
                  : "Refresh"
                : discoverRefreshing
                  ? "Refreshing…"
                  : "Refresh"}
          </Button>
        </div>

        {/* Tabs: Library | Discover | Wishlist */}
        <div className="rounded-lg border border-bg-border bg-bg-elevated/50 p-1">
          <div
            className="flex flex-wrap gap-1"
            role="tablist"
            aria-label="Recommendations scope"
          >
            <button
              type="button"
              onClick={() => setActiveTab("library")}
              className={`flex items-center gap-2 rounded-md px-4 py-2.5 text-sm font-medium transition-colors ${
                activeTab === "library"
                  ? "bg-purple-600/20 text-purple-400"
                  : "text-text-muted hover:bg-bg-border/50 hover:text-text-secondary"
              }`}
              aria-selected={activeTab === "library"}
              role="tab"
            >
              <BookOpen className="h-4 w-4" />
              From your library
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("discover")}
              className={`flex items-center gap-2 rounded-md px-4 py-2.5 text-sm font-medium transition-colors ${
                activeTab === "discover"
                  ? "bg-purple-600/20 text-purple-400"
                  : "text-text-muted hover:bg-bg-border/50 hover:text-text-secondary"
              }`}
              aria-selected={activeTab === "discover"}
              role="tab"
            >
              <Compass className="h-4 w-4" />
              Discover (outside your library)
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("wishlist")}
              className={`flex items-center gap-2 rounded-md px-4 py-2.5 text-sm font-medium transition-colors ${
                activeTab === "wishlist"
                  ? "bg-purple-600/20 text-purple-400"
                  : "text-text-muted hover:bg-bg-border/50 hover:text-text-secondary"
              }`}
              aria-selected={activeTab === "wishlist"}
              role="tab"
            >
              <Heart className="h-4 w-4" />
              Wishlist
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("continuing")}
              className={`flex items-center gap-2 rounded-md px-4 py-2.5 text-sm font-medium transition-colors ${
                activeTab === "continuing"
                  ? "bg-purple-600/20 text-purple-400"
                  : "text-text-muted hover:bg-bg-border/50 hover:text-text-secondary"
              }`}
              aria-selected={activeTab === "continuing"}
              role="tab"
            >
              <Hourglass className="h-4 w-4" />
              Continue playing
            </button>
          </div>
        </div>

        {/* Banner */}
        {banner && (
          <div className={`flex items-start gap-2.5 rounded-lg border px-4 py-3 text-sm ${bannerColors[banner.type]}`}>
            {banner.type === "success" ? (
              <CheckCircle2 className="h-4 w-4 mt-0.5 shrink-0" />
            ) : banner.type === "error" || banner.type === "warn" ? (
              <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
            ) : (
              <span className="inline-block h-1.5 w-1.5 rounded-full bg-purple-400 animate-pulse mt-1.5 shrink-0" />
            )}
            <span>{banner.message}</span>
          </div>
        )}

        {/* HLTB Enrichment indicator */}
        {(enrichingHltb && activeTab === "library") ||
        (enrichingDiscoverHltb && (activeTab === "discover" || activeTab === "wishlist")) ? (
          <div className="flex items-start gap-2.5 rounded-lg border border-cyan-500/20 bg-cyan-500/10 px-4 py-3 text-sm text-cyan-300">
            <BookOpen className="h-4 w-4 mt-0.5 shrink-0 animate-pulse" />
            <span>
              Enriching HLTB playtime data in background... Cards will update automatically when complete.
            </span>
          </div>
        ) : null}

        {/* Discover warning: not saved unless pinned/wishlist */}
        {activeTab === "discover" && (
          <div className="flex items-start gap-2.5 rounded-lg border border-amber-500/20 bg-amber-500/10 px-4 py-3 text-sm text-amber-300">
            <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
            <span>
              Discover picks are not saved. Use the heart on a card to add it to your wishlist — view saved games on the
              {" "}
              <button
                type="button"
                onClick={() => setActiveTab("wishlist")}
                className="text-amber-200 underline underline-offset-2 hover:text-amber-100"
              >
                Wishlist
              </button>
              {" "}
              tab.
            </span>
          </div>
        )}

        {/* Mood search */}
        <div className="rounded-xl border border-purple-600/25 bg-bg-card p-4">
          <h2 className="mb-3 flex items-center gap-2 text-sm font-medium text-text-primary">
            <MessageSquare className="h-4 w-4 text-purple-400" />
            Mood Search
            <span className="text-text-muted font-normal">— describe what you want to play</span>
          </h2>
          <div className="flex gap-2">
            <Input
              value={moodQuery}
              onChange={(e) => setMoodQuery(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleMoodSearch()}
              placeholder="Something like Dark Souls but in space…"
            />
            <Button
              onClick={handleMoodSearch}
              disabled={moodLoading || !moodQuery.trim()}
              variant="outline"
              size="sm"
              aria-label={moodLoading ? "Searching…" : "Search by mood"}
            >
              {moodLoading ? (
                <span className="h-3.5 w-3.5 rounded-full border-2 border-purple-400 border-t-transparent animate-spin" />
              ) : (
                <Sparkles className="h-3.5 w-3.5" />
              )}
            </Button>
          </div>
          {moodResult && (
            <div className="mt-3 rounded-lg bg-bg-elevated p-3">
              <SimpleMarkdown text={moodResult} />
            </div>
          )}
        </div>

        {/* Recs list (Library) | Discover | Wishlist */}
        {activeTab === "library" && (
          <>
            {loading ? (
              <div className="space-y-3">
                {[...Array(6)].map((_, i) => <Skeleton key={i} className="h-32 rounded-xl" />)}
              </div>
            ) : recs.length === 0 ? (
              <div className="flex flex-col items-center justify-center py-20 text-center">
                <Sparkles className="h-12 w-12 text-purple-500/40 mb-4" />
                <h3 className="font-orbitron text-lg text-text-primary mb-2">No recommendations yet</h3>
                <p className="text-text-muted text-sm max-w-sm mb-4">
                  Click the button below to find your best backlog picks based on what you&apos;ve already enjoyed.
                  The first run takes 30–60 seconds to fetch metadata.
                </p>
                <Button onClick={handleRefresh} disabled={refreshing}>
                  <Sparkles className="h-3.5 w-3.5 mr-2" />
                  {refreshing ? "Generating…" : "Generate Recommendations"}
                </Button>
              </div>
            ) : (
              <div className="space-y-3">
                {recs.map((rec, i) => (
                  <RecommendationCard 
                    key={rec.id} 
                    rec={rec}  
                    index={i} 
                    fromLibrary={true}
                    initialFeedback={feedbackMap.get(rec.game_id)}
                    onFeedbackChange={(gameId, feedback) => {
                      setFeedbackMap(prev => {
                        const next = new Map(prev)
                        if (feedback) {
                          next.set(gameId, feedback)
                        } else {
                          next.delete(gameId)
                        }
                        return next
                      })
                    }}
                    onDismiss={(gameId) => {
                      setRecs(prev => prev.filter(r => r.game_id !== gameId))
                    }}
                  />
                ))}
              </div>
            )}
          </>
        )}

        {activeTab === "discover" && (
          <>
            {loadingDiscover ? (
              <div className="space-y-3">
                {[...Array(6)].map((_, i) => <Skeleton key={i} className="h-32 rounded-xl" />)}
              </div>
            ) : discoverItemsForMainList.length === 0 ? (
              <div className="flex flex-col items-center justify-center py-12 text-center rounded-xl border border-bg-border bg-bg-card">
                <Compass className="h-10 w-10 text-purple-500/40 mb-3" />
                <p className="text-text-muted text-sm">No discover recommendations right now. Try again later.</p>
              </div>
            ) : (
              <div className="space-y-3">
                {discoverItemsForMainList.map((item, i) => (
                  <DiscoverCard
                    key={item.game_id}
                    item={item}
                    index={i}
                    isInWishlist={wishlist.some((w) => w.game_id === item.game_id)}
                    initialFeedback={feedbackMap.get(item.game_id)}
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
                    onWishlistChange={() => {
                      getWishlist().then(setWishlist).catch(() => {})
                    }}
                    onDismiss={(gameId) => {
                      setDiscoverItems((prev) => prev.filter((d) => d.game_id !== gameId))
                    }}
                  />
                ))}
              </div>
            )}
          </>
        )}

        {activeTab === "wishlist" && (
          <>
            {loadingDiscover ? (
              <div className="space-y-3">
                {[...Array(6)].map((_, i) => <Skeleton key={i} className="h-32 rounded-xl" />)}
              </div>
            ) : wishlist.length === 0 ? (
              <div className="flex flex-col items-center justify-center py-12 text-center rounded-xl border border-bg-border bg-bg-card">
                <Heart className="h-10 w-10 text-red-500/30 mb-3" />
                <h3 className="font-orbitron text-lg text-text-primary mb-2">Your wishlist is empty</h3>
                <p className="text-text-muted text-sm max-w-md">
                  On the Discover tab, open a game and tap the heart to save catalog titles you&apos;re interested in.
                  They&apos;ll show up here.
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
                      section.items.map((w, i) => (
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
                          onWishlistChange={() => {
                            getWishlist().then(setWishlist).catch(() => {})
                          }}
                        />
                      ))
                    )}
                  </div>
                ))}
              </div>
            )}
          </>
        )}

        {activeTab === "continuing" && (
          <>
            {loadingContinuePlaying ? (
              <div className="space-y-3">
                {[...Array(3)].map((_, i) => <Skeleton key={i} className="h-32 rounded-xl" />)}
              </div>
            ) : continuePlaying.length === 0 ? (
              <div className="flex flex-col items-center justify-center py-12 text-center rounded-xl border border-bg-border bg-bg-card">
                <Hourglass className="h-10 w-10 text-purple-500/40 mb-3" />
                <h3 className="font-orbitron text-lg text-text-primary mb-2">Nothing forgotten right now</h3>
                <p className="text-text-muted text-sm max-w-md">
                  Games you&apos;re actively playing show up here once they&apos;ve gone untouched for a couple of
                  weeks — a nudge to pick them back up, not a new recommendation.
                </p>
              </div>
            ) : (
              <div className="space-y-3">
                {continuePlaying.map((item, i) => (
                  <ContinuePlayingCard key={item.game_id} item={item} index={i} />
                ))}
              </div>
            )}
          </>
        )}
      </main>
    </>
  )
}
