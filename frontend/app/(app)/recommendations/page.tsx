"use client"

import { useState, useEffect, useRef, useMemo, useCallback } from "react"
import dynamic from "next/dynamic"
import Link from "next/link"
import { Sparkles, RefreshCw, MessageSquare, AlertCircle, CheckCircle2, BookOpen, Compass, Hourglass, Rocket, Calendar } from "lucide-react"
import { RecommendationCard } from "@/components/RecommendationCard"
import { SegmentedControl, segmentedPanelId, segmentedTabId, type SegmentedItem } from "@/components/ui/segmented-control"
import { DiscoverCard } from "@/components/DiscoverCard"
import { ContinuePlayingCard } from "@/components/ContinuePlayingCard"
import type { OnboardingData } from "@/components/OnboardingModal"
import { PageHeader } from "@/components/layout/PageHeader"
import { navIcon } from "@/lib/nav"
import { EmptyState } from "@/components/ui/empty-state"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { cn, runBounded, HLTB_ENRICHMENT_CONCURRENCY } from "@/lib/utils"
import type { Recommendation, DiscoverItem, WishlistItem, UserGame, RecommendationFeedback, ContinuePlayingItem, MoodSearchResult } from "@/types"
import { MoodResultCard } from "@/components/MoodResultCard"
import { warmAssistantSoon } from "@/lib/assistantWarmup"
import { useAiEnabled } from "@/lib/hooks/useAiEnabled"
import { AiOffNotice } from "@/components/AiOffNotice"
import { AssistantWakeNote } from "@/components/AssistantWakeNote"
import {
  getRecommendations,
  refreshRecommendations,
  refreshDiscover,
  getRefreshStatus,
  moodSearch,
  getDiscoverRecommendations,
  getNewReleaseRecommendations,
  getUpcomingReleaseRecommendations,
  getWishlist,
  getContinuePlaying,
  enrichCatalogGame,
  getProfile,
  submitQuestionnaire,
  updateProfile,
  updateUserGame,
  getLibrary,
  getFeedbackHistory,
} from "@/lib/api"
import { useSession } from "@/components/SessionProvider"

type Banner = { type: "info" | "warn" | "success" | "error"; message: string }

// 468 lines, only ever needed for a new user's onboarding check — code-split
// it out of this page's bundle. Already conditionally mounted below
// ({showOnboarding && ...}), so this also defers the actual chunk fetch,
// not just the split.
const OnboardingModal = dynamic(
  () => import("@/components/OnboardingModal").then((mod) => mod.OnboardingModal),
  { ssr: false }
)

const LANES_ID = "lanes"
type Lane = "library" | "discover" | "new-releases" | "upcoming" | "continuing"
const LANE_ITEMS: (SegmentedItem & { value: Lane })[] = [
  { value: "library", label: "From your library", icon: <BookOpen className="h-4 w-4" /> },
  { value: "discover", label: "Discover", icon: <Compass className="h-4 w-4" /> },
  { value: "new-releases", label: "New releases", icon: <Rocket className="h-4 w-4" /> },
  { value: "upcoming", label: "Coming soon", icon: <Calendar className="h-4 w-4" /> },
  { value: "continuing", label: "Continue playing", icon: <Hourglass className="h-4 w-4" /> },
]

export default function RecommendationsPage() {
  const { steamId } = useSession()
  const [recs, setRecs] = useState<Recommendation[]>([])
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [banner, setBanner] = useState<Banner | null>(null)
  const aiEnabled = useAiEnabled()
  const [moodQuery, setMoodQuery] = useState("")
  const [moodResult, setMoodResult] = useState<MoodSearchResult | null>(null)
  const [moodError, setMoodError] = useState<string | null>(null)
  const [moodLoading, setMoodLoading] = useState(false)
  const [activeTab, setActiveTab] = useState<Lane>("library")
  const [discoverItems, setDiscoverItems] = useState<DiscoverItem[]>([])
  // Fetched here too (not just on the standalone Wishlist page) so Discover
  // can exclude already-wishlisted games and mark isInWishlist on its cards.
  const [wishlist, setWishlist] = useState<WishlistItem[]>([])
  const [continuePlaying, setContinuePlaying] = useState<ContinuePlayingItem[]>([])
  const [loadingContinuePlaying, setLoadingContinuePlaying] = useState(false)
  // New releases: its own tab, own pool, own fetch/loading state — not a
  // section within Discover. The two candidate pools aren't disjoint (a
  // new release that's already crossed the discover pool's rating cutoff
  // is eligible for both), but that's fine across separate tabs the same
  // way Discover and Continue playing are never deduped against each other.
  const [newReleaseItems, setNewReleaseItems] = useState<DiscoverItem[]>([])
  const [loadingNewReleases, setLoadingNewReleases] = useState(false)
  // Coming Soon: same shape as New Releases, forward-looking instead of
  // back — its own tab, own pool, own fetch/loading state.
  const [upcomingItems, setUpcomingItems] = useState<DiscoverItem[]>([])
  const [loadingUpcoming, setLoadingUpcoming] = useState(false)
  /** Discover list hides games pinned to wishlist (instant UX + matches backend exclusion). */
  const discoverItemsForMainList = useMemo(() => {
    const wl = new Set(wishlist.map((w) => w.game_id))
    return discoverItems.filter((d) => !wl.has(d.game_id))
  }, [discoverItems, wishlist])
  /** Coming Soon reads as a calendar, not a ranked list — the backend
   * already returns upcomingItems sorted chronologically by
   * first_release_date; this only groups that already-ordered list under
   * month section headers, it doesn't re-sort. */
  const upcomingItemsByMonth = useMemo(() => {
    const groups = new Map<string, { label: string; items: DiscoverItem[] }>()
    for (const item of upcomingItems) {
      const iso = item.game?.first_release_date
      if (!iso) continue
      const utc = iso.endsWith("Z") || /[+-]\d{2}:\d{2}$/.test(iso) ? iso : iso + "Z"
      const date = new Date(utc)
      const key = `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, "0")}`
      if (!groups.has(key)) {
        const label = date.toLocaleDateString("en-US", { month: "long", year: "numeric", timeZone: "UTC" })
        groups.set(key, { label, items: [] })
      }
      groups.get(key)!.items.push(item)
    }
    return Array.from(groups.values())
  }, [upcomingItems])
  const [loadingDiscover, setLoadingDiscover] = useState(false)
  const [discoverRefreshing, setDiscoverRefreshing] = useState(false)
  const [enrichingHltb, setEnrichingHltb] = useState(false)
  const [enrichingDiscoverHltb, setEnrichingDiscoverHltb] = useState(false)
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)
  
  // See specs/enhanced-recommendations.md Phase 1: onboarding state
  const [showOnboarding, setShowOnboarding] = useState(false)
  const [userGames, setUserGames] = useState<UserGame[]>([])
  
  // Feedback state - fetched once at page level
  const [feedbackMap, setFeedbackMap] = useState<Map<number, RecommendationFeedback>>(new Map())

  // Stable handler identities for the memoized card components below
  // (RecommendationCard/DiscoverCard/ContinuePlayingCard) — each was
  // previously an inline arrow function recreated every render, which
  // defeats React.memo just as surely as not memoizing at all (confirmed
  // live: typing in Mood Search re-rendered every visible card on the
  // page, since this whole component re-renders on every keystroke).
  // All setters use the functional-updater form, so none of these
  // actually depend on outside state — empty dependency arrays are correct,
  // not just convenient.
  const handleFeedbackChange = useCallback((gameId: number, feedback: RecommendationFeedback | null) => {
    setFeedbackMap((prev) => {
      const next = new Map(prev)
      if (feedback) {
        next.set(gameId, feedback)
      } else {
        next.delete(gameId)
      }
      return next
    })
  }, [])

  const handleDismissRec = useCallback((gameId: number) => {
    setRecs((prev) => prev.filter((r) => r.game_id !== gameId))
  }, [])

  const handleDismissDiscoverItem = useCallback((gameId: number) => {
    setDiscoverItems((prev) => prev.filter((d) => d.game_id !== gameId))
  }, [])

  const handleDismissNewReleaseItem = useCallback((gameId: number) => {
    setNewReleaseItems((prev) => prev.filter((d) => d.game_id !== gameId))
  }, [])

  const handleDismissUpcomingItem = useCallback((gameId: number) => {
    setUpcomingItems((prev) => prev.filter((d) => d.game_id !== gameId))
  }, [])

  const handleWishlistChanged = useCallback(() => {
    getWishlist().then(setWishlist).catch(() => {})
  }, [])

  const handleContinuePlayingFinished = useCallback((gameId: number) => {
    setContinuePlaying((prev) => prev.filter((g) => g.game_id !== gameId))
  }, [])

  // Auto-enrich HLTB data for recommendations (non-blocking)
  function enrichHltbForRecommendations(steamId: string, recommendations: Recommendation[]) {
    const needsEnrichment = recommendations.filter(
      (rec) => rec.game && !rec.game.hltb_enriched_at && rec.game.id
    )
    
    if (needsEnrichment.length === 0) return
    
    // Run enrichment in background without blocking the UI
    setTimeout(async () => {
      setEnrichingHltb(true)

      await runBounded(needsEnrichment, HLTB_ENRICHMENT_CONCURRENCY, (rec) => enrichCatalogGame(rec.game!.id))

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

      await runBounded(needsEnrichment, HLTB_ENRICHMENT_CONCURRENCY, (item) => enrichCatalogGame(item.game!.id))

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
    // Three fully independent operations — no data dependency between any
    // of them, each only touches its own state (userGames/showOnboarding;
    // recs/feedbackMap; banner) — used to run one after another (onboarding
    // check, then recs+feedback, then the refresh-status banner check),
    // adding each branch's own latency in front of the next rather than
    // overlapping it. Kicking all three off together directly cuts
    // time-to-first-recommendation-card by however long the slower of the
    // other two used to sit in front of it.
    (async () => {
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
    })()
    ;(async () => {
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
        enrichHltbForRecommendations(steamId, existing.filter(r => !dismissedIds.has(r.game_id)))
      } catch {
        setRecs([])
      } finally {
        setLoading(false)
      }
    })()
    ;(async () => {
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
    })()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => () => { if (pollRef.current) clearInterval(pollRef.current) }, [])

  async function handleOnboardingComplete(data: OnboardingData) {
    if (!steamId) return
    
    try {
      // Independent writes (questionnaire, taste description, per-game
      // favorite) — run in parallel, and don't let one failure block the
      // rest of onboarding from completing (best-effort personalization).
      const results = await Promise.allSettled([
        submitQuestionnaire(data.questionnaireResponses),
        ...(data.tasteDescription.trim() ? [updateProfile({ taste_description: data.tasteDescription })] : []),
        ...data.favoritesToAdd.map((gameId) => updateUserGame(gameId, { is_favorite: true })),
        ...data.favoritesToRemove.map((gameId) => updateUserGame(gameId, { is_favorite: false })),
      ])
      const failures = results.filter((r) => r.status === "rejected")
      if (failures.length > 0) {
        console.error("Onboarding: some submissions failed", failures)
      }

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
    if (activeTab !== "discover" || !steamId) return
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
    if (activeTab !== "new-releases" || !steamId) return
    setLoadingNewReleases(true)
    Promise.all([getNewReleaseRecommendations(10), getWishlist(), getFeedbackHistory()])
      .then(([releases, list, feedbacks]) => {
        const dismissedIds = new Set(feedbacks.filter(f => !f.removed_at && f.feedback_type === "dismiss").map(f => f.game_id))
        const wishlistIds = new Set(list.map((w) => w.game_id))
        setNewReleaseItems(releases.filter((d) => !dismissedIds.has(d.game_id) && !wishlistIds.has(d.game_id)))
        setWishlist(list)
        setFeedbackMap(prev => {
          const next = new Map(prev)
          feedbacks.forEach(f => {
            if (!f.removed_at) next.set(f.game_id, f)
          })
          return next
        })
      })
      .catch(() => setNewReleaseItems([]))
      .finally(() => setLoadingNewReleases(false))
  }, [activeTab, steamId])

  useEffect(() => {
    if (activeTab !== "upcoming" || !steamId) return
    setLoadingUpcoming(true)
    Promise.all([getUpcomingReleaseRecommendations(30), getWishlist(), getFeedbackHistory()])
      .then(([upcoming, list, feedbacks]) => {
        const dismissedIds = new Set(feedbacks.filter(f => !f.removed_at && f.feedback_type === "dismiss").map(f => f.game_id))
        const wishlistIds = new Set(list.map((w) => w.game_id))
        setUpcomingItems(upcoming.filter((d) => !dismissedIds.has(d.game_id) && !wishlistIds.has(d.game_id)))
        setWishlist(list)
        setFeedbackMap(prev => {
          const next = new Map(prev)
          feedbacks.forEach(f => {
            if (!f.removed_at) next.set(f.game_id, f)
          })
          return next
        })
      })
      .catch(() => setUpcomingItems([]))
      .finally(() => setLoadingUpcoming(false))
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

    if (activeTab === "discover") {
      if (discoverRefreshing) return
      setDiscoverRefreshing(true)
      try {
        await refreshDiscover()
        setBanner({
          type: "info",
          message: "Discover catalog is refreshing in the background (1–2 min). Will auto-reload when complete.",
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
            setBanner({ type: "success", message: "Discover catalog refreshed successfully!" })
          } catch {
            setBanner({
              type: "warn",
              message: "Discover refresh completed, but couldn't reload data. Try refreshing the page.",
            })
          } finally {
            setDiscoverRefreshing(false)
          }
        }, 120000)
      } catch {
        setDiscoverRefreshing(false)
        setBanner({ type: "error", message: "Couldn't start discover refresh. Check that Celery is running." })
      }
      return
    }

    if (activeTab === "new-releases") {
      if (loadingNewReleases) return
      setLoadingNewReleases(true)
      try {
        const [releases, list, feedbacks] = await Promise.all([
          getNewReleaseRecommendations(10),
          getWishlist(),
          getFeedbackHistory(),
        ])
        const dismissedIds = new Set(
          feedbacks.filter((f) => !f.removed_at && f.feedback_type === "dismiss").map((f) => f.game_id),
        )
        const wishlistIds = new Set(list.map((w) => w.game_id))
        setNewReleaseItems(releases.filter((d) => !dismissedIds.has(d.game_id) && !wishlistIds.has(d.game_id)))
        setWishlist(list)
      } catch {
        setBanner({ type: "error", message: "Couldn't reload. Please try again." })
      } finally {
        setLoadingNewReleases(false)
      }
      return
    }

    if (activeTab === "upcoming") {
      if (loadingUpcoming) return
      setLoadingUpcoming(true)
      try {
        const [upcoming, list, feedbacks] = await Promise.all([
          getUpcomingReleaseRecommendations(30),
          getWishlist(),
          getFeedbackHistory(),
        ])
        const dismissedIds = new Set(
          feedbacks.filter((f) => !f.removed_at && f.feedback_type === "dismiss").map((f) => f.game_id),
        )
        const wishlistIds = new Set(list.map((w) => w.game_id))
        setUpcomingItems(upcoming.filter((d) => !dismissedIds.has(d.game_id) && !wishlistIds.has(d.game_id)))
        setWishlist(list)
      } catch {
        setBanner({ type: "error", message: "Couldn't reload. Please try again." })
      } finally {
        setLoadingUpcoming(false)
      }
      return
    }

    if (activeTab === "continuing") {
      if (loadingContinuePlaying) return
      setLoadingContinuePlaying(true)
      try {
        // The one place the lane is asked to rotate — the tab's own
        // fetch effect above reuses the current batch.
        setContinuePlaying(await getContinuePlaying(10, true))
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
    setMoodResult(null)
    setMoodError(null)
    try {
      setMoodResult(await moodSearch(moodQuery))
    } catch {
      setMoodError("The AI assistant is unavailable right now. Try again in a moment.")
    } finally {
      setMoodLoading(false)
    }
  }

  const bannerColors: Record<string, string> = {
    info:    "bg-purple-600/10 border-purple-600/20 text-purple-300",
    warn:    "bg-warning-500/10  border-warning-500/20  text-warning-300",
    success: "bg-green-500/10  border-green-500/20  text-green-300",
    error:   "bg-danger-600/10   border-danger-600/20   text-danger-300",
  }

  const isRefreshingCurrentTab =
    activeTab === "library"
      ? refreshing
      : activeTab === "continuing"
        ? loadingContinuePlaying
        : activeTab === "new-releases"
          ? loadingNewReleases
          : activeTab === "upcoming"
            ? loadingUpcoming
            : discoverRefreshing

  return (
    <>
      {/* Onboarding Modal */}
      {showOnboarding && (
        <OnboardingModal
          isOpen={showOnboarding}
          onClose={() => setShowOnboarding(false)}
          onComplete={handleOnboardingComplete}
          userGames={userGames}
        />
      )}

      <PageHeader
        title="For You"
        icon={navIcon("/recommendations")}
        subtitle="Backlog picks tailored to your taste — based on what you've played and loved"
        actions={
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
                  : activeTab === "new-releases"
                    ? loadingNewReleases
                      ? "Reloading new releases"
                      : "Reload new releases"
                    : activeTab === "upcoming"
                      ? loadingUpcoming
                        ? "Reloading coming soon"
                        : "Reload coming soon"
                      : discoverRefreshing
                        ? "Refreshing discover catalog"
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
                : activeTab === "new-releases"
                  ? loadingNewReleases
                    ? "Reloading…"
                    : "Refresh"
                  : activeTab === "upcoming"
                    ? loadingUpcoming
                      ? "Reloading…"
                      : "Refresh"
                    : discoverRefreshing
                      ? "Refreshing…"
                      : "Refresh"}
          </Button>
        }
      />

      {/* Lanes: Library | Discover | New releases | Continue playing */}
        <SegmentedControl
          id={LANES_ID}
          label="Recommendations scope"
          items={LANE_ITEMS}
          value={activeTab}
          onChange={(v) => setActiveTab(v as Lane)}
        />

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
        (enrichingDiscoverHltb && activeTab === "discover") ? (
          <div className="flex items-start gap-2.5 rounded-lg border border-catalog-500/20 bg-catalog-500/10 px-4 py-3 text-sm text-catalog-300">
            <BookOpen className="h-4 w-4 mt-0.5 shrink-0 animate-pulse" />
            <span>
              Enriching HLTB playtime data in background... Cards will update automatically when complete.
            </span>
          </div>
        ) : null}

        {/* Discover / New releases / Coming soon warning: not saved unless pinned/wishlist — same live-only mechanic on all three tabs */}
        {(activeTab === "discover" || activeTab === "new-releases" || activeTab === "upcoming") && (
          <div className="flex items-start gap-2.5 rounded-lg border border-warning-500/20 bg-warning-500/10 px-4 py-3 text-sm text-warning-300">
            <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
            <span>
              These picks are not saved. Use the heart on a card to add it to your wishlist — view saved games on the
              {" "}
              <Link
                href="/wishlist"
                className="text-warning-200 underline underline-offset-2 hover:text-warning-100"
              >
                Wishlist
              </Link>
              {" "}
              page.
            </span>
          </div>
        )}

        {/* Mood search — needs the AI, so it says so while the AI is turned off */}
        {aiEnabled === false ? (
          <AiOffNotice feature="Mood Search" />
        ) : (
        <div className="rounded-xl border border-purple-600/25 bg-bg-card p-4">
          <h2 className="flex items-center gap-2 text-sm font-medium text-text-primary">
            <MessageSquare className="h-4 w-4 text-purple-400" />
            Mood Search
          </h2>
          <p className="mb-3 mt-1 text-xs text-text-muted">Describe what you want to play</p>
          <AssistantWakeNote className="mb-3" />
          <div className="flex gap-2">
            <Input
              value={moodQuery}
              onChange={(e) => setMoodQuery(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleMoodSearch()}
              // Start loading the idle LLM while the user types (specs/model-lifecycle.md).
              onFocus={warmAssistantSoon}
              placeholder="Something like Dark Souls but in space…"
              maxLength={500}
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
          {moodError && (
            <div className={`mt-3 rounded-lg border px-4 py-3 text-sm ${bannerColors.warn}`}>
              {moodError}
            </div>
          )}
          {!moodError && moodResult && moodResult.matches.length > 0 && (
            <div className="mt-3 grid grid-cols-1 gap-3 lg:grid-cols-2">
              {moodResult.matches.map((match) => (
                <MoodResultCard key={match.game_id} match={match} />
              ))}
            </div>
          )}
          {!moodError && moodResult && moodResult.matches.length === 0 && moodResult.note && (
            <p className="mt-3 text-sm text-text-muted">{moodResult.note}</p>
          )}
        </div>
        )}

        {/* Recs list — one block per tab (Library / Discover / New releases / Continue playing) */}
        {activeTab === "library" && (
          <div role="tabpanel" id={segmentedPanelId(LANES_ID, "library")} aria-labelledby={segmentedTabId(LANES_ID, "library")}>
            {loading ? (
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {[...Array(6)].map((_, i) => <Skeleton key={i} className="h-32 rounded-xl" />)}
              </div>
            ) : recs.length === 0 ? (
              <EmptyState
                icon={Sparkles}
                title="No recommendations yet"
                description="Click the button below to find your best backlog picks based on what you've already enjoyed. The first run takes 30–60 seconds to fetch metadata."
                action={
                  <Button onClick={handleRefresh} disabled={refreshing}>
                    <Sparkles className="h-3.5 w-3.5 mr-2" />
                    {refreshing ? "Generating…" : "Generate Recommendations"}
                  </Button>
                }
              />
            ) : (
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {recs.map((rec, i) => (
                  <RecommendationCard
                    key={rec.id}
                    rec={rec}
                    index={i}
                    fromLibrary={true}
                    initialFeedback={feedbackMap.get(rec.game_id)}
                    onFeedbackChange={handleFeedbackChange}
                    onDismiss={handleDismissRec}
                  />
                ))}
              </div>
            )}
          </div>
        )}

        {activeTab === "discover" && (
          <div role="tabpanel" id={segmentedPanelId(LANES_ID, "discover")} aria-labelledby={segmentedTabId(LANES_ID, "discover")}>
            {loadingDiscover ? (
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {[...Array(6)].map((_, i) => <Skeleton key={i} className="h-32 rounded-xl" />)}
              </div>
            ) : discoverItemsForMainList.length === 0 ? (
              <EmptyState
                icon={Compass}
                title="No discover recommendations right now"
                description="Try again later."
              />
            ) : (
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {discoverItemsForMainList.map((item, i) => (
                  <DiscoverCard
                    key={item.game_id}
                    item={item}
                    index={i}
                    isInWishlist={wishlist.some((w) => w.game_id === item.game_id)}
                    initialFeedback={feedbackMap.get(item.game_id)}
                    onFeedbackChange={handleFeedbackChange}
                    onWishlistChange={handleWishlistChanged}
                    onDismiss={handleDismissDiscoverItem}
                  />
                ))}
              </div>
            )}
          </div>
        )}

        {activeTab === "new-releases" && (
          <div role="tabpanel" id={segmentedPanelId(LANES_ID, "new-releases")} aria-labelledby={segmentedTabId(LANES_ID, "new-releases")}>
            {loadingNewReleases ? (
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {[...Array(6)].map((_, i) => <Skeleton key={i} className="h-32 rounded-xl" />)}
              </div>
            ) : newReleaseItems.length === 0 ? (
              <EmptyState
                icon={Rocket}
                title="Nothing new right now"
                description="Games released in the last 30 days that match your taste show up here — check back soon, this lane refreshes daily."
              />
            ) : (
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {newReleaseItems.map((item, i) => (
                  <DiscoverCard
                    key={item.game_id}
                    item={item}
                    index={i}
                    isInWishlist={wishlist.some((w) => w.game_id === item.game_id)}
                    initialFeedback={feedbackMap.get(item.game_id)}
                    onFeedbackChange={handleFeedbackChange}
                    onWishlistChange={handleWishlistChanged}
                    onDismiss={handleDismissNewReleaseItem}
                  />
                ))}
              </div>
            )}
          </div>
        )}

        {activeTab === "upcoming" && (
          <div role="tabpanel" id={segmentedPanelId(LANES_ID, "upcoming")} aria-labelledby={segmentedTabId(LANES_ID, "upcoming")}>
            {loadingUpcoming ? (
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {[...Array(6)].map((_, i) => <Skeleton key={i} className="h-32 rounded-xl" />)}
              </div>
            ) : upcomingItems.length === 0 ? (
              <EmptyState
                icon={Calendar}
                title="Nothing matching your taste is announced yet"
                description="Games releasing in the next 3 months that match your taste show up here, soonest first — check back soon, this lane refreshes daily."
              />
            ) : (
              <div className="space-y-6">
                {upcomingItemsByMonth.map((group) => (
                  <div key={group.label}>
                    <h3 className="mb-3 text-sm font-semibold text-text-secondary">{group.label}</h3>
                    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                      {group.items.map((item, i) => (
                        <DiscoverCard
                          key={item.game_id}
                          item={item}
                          index={i}
                          isInWishlist={wishlist.some((w) => w.game_id === item.game_id)}
                          initialFeedback={feedbackMap.get(item.game_id)}
                          onFeedbackChange={handleFeedbackChange}
                          onWishlistChange={handleWishlistChanged}
                          onDismiss={handleDismissUpcomingItem}
                        />
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {activeTab === "continuing" && (
          <div role="tabpanel" id={segmentedPanelId(LANES_ID, "continuing")} aria-labelledby={segmentedTabId(LANES_ID, "continuing")}>
            {loadingContinuePlaying ? (
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {[...Array(3)].map((_, i) => <Skeleton key={i} className="h-32 rounded-xl" />)}
              </div>
            ) : continuePlaying.length === 0 ? (
              <EmptyState
                icon={Hourglass}
                title="Nothing forgotten right now"
                description="Games you're actively playing show up here once they've gone untouched for a couple of weeks — a nudge to pick them back up, not a new recommendation."
              />
            ) : (
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {continuePlaying.map((item, i) => (
                  <ContinuePlayingCard
                    key={item.game_id}
                    item={item}
                    index={i}
                    onFinished={handleContinuePlayingFinished}
                  />
                ))}
              </div>
            )}
          </div>
        )}
    </>
  )
}
