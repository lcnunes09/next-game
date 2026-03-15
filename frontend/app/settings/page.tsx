"use client"

import Image from "next/image"
import { useRouter } from "next/navigation"
import { useEffect, useState } from "react"
import {
  User, Trash2, Eye, EyeOff, ExternalLink,
  AlertTriangle, Gamepad2, RotateCcw, CheckCircle,
  Brain, Database, Search, Download, RefreshCw,
  CheckCircle2, Loader2, XCircle, ChevronDown, ChevronUp,
} from "lucide-react"
import { NavBar } from "@/components/NavBar"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { Input } from "@/components/ui/input"
import { cn, formatPlaytime } from "@/lib/utils"
import {
  STATUS_CONFIG, loadVisibleStatuses, saveVisibleStatuses,
} from "@/lib/statuses"
import {
  getHiddenGames, updateUserGame, deleteAccount, recalculateStatuses,
  getDatasetStats, getModelStatus, pullLibraryReviews, cancelPullLibrary, getPullStatus,
  expandDataset, getExpandStatus, searchDataset, getDatasetExportUrl,
  triggerEmbed, getEmbedStatus, type EmbedStatus,
  getProfile, updateProfile, type UserProfile, getQuestionnaire, submitQuestionnaire,
  type QuestionnaireQuestion,
} from "@/lib/api"
import type {
  DatasetStats, DatasetPullStatus, ModelStatus, GameSearchResult,
} from "@/lib/api"
import { getSession, clearSessionCache } from "@/lib/session"
import { PerformancePanel } from "@/components/PerformancePanel"
import { MasterDatabaseSection } from "@/components/MasterDatabaseSection"
import type { UserGame, GameStatus } from "@/types"

interface Session {
  steamId: string
  name: string
  avatar: string
}

// ── HLTB Enrichment section component ────────────────────────────────────────
function HltbEnrichmentSection() {
  const [status, setStatus] = useState<import("@/lib/api").HltbEnrichmentStatus | null>(null)
  const [loading, setLoading] = useState(false)

  // Poll while running
  useEffect(() => {
    if (status?.status !== "running") return
    const id = setInterval(async () => {
      const s = await import("@/lib/api").then(m => m.getHltbEnrichmentStatus()).catch(() => null)
      if (s) setStatus(s)
      if (s?.status !== "running") clearInterval(id)
    }, 3000)
    return () => clearInterval(id)
  }, [status?.status])

  // Load initial status
  useEffect(() => {
    import("@/lib/api").then(m => m.getHltbEnrichmentStatus()).then(setStatus).catch(() => {})
  }, [])

  async function handleEnrich() {
    setLoading(true)
    const res = await import("@/lib/api").then(m => m.triggerHltbEnrichment()).catch(() => null)
    if (res) {
      // Immediately poll for status
      const s = await import("@/lib/api").then(m => m.getHltbEnrichmentStatus()).catch(() => null)
      if (s) setStatus(s)
    }
    setLoading(false)
  }

  const pct = status?.total ? Math.round(((status.done ?? 0) / status.total) * 100) : 0

  return (
    <div className="flex items-start justify-between gap-4">
      <div className="flex-1 min-w-0">
        {status && (
          <div className="space-y-1.5">
            <div className="flex items-center gap-2 text-xs text-text-secondary flex-wrap">
              {status.status === "running" && (
                <><Loader2 className="h-3 w-3 animate-spin text-blue-400" />
                Enriching {status.done}/{status.total} games ({pct}%)… {status.total_unenriched} total remaining</>
              )}
              {status.status === "complete" && (
                <><CheckCircle2 className="h-3 w-3 text-green-400" />
                All games have HLTB data — recommendations now show playtime estimates.</>
              )}
              {status.status === "idle" && status.total_unenriched > 0 && (
                <><AlertTriangle className="h-3 w-3 text-amber-400" />
                {status.total_unenriched} games need HLTB enrichment. Click <strong>Enrich HLTB</strong> to start (rate-limited, won&apos;t block the app).</>
              )}
            </div>
            {status.status === "running" && (
              <div className="h-1.5 w-full rounded-full bg-bg-elevated overflow-hidden">
                <div
                  className="h-full bg-blue-500 transition-all duration-500"
                  style={{ width: `${pct}%` }}
                />
              </div>
            )}
            {status.message && status.status !== "running" && (
              <p className="text-xs text-text-muted">{status.message}</p>
            )}
          </div>
        )}
      </div>
      <Button
        size="sm"
        onClick={handleEnrich}
        disabled={loading || status?.status === "running" || status?.total_unenriched === 0}
        className="shrink-0"
      >
        {status?.status === "running"
          ? <><Loader2 className="h-3.5 w-3.5 animate-spin mr-1.5" />Enriching…</>
          : "Enrich HLTB"}
      </Button>
    </div>
  )
}

// ── Embed section component ───────────────────────────────────────────────────
function EmbedSection() {
  const [status, setStatus] = useState<EmbedStatus | null>(null)
  const [loading, setLoading] = useState(false)

  // Poll while running
  useEffect(() => {
    if (status?.status !== "running") return
    const id = setInterval(async () => {
      const s = await getEmbedStatus().catch(() => null)
      if (s) setStatus(s)
      if (s?.status !== "running") clearInterval(id)
    }, 2000)
    return () => clearInterval(id)
  }, [status?.status])

  async function handleEmbed() {
    setLoading(true)
    const res = await triggerEmbed().catch(() => null)
    if (res) setStatus(res)
    setLoading(false)
  }

  const pct = status?.total ? Math.round((status.done / status.total) * 100) : 0

  return (
    <div className="flex items-start justify-between gap-4">
      <div className="flex-1 min-w-0">
        {status && status.status !== "idle" && (
          <div className="space-y-1.5">
            <div className="flex items-center gap-2 text-xs text-text-secondary flex-wrap">
              {status.status === "running" && (
                <><Loader2 className="h-3 w-3 animate-spin text-purple-400" />
                Embedding {status.done}/{status.total} reviews ({pct}%)…</>
              )}
              {status.status === "done" && (
                <><CheckCircle2 className="h-3 w-3 text-green-400" />
                All {status.total} reviews embedded — AI insights are now fully personalized.</>
              )}
              {status.status === "nothing_new" && (
                <><CheckCircle2 className="h-3 w-3 text-green-400" />
                Already up to date — all {status.total} reviews have embeddings.</>
              )}
              {status.status === "error" && (
                <><XCircle className="h-3 w-3 text-red-400" /> Embedding failed. Check that sentence-transformers is installed.</>
              )}
              {status.errors > 0 && status.status === "done" && (
                <span className="text-amber-400">· {status.errors} errors (will retry next run)</span>
              )}
            </div>
            {status.status === "running" && (
              <div className="h-1.5 w-full rounded-full bg-bg-elevated overflow-hidden">
                <div
                  className="h-full bg-purple-500 transition-all duration-500"
                  style={{ width: `${pct}%` }}
                />
              </div>
            )}
          </div>
        )}
        {(!status || status.status === "idle") && (
          <p className="text-xs text-text-muted">
            Not run yet. Click <strong>Generate Embeddings</strong> after pulling reviews.
          </p>
        )}
      </div>
      <Button
        size="sm"
        onClick={handleEmbed}
        disabled={loading || status?.status === "running"}
        className="shrink-0"
      >
        {status?.status === "running"
          ? <><Loader2 className="h-3.5 w-3.5 animate-spin mr-1.5" />Embedding…</>
          : "Generate Embeddings"}
      </Button>
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────

export default function SettingsPage() {
  const router = useRouter()
  const [session, setSession] = useState<Session | null>(null)
  const [hiddenGames, setHiddenGames] = useState<UserGame[]>([])
  const [loadingHidden, setLoadingHidden] = useState(false)
  const [visibleStatuses, setVisibleStatuses] = useState<GameStatus[]>([])
  const [deleteConfirm, setDeleteConfirm] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [recalcResult, setRecalcResult] = useState<{ updated: number; total: number } | null>(null)
  const [recalculating, setRecalculating] = useState(false)
  const [activeTab, setActiveTab] = useState<"profile" | "hidden" | "categories" | "performance" | "master-db" | "ai-dataset">("profile")

  // AI Dataset state
  const [datasetStats, setDatasetStats] = useState<DatasetStats | null>(null)
  const [modelStatus, setModelStatus] = useState<ModelStatus | null>(null)
  const [pullStatus, setPullStatus] = useState<DatasetPullStatus | null>(null)
  const [expandStatus, setExpandStatus] = useState<DatasetPullStatus | null>(null)
  const [searchQuery, setSearchQuery] = useState("")
  const [searchResults, setSearchResults] = useState<GameSearchResult[]>([])
  const [searching, setSearching] = useState(false)
  const [showPullLog, setShowPullLog] = useState(false)
  
  // Phase 1: Taste Profile state
  const [userProfile, setUserProfile] = useState<UserProfile | null>(null)
  const [editingTaste, setEditingTaste] = useState(false)
  const [tasteDescription, setTasteDescription] = useState("")
  const [savingTaste, setSavingTaste] = useState(false)
  const [showQuestionnaireView, setShowQuestionnaireView] = useState(false)
  const [showTechnicalDetails, setShowTechnicalDetails] = useState(false)
  
  // Phase 3: Exploration preference state
  const [explorationPreference, setExplorationPreference] = useState(50) // 0-100, maps to 0.0-1.0
  const [savingExploration, setSavingExploration] = useState(false)
  const [editingQuestionnaire, setEditingQuestionnaire] = useState(false)
  const [questions, setQuestions] = useState<QuestionnaireQuestion[]>([])
  const [questionnaireResponses, setQuestionnaireResponses] = useState<Record<string, string | number | string[]>>({})

  useEffect(() => {
    getSession().then((s) => { 
      if (s) {
        setSession(s)
        // Load user profile
        getProfile(s.steamId).then(profile => {
          setUserProfile(profile)
          setTasteDescription(profile.taste_description || "")
          setExplorationPreference(Math.round((profile.exploration_preference || 0.5) * 100))
          
          // Parse questionnaire responses if they exist
          if (profile.questionnaire_responses) {
            try {
              const parsed = JSON.parse(profile.questionnaire_responses)
              setQuestionnaireResponses(parsed)
            } catch {
              // Invalid JSON, ignore
            }
          }
        }).catch(() => {})
        
        // Load questionnaire definition
        getQuestionnaire().then(data => {
          setQuestions(data.questions)
        }).catch(() => {})
      }
    })
    setVisibleStatuses(loadVisibleStatuses())
  }, [])

  useEffect(() => {
    if (!session?.steamId || activeTab !== "hidden") return
    setLoadingHidden(true)
    getHiddenGames(session.steamId)
      .then(setHiddenGames)
      .catch(() => {})
      .finally(() => setLoadingHidden(false))
  }, [session?.steamId, activeTab])

  // Load dataset stats + model status when tab opens; also resume any in-progress pull
  useEffect(() => {
    if (activeTab !== "ai-dataset" || !session?.steamId) return
    getDatasetStats().then(setDatasetStats).catch(() => {})
    getModelStatus().then(setModelStatus).catch(() => {})
    // Resume polling if a pull was running before a page refresh
    getPullStatus(session.steamId).then(s => {
      if (s && s.status === "running") setPullStatus(s)
    }).catch(() => {})
  }, [activeTab, session?.steamId])

  // Poll pull progress
  useEffect(() => {
    if (!session?.steamId) return
    if (pullStatus?.status !== "running") return
    const id = setInterval(async () => {
      const s = await getPullStatus(session.steamId).catch(() => null)
      if (s) setPullStatus(s)
      if (s?.status !== "running") {
        clearInterval(id)
        getDatasetStats().then(setDatasetStats).catch(() => {})
      }
    }, 2000)
    return () => clearInterval(id)
  }, [pullStatus?.status, session?.steamId])

  useEffect(() => {
    if (expandStatus?.status !== "running") return
    const id = setInterval(async () => {
      const s = await getExpandStatus().catch(() => null)
      if (s) setExpandStatus(s)
      if (s?.status !== "running") {
        clearInterval(id)
        getDatasetStats().then(setDatasetStats).catch(() => {})
      }
    }, 2000)
    return () => clearInterval(id)
  }, [expandStatus?.status])

  async function handlePullLibrary(force = false) {
    if (!session?.steamId) return
    setShowPullLog(false)
    const res = await pullLibraryReviews(session.steamId, force).catch(() => null)
    if (!res) return
    if (res.status === "nothing_new") {
      setPullStatus(res)
    } else {
      setPullStatus({ ...res, status: "running" })
    }
  }

  async function handleCancelPull() {
    if (!session?.steamId) return
    await cancelPullLibrary(session.steamId).catch(() => null)
    // Status will update on next poll cycle
  }

  async function handleExpand() {
    const res = await expandDataset(150).catch(() => null)
    if (res) setExpandStatus({ status: "running", total: 150, done: 0, errors: 0 })
  }

  async function handleSearch(q: string) {
    setSearchQuery(q)
    if (q.length < 2) { setSearchResults([]); return }
    setSearching(true)
    const res = await searchDataset(q).catch(() => [] as GameSearchResult[])
    setSearchResults(res)
    setSearching(false)
  }

  function toggleStatusVisibility(status: GameStatus) {
    const next = visibleStatuses.includes(status)
      ? visibleStatuses.filter((s) => s !== status)
      : [...visibleStatuses, status]
    setVisibleStatuses(next)
    saveVisibleStatuses(next)
  }

  async function handleUnhide(appId: number) {
    if (!session) return
    await updateUserGame(session.steamId, appId, { hidden: false })
    setHiddenGames((prev) => prev.filter((g) => g.game.steam_appid !== appId))
  }

  async function handleDeleteAccount() {
    if (!session) return
    setDeleting(true)
    try {
      await deleteAccount(session.steamId)
      clearSessionCache()
      router.push("/api/auth/signout")
    } catch {
      setDeleting(false)
      setDeleteConfirm(false)
    }
  }

  async function handleRecalculate() {
    if (!session) return
    setRecalculating(true)
    setRecalcResult(null)
    try {
      const result = await recalculateStatuses(session.steamId)
      setRecalcResult(result)
    } finally {
      setRecalculating(false)
    }
  }

  async function handleSaveTaste() {
    if (!session) return
    setSavingTaste(true)
    try {
      const updated = await updateProfile(session.steamId, { taste_description: tasteDescription })
      setUserProfile(updated)
      setEditingTaste(false)
    } catch (error) {
      console.error("Failed to save taste description:", error)
      alert("Failed to save. Please try again.")
    } finally {
      setSavingTaste(false)
    }
  }

  async function handleSaveExploration(value: number) {
    if (!session) return
    setSavingExploration(true)
    try {
      const updated = await updateProfile(session.steamId, { exploration_preference: value / 100 })
      setUserProfile(updated)
    } catch (error) {
      console.error("Failed to save exploration preference:", error)
      alert("Failed to save. Please try again.")
    } finally {
      setSavingExploration(false)
    }
  }

  function handleQuestionResponse(questionId: string, value: string | number | string[]) {
    setQuestionnaireResponses(prev => ({ ...prev, [questionId]: value }))
  }

  function toggleMultipleChoice(questionId: string, option: string) {
    setQuestionnaireResponses(prev => {
      const current = (prev[questionId] as string[]) || []
      const updated = current.includes(option)
        ? current.filter((o: string) => o !== option)
        : [...current, option]
      return { ...prev, [questionId]: updated }
    })
  }

  async function handleSaveQuestionnaire() {
    if (!session) return
    setSavingTaste(true)
    try {
      const updated = await submitQuestionnaire(session.steamId, questionnaireResponses)
      setUserProfile(updated)
      setEditingQuestionnaire(false)
    } catch (error) {
      console.error("Failed to save questionnaire:", error)
      alert("Failed to save. Please try again.")
    } finally {
      setSavingTaste(false)
    }
  }

  function getAnswerDisplay(question: QuestionnaireQuestion): string {
    const answer = questionnaireResponses[question.id]
    if (answer === undefined || answer === null) return "—"
    
    if (question.type === "multiple_choice" && Array.isArray(answer)) {
      return answer.join(", ")
    }
    
    return String(answer)
  }

  const TABS = [
    { id: "profile" as const, label: "Profile" },
    { id: "hidden" as const, label: "Hidden Games" },
    { id: "categories" as const, label: "Categories" },
    { id: "performance" as const, label: "Performance" },
    { id: "master-db" as const, label: "Master Database" },
    { id: "ai-dataset" as const, label: "AI Dataset" },
  ]

  return (
    <div className="min-h-screen bg-bg-base">
      {session && <NavBar session={session} />}

      <main className="mx-auto max-w-3xl px-4 py-8">
        <h1 className="text-2xl font-orbitron font-bold text-text-primary mb-6">Settings</h1>

        {/* Tabs */}
        <div className="flex gap-1 border-b border-bg-border mb-8">
          {TABS.map(({ id, label }) => (
            <button
              key={id}
              onClick={() => setActiveTab(id)}
              className={cn(
                "px-4 py-2.5 text-sm font-medium transition-colors border-b-2 -mb-px",
                activeTab === id
                  ? "border-purple-500 text-purple-400"
                  : "border-transparent text-text-muted hover:text-text-secondary"
              )}
            >
              {label}
            </button>
          ))}
        </div>

        {/* ── Profile ── */}
        {activeTab === "profile" && (
          <div className="space-y-6">
            {/* Steam account */}
            <section className="rounded-xl border border-bg-border bg-bg-surface p-6">
              <h2 className="text-sm font-medium text-text-muted uppercase tracking-wide mb-4">
                Steam Account
              </h2>
              {session ? (
                <div className="flex items-center gap-4">
                  {session.avatar ? (
                    <Image
                      src={session.avatar}
                      alt={session.name}
                      width={56}
                      height={56}
                      className="rounded-full ring-2 ring-purple-600/30"
                      unoptimized
                    />
                  ) : (
                    <div className="h-14 w-14 rounded-full bg-purple-600/20 flex items-center justify-center">
                      <User className="h-7 w-7 text-purple-400" />
                    </div>
                  )}
                  <div>
                    <p className="text-lg font-semibold text-text-primary">{session.name}</p>
                    <p className="text-sm text-text-muted">ID: {session.steamId}</p>
                    <a
                      href={`https://steamcommunity.com/profiles/${session.steamId}`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="flex items-center gap-1 text-xs text-purple-400 hover:text-purple-300 mt-1"
                    >
                      <ExternalLink className="h-3 w-3" />
                      View Steam profile
                    </a>
                  </div>
                </div>
              ) : (
                <div className="flex items-center gap-4">
                  <Skeleton className="h-14 w-14 rounded-full" />
                  <div className="space-y-2">
                    <Skeleton className="h-5 w-32" />
                    <Skeleton className="h-4 w-24" />
                  </div>
                </div>
              )}

              <div className="mt-5 pt-5 border-t border-bg-border">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => router.push("/api/auth/signout")}
                  className="text-text-secondary"
                >
                  Sign out
                </Button>
              </div>
            </section>

            {/* Taste Profile */}
            <section className="rounded-xl border border-bg-border bg-bg-surface p-6 space-y-6">
              <div>
                <h2 className="text-sm font-medium text-text-muted uppercase tracking-wide mb-2">
                  Taste Profile & Recommendations
                </h2>
                <p className="text-sm text-text-muted">
                  Your gaming preferences help power personalized recommendations.
                </p>
              </div>
              
              {/* How Recommendations Work */}
              <div className="rounded-lg border border-bg-border bg-bg-elevated/30 p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-medium text-text-primary flex items-center gap-2">
                    <Brain className="h-4 w-4 text-purple-400" />
                    How Your Recommendations Work
                  </h3>
                  <button
                    onClick={() => setShowTechnicalDetails(!showTechnicalDetails)}
                    className="text-xs text-purple-400 hover:text-purple-300 flex items-center gap-1 transition-colors"
                  >
                    {showTechnicalDetails ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                    {showTechnicalDetails ? "Hide" : "Show"} Technical Details
                  </button>
                </div>
                
                <div className="space-y-3 text-xs text-text-secondary">
                  <div>
                    <p className="font-medium text-text-primary mb-1">📊 Match vs Strength — What&apos;s the Difference?</p>
                    <div className="space-y-2 bg-bg-elevated/50 p-3 rounded-lg border border-bg-border">
                      <div>
                        <p className="font-medium text-purple-400">✨ Match Score</p>
                        <p className="mt-0.5 italic text-text-muted">&quot;Does this play like my favorites?&quot;</p>
                        <p className="mt-1">
                          Measures <strong>similarity</strong> to games you&apos;ve already played and loved. 
                          High match = plays like your favorites. Based on genres, themes, and gameplay style.
                        </p>
                      </div>
                      <div>
                        <p className="font-medium text-amber-400">⭐ Strength Score</p>
                        <p className="mt-0.5 italic text-text-muted">&quot;How confident are we this is good?&quot;</p>
                        <p className="mt-1">
                          Measures <strong>confidence</strong> in the recommendation based on multiple quality signals: 
                          match + ratings + popularity + review sentiment + length fit. 
                          High strength = we&apos;re confident you&apos;ll like this, even if it&apos;s not an exact match.
                        </p>
                      </div>
                      <div className="pt-2 border-t border-bg-border">
                        <p className="text-text-muted italic">
                          <strong>Example:</strong> A game might have 65% match (somewhat similar) but 85% strength 
                          (highly rated, popular, positive reviews, good length) — meaning it&apos;s worth trying 
                          even though it&apos;s not exactly like your favorites.
                        </p>
                      </div>
                    </div>
                  </div>
                  
                  <div>
                    <p className="font-medium text-text-primary mb-1">🎯 Personalized Ranking</p>
                    <p>
                      The system learns from your play history (games you&apos;ve played, finished, or abandoned) 
                      to predict which games you&apos;ll enjoy. As you play more games and provide ratings, 
                      the recommendations become more accurate.
                    </p>
                  </div>
                  
                  <div>
                    <p className="font-medium text-text-primary mb-1">🧭 Diversity Badges</p>
                    <p>
                      Each game shows a badge indicating how it relates to your taste profile:
                    </p>
                    <ul className="mt-1 ml-4 space-y-0.5 list-disc">
                      <li><strong>🎯 Familiar</strong> — High semantic similarity to games you love</li>
                      <li><strong>🧭 New territory</strong> — Balances familiarity with exploration</li>
                      <li><strong>💎 Hidden gem</strong> — A serendipitous discovery outside your usual genres</li>
                    </ul>
                    <p className="mt-1 text-text-muted">
                      These badges use AI to understand the <em>meaning</em> of game features, not just genre overlap.
                    </p>
                  </div>
                  
                  <div>
                    <p className="font-medium text-text-primary mb-1">📊 What Powers It</p>
                    <ul className="mt-1 ml-4 space-y-0.5 list-disc">
                      <li>Your play history (playtime, achievements, status)</li>
                      <li>Game ratings you&apos;ve given</li>
                      <li>Questionnaire responses about your preferences</li>
                      <li>Semantic understanding of game genres, themes, and mechanics</li>
                      <li>Community reviews from Steam (for context and explanations)</li>
                    </ul>
                  </div>
                  
                  <div>
                    <p className="font-medium text-text-primary mb-1">🔄 Getting Better Over Time</p>
                    <p>
                      The more you use NextGame, the smarter it gets. Play games, rate them, 
                      and mark games as abandoned/paused to help the system learn what you truly enjoy.
                    </p>
                  </div>
                </div>
                
                {/* Technical Details */}
                {showTechnicalDetails && (
                  <div className="mt-4 pt-4 border-t border-bg-border space-y-4 text-xs">
                    <div className="bg-bg-base rounded-lg p-3 space-y-3 font-mono">
                      <div>
                        <p className="font-semibold text-text-primary mb-2">🔬 Learned Ranker (Logistic Regression)</p>
                        <ul className="space-y-1 text-text-secondary ml-4 list-disc">
                          <li><strong>Algorithm:</strong> Logistic Regression with L2 regularization</li>
                          <li><strong>Training Data:</strong> Games with playtime &gt; 0 minutes</li>
                          <li><strong>Positive Labels:</strong> Games with ≥60 min playtime OR status=played/playing OR is_favorite=true</li>
                          <li><strong>Negative Labels:</strong> Games with &lt;60 min playtime OR status=abandoned/paused</li>
                          <li><strong>Features (7):</strong> genre_match, theme_match, questionnaire_match, igdb_rating, popularity, sentiment, hltb_main</li>
                          <li><strong>Normalization:</strong> StandardScaler (zero mean, unit variance)</li>
                          <li><strong>Model File:</strong> <code>models/logistic_ranker_v1.pkl</code></li>
                        </ul>
                      </div>
                      
                      <div>
                        <p className="font-semibold text-text-primary mb-2">🎨 Diversity Scoring (Multi-Factor)</p>
                        <ul className="space-y-1 text-text-secondary ml-4 list-disc">
                          <li><strong>Semantic Similarity (40%):</strong> Cosine similarity between game metadata embedding and user taste profile embedding using sentence-transformers (all-MiniLM-L6-v2, 384-dim)</li>
                          <li><strong>Genre Exposure (30%):</strong> Jaccard similarity of game genres vs. user&apos;s top-played genres, weighted by playtime</li>
                          <li><strong>Playtime Distribution (20%):</strong> How game&apos;s expected playtime compares to user&apos;s typical session length</li>
                          <li><strong>Theme Rarity (10%):</strong> Inverse frequency of game themes in user&apos;s library</li>
                          <li><strong>Thresholds:</strong> Familiar ≥0.65, New territory 0.35-0.65, Hidden gem &lt;0.35</li>
                        </ul>
                      </div>
                      
                      <div>
                        <p className="font-semibold text-text-primary mb-2">🔀 MMR Diversity Reranking</p>
                        <ul className="space-y-1 text-text-secondary ml-4 list-disc">
                          <li><strong>Algorithm:</strong> Maximal Marginal Relevance</li>
                          <li><strong>Lambda (λ):</strong> Controlled by exploration slider (0-100%)</li>
                          <li><strong>Formula:</strong> MMR = λ × relevance - (1-λ) × max_similarity_to_selected</li>
                          <li><strong>Effect:</strong> Higher λ = more relevant (familiar) games, Lower λ = more diverse (novel) games</li>
                        </ul>
                      </div>
                      
                      <div>
                        <p className="font-semibold text-text-primary mb-2">📐 Content-Based Fallback (TF-IDF)</p>
                        <ul className="space-y-1 text-text-secondary ml-4 list-disc">
                          <li><strong>Algorithm:</strong> TF-IDF vectorization + cosine similarity</li>
                          <li><strong>Features:</strong> Concatenated genres, themes, game_modes, developer</li>
                          <li><strong>Used When:</strong> Learned ranker not yet trained (&lt;4 training examples)</li>
                          <li><strong>Model File:</strong> <code>models/content_model_v1.pkl</code></li>
                        </ul>
                      </div>
                      
                      <div>
                        <p className="font-semibold text-text-primary mb-2">🤖 AI Explanations (RAG Pipeline)</p>
                        <ul className="space-y-1 text-text-secondary ml-4 list-disc">
                          <li><strong>LLM:</strong> Ollama (openhermes or mistral:7b fallback)</li>
                          <li><strong>Embeddings:</strong> sentence-transformers all-MiniLM-L6-v2 (384-dim)</li>
                          <li><strong>Retrieval:</strong> Cosine similarity search over Steam review embeddings</li>
                          <li><strong>Context:</strong> Top 2 positive + 1 critical review injected into prompt</li>
                          <li><strong>Prompt:</strong> Grounded in user&apos;s top genres/themes + retrieved reviews</li>
                        </ul>
                      </div>
                    </div>
                  </div>
                )}
              </div>

              {userProfile ? (
                <div className="space-y-6">
                  {/* Questionnaire Section */}
                  {userProfile.questionnaire_completed_at && (
                    <div className="space-y-3">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2 text-xs text-green-400">
                          <CheckCircle className="h-3 w-3" />
                          Questionnaire completed on {new Date(userProfile.questionnaire_completed_at).toLocaleDateString()}
                        </div>
                        <button
                          onClick={() => setShowQuestionnaireView(!showQuestionnaireView)}
                          className="text-xs text-purple-400 hover:text-purple-300 flex items-center gap-1"
                        >
                          {showQuestionnaireView ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                          {showQuestionnaireView ? "Hide" : "View"} Responses
                        </button>
                      </div>

                      {showQuestionnaireView && (
                        <div className="bg-bg-base border border-bg-border rounded-lg p-4 space-y-4">
                          {editingQuestionnaire ? (
                            <div className="space-y-6">
                              {questions.map((q, idx) => (
                                <div key={q.id} className="space-y-2">
                                  <label className="block text-xs font-medium text-text-primary">
                                    {idx + 1}. {q.text}
                                  </label>

                                  {q.type === "single_choice" && (
                                    <div className="space-y-1.5">
                                      {q.options?.map(option => (
                                        <button
                                          key={option}
                                          type="button"
                                          onClick={() => handleQuestionResponse(q.id, option)}
                                          className={cn(
                                            "w-full text-left px-3 py-2 rounded text-xs border transition-all",
                                            questionnaireResponses[q.id] === option
                                              ? "border-purple-500 bg-purple-500/10 text-text-primary"
                                              : "border-bg-border bg-bg-elevated hover:border-purple-500/50 text-text-secondary"
                                          )}
                                        >
                                          {option}
                                        </button>
                                      ))}
                                    </div>
                                  )}

                                  {q.type === "multiple_choice" && (
                                    <div className="grid grid-cols-2 gap-1.5">
                                      {q.options?.map(option => {
                                        const selected = ((questionnaireResponses[q.id] as string[]) || []).includes(option)
                                        return (
                                          <button
                                            key={option}
                                            type="button"
                                            onClick={() => toggleMultipleChoice(q.id, option)}
                                            className={cn(
                                              "px-3 py-2 rounded text-xs border transition-all",
                                              selected
                                                ? "border-purple-500 bg-purple-500/10 text-text-primary"
                                                : "border-bg-border bg-bg-elevated hover:border-purple-500/50 text-text-secondary"
                                            )}
                                          >
                                            {option}
                                          </button>
                                        )
                                      })}
                                    </div>
                                  )}

                                  {q.type === "scale" && (
                                    <div className="flex items-center gap-2">
                                      <span className="text-xs text-text-muted">Not important</span>
                                      <div className="flex gap-1">
                                        {Array.from({ length: q.max_value! - q.min_value! + 1 }, (_, i) => i + q.min_value!).map(val => (
                                          <button
                                            key={val}
                                            type="button"
                                            onClick={() => handleQuestionResponse(q.id, val)}
                                            className={cn(
                                              "w-8 h-8 rounded-full text-xs border transition-all",
                                              questionnaireResponses[q.id] === val
                                                ? "border-purple-500 bg-purple-500 text-white"
                                                : "border-bg-border bg-bg-elevated hover:border-purple-500/50 text-text-secondary"
                                            )}
                                          >
                                            {val}
                                          </button>
                                        ))}
                                      </div>
                                      <span className="text-xs text-text-muted">Very important</span>
                                    </div>
                                  )}
                                </div>
                              ))}

                              <div className="flex justify-end gap-2 pt-2 border-t border-bg-border">
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  onClick={() => {
                                    if (userProfile.questionnaire_responses) {
                                      try {
                                        const parsed = JSON.parse(userProfile.questionnaire_responses)
                                        setQuestionnaireResponses(parsed)
                                      } catch {
                                        // ignore
                                      }
                                    }
                                    setEditingQuestionnaire(false)
                                  }}
                                  disabled={savingTaste}
                                >
                                  Cancel
                                </Button>
                                <Button
                                  size="sm"
                                  onClick={handleSaveQuestionnaire}
                                  disabled={savingTaste}
                                  className="bg-purple-600 hover:bg-purple-700"
                                >
                                  {savingTaste ? "Saving..." : "Save Changes"}
                                </Button>
                              </div>
                            </div>
                          ) : (
                            <div className="space-y-3">
                              {questions.map((q, idx) => (
                                <div key={q.id} className="flex items-start gap-3">
                                  <span className="text-xs text-text-muted shrink-0">{idx + 1}.</span>
                                  <div className="flex-1 min-w-0">
                                    <p className="text-xs font-medium text-text-primary mb-1">{q.text}</p>
                                    <p className="text-xs text-text-secondary">{getAnswerDisplay(q)}</p>
                                  </div>
                                </div>
                              ))}
                              <div className="flex justify-end pt-2 border-t border-bg-border">
                                <Button
                                  variant="outline"
                                  size="sm"
                                  onClick={() => setEditingQuestionnaire(true)}
                                >
                                  Edit Responses
                                </Button>
                              </div>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  )}

                  {/* Taste Description */}
                  <div className="space-y-3">
                    <h3 className="text-xs font-medium text-text-muted uppercase tracking-wide">
                      Taste Description
                    </h3>
                    {editingTaste ? (
                      <div className="space-y-3">
                        <textarea
                          value={tasteDescription}
                          onChange={(e) => setTasteDescription(e.target.value)}
                          placeholder="Example: I love immersive RPGs with deep stories and meaningful choices. I prefer single-player experiences where I can take my time exploring..."
                          maxLength={500}
                          className="w-full h-32 px-4 py-3 bg-bg-base border border-bg-border rounded-lg text-text-primary placeholder:text-text-muted focus:outline-none focus:ring-2 focus:ring-purple-500 resize-none"
                        />
                        <div className="flex items-center justify-between">
                          <p className="text-xs text-text-muted">
                            {tasteDescription.length}/500 characters
                          </p>
                          <div className="flex gap-2">
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => {
                                setTasteDescription(userProfile.taste_description || "")
                                setEditingTaste(false)
                              }}
                              disabled={savingTaste}
                            >
                              Cancel
                            </Button>
                            <Button
                              size="sm"
                              onClick={handleSaveTaste}
                              disabled={savingTaste}
                              className="bg-purple-600 hover:bg-purple-700"
                            >
                              {savingTaste ? "Saving..." : "Save"}
                            </Button>
                          </div>
                        </div>
                      </div>
                    ) : (
                      <div className="space-y-3">
                        {userProfile.taste_description ? (
                          <p className="text-sm text-text-secondary bg-bg-base px-4 py-3 rounded-lg border border-bg-border">
                            {userProfile.taste_description}
                          </p>
                        ) : (
                          <p className="text-sm text-text-muted italic">
                            No taste description yet. Add one to help improve your recommendations.
                          </p>
                        )}
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => setEditingTaste(true)}
                        >
                          {userProfile.taste_description ? "Edit" : "Add"} Description
                        </Button>
                      </div>
                    )}
                  </div>

                  {/* Exploration Preference */}
                  <div className="space-y-3">
                    <h3 className="text-xs font-medium text-text-muted uppercase tracking-wide">
                      Recommendation Diversity
                    </h3>
                    <p className="text-xs text-text-muted">
                      Controls variety in your recommendation list. Does not affect individual game similarity badges (those reflect semantic similarity to your taste profile).
                    </p>
                    <div className="space-y-4">
                      <div className="flex items-center justify-between text-xs">
                        <span className="text-text-muted">More Diverse</span>
                        <span className="text-text-primary font-medium">{explorationPreference}%</span>
                        <span className="text-text-muted">More Relevant</span>
                      </div>
                      <input
                        type="range"
                        min="0"
                        max="100"
                        step="5"
                        value={explorationPreference}
                        onChange={(e) => {
                          const value = parseInt(e.target.value)
                          setExplorationPreference(value)
                        }}
                        onMouseUp={(e) => {
                          const value = parseInt((e.target as HTMLInputElement).value)
                          handleSaveExploration(value)
                        }}
                        onTouchEnd={(e) => {
                          const value = parseInt((e.target as HTMLInputElement).value)
                          handleSaveExploration(value)
                        }}
                        disabled={savingExploration}
                        className="w-full h-2 bg-bg-base rounded-lg appearance-none cursor-pointer
                          [&::-webkit-slider-thumb]:appearance-none [&::-webkit-slider-thumb]:w-4 [&::-webkit-slider-thumb]:h-4 
                          [&::-webkit-slider-thumb]:rounded-full [&::-webkit-slider-thumb]:bg-purple-500 
                          [&::-webkit-slider-thumb]:cursor-pointer [&::-webkit-slider-thumb]:transition-all
                          [&::-webkit-slider-thumb]:hover:bg-purple-400 [&::-webkit-slider-thumb]:hover:scale-110
                          [&::-moz-range-thumb]:w-4 [&::-moz-range-thumb]:h-4 [&::-moz-range-thumb]:rounded-full 
                          [&::-moz-range-thumb]:bg-purple-500 [&::-moz-range-thumb]:border-0 
                          [&::-moz-range-thumb]:cursor-pointer [&::-moz-range-thumb]:transition-all
                          [&::-moz-range-thumb]:hover:bg-purple-400 [&::-moz-range-thumb]:hover:scale-110
                          disabled:opacity-50 disabled:cursor-not-allowed"
                      />
                      <div className="flex items-start gap-2 text-xs text-text-muted bg-bg-base border border-bg-border rounded-lg p-3">
                        <Brain className="h-4 w-4 shrink-0 mt-0.5 text-purple-400" />
                        <div className="space-y-1.5">
                          <p>
                            {explorationPreference < 33 ? (
                              <span>Prioritizing <strong className="text-text-primary">diverse</strong> list composition — maximizes genre variety in your top 20.</span>
                            ) : explorationPreference > 66 ? (
                              <span>Prioritizing <strong className="text-text-primary">highest-scoring</strong> games — may include similar titles if they rank well.</span>
                            ) : (
                              <span>Balanced mode — mixing top matches with variety.</span>
                            )}
                          </p>
                          <p className="text-[10px] text-text-muted/80 border-t border-bg-border pt-1.5">
                            <strong>Note:</strong> Similarity badges (Familiar, New territory, Hidden gem) are based on each game&apos;s semantic match to your taste profile and are independent of this slider.
                          </p>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              ) : (
                <Skeleton className="h-24 w-full" />
              )}
            </section>

            {/* Game statuses */}
            <section className="rounded-xl border border-bg-border bg-bg-surface p-6">
              <h2 className="text-sm font-medium text-text-muted uppercase tracking-wide mb-2">
                Game Statuses
              </h2>
              <p className="text-sm text-text-muted mb-4">
                Statuses are calculated automatically from your Steam data: 0 hours →{" "}
                <span className="text-text-secondary">Backlog</span>, hours played →{" "}
                <span className="text-purple-400">Playing</span>, 100% achievements →{" "}
                <span className="text-green-400">Played</span>. Run{" "}
                <strong className="text-text-primary">Update Statuses</strong> to re-apply this logic to
                your existing library without re-fetching from Steam.
              </p>
              {recalcResult && (
                <div className="mb-4 flex items-center gap-2 rounded-lg bg-green-500/10 border border-green-500/20 px-3 py-2 text-sm text-green-400">
                  <CheckCircle className="h-4 w-4 shrink-0" />
                  Updated {recalcResult.updated} of {recalcResult.total} games
                </div>
              )}
              <Button
                variant="outline"
                size="sm"
                onClick={handleRecalculate}
                disabled={recalculating || !session}
                className="gap-1.5"
              >
                <RotateCcw className={cn("h-3.5 w-3.5", recalculating && "animate-spin")} />
                {recalculating ? "Recalculating…" : "Update Statuses"}
              </Button>
            </section>

            {/* Danger zone */}
            <section className="rounded-xl border border-red-600/20 bg-bg-surface p-6">
              <h2 className="text-sm font-medium text-red-400 uppercase tracking-wide mb-2">
                Danger Zone
              </h2>
              <p className="text-sm text-text-muted mb-4">
                Deletes your account and all library data. This cannot be undone.
              </p>

              {!deleteConfirm ? (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setDeleteConfirm(true)}
                  className="border-red-600/30 text-red-400 hover:bg-red-600/10 hover:text-red-300"
                >
                  <Trash2 className="h-3.5 w-3.5 mr-1.5" />
                  Delete account
                </Button>
              ) : (
                <div className="flex items-center gap-3 rounded-lg bg-red-600/10 border border-red-600/20 px-4 py-3">
                  <AlertTriangle className="h-4 w-4 text-red-400 shrink-0" />
                  <p className="text-sm text-red-300 flex-1">
                    Are you sure? All your library data will be permanently deleted.
                  </p>
                  <div className="flex gap-2 shrink-0">
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => setDeleteConfirm(false)}
                      className="border-bg-border text-text-muted"
                    >
                      Cancel
                    </Button>
                    <Button
                      size="sm"
                      disabled={deleting}
                      onClick={handleDeleteAccount}
                      className="bg-red-600 hover:bg-red-500 text-white border-none"
                    >
                      {deleting ? "Deleting…" : "Delete"}
                    </Button>
                  </div>
                </div>
              )}
            </section>
          </div>
        )}

        {/* ── Hidden Games ── */}
        {activeTab === "hidden" && (
          <section className="space-y-3">
            <p className="text-sm text-text-muted">
              Games you&apos;ve hidden from your library. Click{" "}
              <Eye className="inline h-3.5 w-3.5 mx-0.5" /> to restore them.
            </p>

            {loadingHidden ? (
              <div className="space-y-3">
                {[...Array(4)].map((_, i) => (
                  <Skeleton key={i} className="h-16 w-full rounded-xl" />
                ))}
              </div>
            ) : hiddenGames.length === 0 ? (
              <div className="rounded-xl border border-bg-border bg-bg-surface p-12 text-center">
                <EyeOff className="mx-auto h-8 w-8 text-text-muted mb-3" />
                <p className="text-text-secondary">No hidden games</p>
                <p className="text-xs text-text-muted mt-1">
                  Open a game in your library and click &quot;Hide&quot; to exclude it.
                </p>
              </div>
            ) : (
              <div className="space-y-2">
                {hiddenGames.map((ug) => (
                  <div
                    key={ug.id}
                    className="flex items-center gap-3 rounded-xl border border-bg-border bg-bg-surface px-4 py-3"
                  >
                    {ug.game.header_image ? (
                      <Image
                        src={ug.game.header_image}
                        alt={ug.game.name}
                        width={72}
                        height={34}
                        className="rounded-md object-cover shrink-0"
                        unoptimized
                      />
                    ) : (
                      <div className="h-8 w-16 rounded-md bg-bg-elevated shrink-0 flex items-center justify-center">
                        <Gamepad2 className="h-4 w-4 text-text-muted" />
                      </div>
                    )}

                    <div className="flex-1 min-w-0">
                      <p className="text-sm font-medium text-text-primary truncate">{ug.game.name}</p>
                      <p className="text-xs text-text-muted">{formatPlaytime(ug.playtime_minutes)} played</p>
                    </div>

                    {ug.game.steam_appid != null && (
                      <button
                        onClick={() => handleUnhide(ug.game.steam_appid!)}
                        className="flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs text-text-muted hover:text-green-400 hover:bg-green-600/10 border border-bg-border transition-colors shrink-0"
                      >
                        <Eye className="h-3.5 w-3.5" />
                        Unhide
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </section>
        )}

        {/* ── Categories ── */}
        {activeTab === "categories" && (
          <section className="space-y-4">
            <p className="text-sm text-text-muted">
              Choose which categories appear as filter tabs in your library. Hidden categories
              are still tracked — games just won&apos;t show up in that tab.
            </p>

            <div className="rounded-xl border border-bg-border bg-bg-surface divide-y divide-bg-border">
              {STATUS_CONFIG.map(({ value, label, badgeClass }) => {
                const isVisible = visibleStatuses.includes(value)
                return (
                  <div key={value} className="flex items-center justify-between px-5 py-4">
                    <div className="flex items-center gap-3">
                      <span className={cn("rounded-full border px-2.5 py-0.5 text-xs font-medium", badgeClass)}>
                        {label}
                      </span>
                      <span className="text-sm text-text-muted">
                        {value === "backlog" && "Games you own but haven't started"}
                        {value === "playing" && "Currently in progress"}
                        {value === "played" && "Completed (100% achievements or manually set)"}
                        {value === "paused" && "On hold — you may return"}
                        {value === "abandoned" && "Stopped playing — no plans to return"}
                      </span>
                    </div>

                    <button
                      onClick={() => toggleStatusVisibility(value)}
                      className={cn(
                        "relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200",
                        isVisible ? "bg-purple-600" : "bg-bg-elevated"
                      )}
                      role="switch"
                      aria-checked={isVisible}
                    >
                      <span
                        className={cn(
                          "pointer-events-none inline-block h-4 w-4 rounded-full bg-white shadow transform transition-transform duration-200",
                          isVisible ? "translate-x-4" : "translate-x-0"
                        )}
                      />
                    </button>
                  </div>
                )
              })}
            </div>

            <p className="text-xs text-text-muted">
              Preferences are saved locally in your browser.
            </p>
          </section>
        )}

        {/* ── Performance ── */}
        {activeTab === "performance" && (
          <div className="space-y-4">
            <div className="rounded-lg border border-amber-600/20 bg-amber-600/5 px-4 py-3">
              <div className="flex items-start gap-3">
                <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" />
                <div className="text-sm text-amber-200/90">
                  <p className="font-medium mb-1">Performance metrics are page-specific</p>
                  <p className="text-xs text-amber-200/70">
                    Metrics reflect the most recent page navigation. First-time API calls (uncached) 
                    typically take 1-2s for stats/library endpoints due to database aggregations. 
                    Subsequent calls use Redis caching and respond in &lt;100ms.
                  </p>
                </div>
              </div>
            </div>
            <PerformancePanel />
          </div>
        )}

        {/* ── Master Database ── */}
        {activeTab === "master-db" && (
          <MasterDatabaseSection />
        )}

        {/* ── AI Dataset ── */}
        {activeTab === "ai-dataset" && (
          <div className="space-y-6">

            {/* Model status */}
            <section className="rounded-xl border border-bg-border bg-bg-surface p-6">
              <h2 className="flex items-center gap-2 text-sm font-medium text-text-muted uppercase tracking-wide mb-4">
                <Brain className="h-4 w-4" /> Active Model
              </h2>
              {!modelStatus ? (
                <Skeleton className="h-14 w-full" />
              ) : (
                <div className="flex items-start justify-between gap-4">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-orbitron text-lg text-text-primary">{modelStatus.active}</span>
                      {modelStatus.status === "ready" ? (
                        <CheckCircle2 className="h-4 w-4 text-green-400" />
                      ) : modelStatus.status === "downloading" ? (
                        <Loader2 className="h-4 w-4 text-amber-400 animate-spin" />
                      ) : (
                        <XCircle className="h-4 w-4 text-red-400" />
                      )}
                    </div>
                    <p className="text-xs text-text-muted mt-0.5">
                      {modelStatus.status === "ready" && `${modelStatus.size_gb} GB · ready`}
                      {modelStatus.status === "downloading" && `Configured: ${modelStatus.configured} — still downloading, using ${modelStatus.active} as fallback`}
                      {modelStatus.status === "unreachable" && "Ollama is not reachable — is it running?"}
                    </p>
                    {modelStatus.note && (
                      <p className="text-xs text-amber-400/80 mt-1">{modelStatus.note}</p>
                    )}
                  </div>
                  <Button variant="outline" size="sm" onClick={() => getModelStatus().then(setModelStatus)}>
                    <RefreshCw className="h-3.5 w-3.5" />
                  </Button>
                </div>
              )}
            </section>

            {/* Dataset overview */}
            <section className="rounded-xl border border-bg-border bg-bg-surface p-6">
              <div className="flex items-center justify-between mb-2">
                <div>
                  <h2 className="flex items-center gap-2 text-sm font-medium text-text-muted uppercase tracking-wide">
                    <Database className="h-4 w-4" /> Steam Reviews Dataset
                  </h2>
                  <p className="text-xs text-text-muted mt-1">
                    Community reviews used to train AI recommendations and explanations
                  </p>
                </div>
                <Button 
                  variant="ghost" 
                  size="sm" 
                  onClick={async () => {
                    const freshStats = await getDatasetStats()
                    setDatasetStats(freshStats)
                  }}
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                </Button>
              </div>
              {!datasetStats ? (
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mt-4">
                  {[...Array(4)].map((_, i) => <Skeleton key={i} className="h-16" />)}
                </div>
              ) : (
                <>
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4 mt-4">
                    <StatCard label="Games covered" value={datasetStats.games_covered} color="purple" />
                    <StatCard label="Total reviews" value={datasetStats.total_reviews.toLocaleString()} color="green" />
                    <StatCard label="Training pairs" value={datasetStats.training_pairs.toLocaleString()} color="blue" />
                    <StatCard label="Positive reviews" value={`${datasetStats.positive_reviews.toLocaleString()} ✓`} color="yellow" />
                  </div>
                  <div className="mb-4">
                    <div className="rounded-lg border border-bg-border bg-bg-elevated/30 p-3">
                      <div className="text-xs text-text-muted mb-1">HLTB Enrichment (Catalog Games)</div>
                      <div className="flex items-baseline gap-2">
                        <span className="text-lg font-orbitron text-cyan-400">
                          {datasetStats.hltb_with_data.toLocaleString()}
                        </span>
                        <span className="text-xs text-text-muted">
                          / {datasetStats.total_catalog_games.toLocaleString()} games
                        </span>
                      </div>
                      <div className="mt-2 h-1 w-full rounded-full bg-bg-elevated overflow-hidden">
                        <div 
                          className="h-full bg-cyan-500 rounded-full transition-all duration-700"
                          style={{ width: `${(datasetStats.hltb_with_data / datasetStats.total_catalog_games * 100).toFixed(1)}%` }}
                        />
                      </div>
                      <p className="text-xs text-text-muted mt-2">
                        {((datasetStats.hltb_with_data / datasetStats.total_catalog_games) * 100).toFixed(1)}% with data · {datasetStats.hltb_enriched_games.toLocaleString()} checked · auto-enriches when you open catalog games
                      </p>
                    </div>
                  </div>
                  <div className="flex gap-4 text-xs text-text-muted">
                    <span>Library: {datasetStats.library_reviews.toLocaleString()} reviews</span>
                    <span>·</span>
                    <span>Expanded: {datasetStats.expanded_reviews.toLocaleString()} reviews</span>
                  </div>
                </>
              )}
            </section>

            {/* Pull actions */}
            <section className="rounded-xl border border-bg-border bg-bg-surface p-6 space-y-4">
              <h2 className="text-sm font-medium text-text-muted uppercase tracking-wide mb-2">Collect Reviews</h2>

              {/* Library pull */}
              <div className="py-3 border-b border-bg-border space-y-3">
                <div className="flex items-start justify-between gap-4">
                  <div className="flex-1 min-w-0">
                    <p className="font-medium text-text-primary text-sm">Pull from your library</p>
                    <p className="text-xs text-text-muted mt-0.5">
                      Fetches the top community reviews for every game you own (~25 reviews/game).
                      Only new games are fetched — already-covered games are always skipped.
                    </p>

                    {/* Passive coverage badge — always visible once stats load */}
                    {datasetStats && (
                      <div className="mt-2 flex items-center gap-2 text-xs">
                        {datasetStats.library_covered >= datasetStats.library_games && datasetStats.library_games > 0
                          ? <span className="flex items-center gap-1 text-green-400 font-medium">
                              <CheckCircle2 className="h-3.5 w-3.5" />
                              All {datasetStats.library_games} library games are covered
                            </span>
                          : datasetStats.library_covered > 0
                          ? <span className="flex items-center gap-1 text-amber-400 font-medium">
                              <XCircle className="h-3.5 w-3.5" />
                              {datasetStats.library_covered}/{datasetStats.library_games} games covered
                              <span className="text-text-muted font-normal">
                                — {datasetStats.library_games - datasetStats.library_covered} still need reviews
                              </span>
                            </span>
                          : <span className="text-text-muted">No reviews collected yet for your library.</span>
                        }
                      </div>
                    )}
                  </div>

                  {/* Action buttons — always in the corner */}
                  <div className="flex flex-col gap-1.5 shrink-0">
                    <Button
                      size="sm"
                      onClick={() => handlePullLibrary()}
                      disabled={pullStatus?.status === "running"}
                    >
                      {pullStatus?.status === "running"
                        ? <><Loader2 className="h-3.5 w-3.5 animate-spin mr-1.5" />Pulling…</>
                        : "Pull Library"}
                    </Button>
                    {pullStatus?.status === "running" && (
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={handleCancelPull}
                        className="text-red-400 border-red-400/30 hover:bg-red-400/10 hover:text-red-300"
                      >
                        Stop
                      </Button>
                    )}
                  </div>
                </div>

                {/* Pull progress / result — only shown while running or after completion */}
                {pullStatus && pullStatus.status !== "idle" && (
                  <div className="space-y-1.5">
                    <div className="flex items-center gap-2 text-xs text-text-secondary flex-wrap">
                      {pullStatus.status === "running" && (
                        <><Loader2 className="h-3 w-3 animate-spin text-purple-400" />
                        Fetching {pullStatus.done}/{pullStatus.total} new games…
                        {(pullStatus.skipped ?? 0) > 0 && (
                          <span className="text-text-muted">({pullStatus.skipped} already covered, skipped)</span>
                        )}</>
                      )}
                      {pullStatus.status === "done" && (
                        <>
                          <CheckCircle2 className="h-3 w-3 text-green-400" />
                          Done — {pullStatus.log?.filter(e => e.status === "ok").length ?? 0} games added
                          {(pullStatus.skipped ?? 0) > 0 && <span className="text-text-muted">· {pullStatus.skipped} skipped</span>}
                          {(pullStatus.no_reviews?.length ?? 0) > 0 && <span className="text-amber-400">· {pullStatus.no_reviews!.length} had no Steam reviews</span>}
                          {pullStatus.errors > 0 && <span className="text-red-400">· {pullStatus.errors} errors</span>}
                        </>
                      )}
                      {pullStatus.status === "nothing_new" && (
                        <><CheckCircle2 className="h-3 w-3 text-green-400" /> All {pullStatus.skipped} games already have reviews — nothing to fetch.</>
                      )}
                      {pullStatus.status === "cancelled" && (
                        <><XCircle className="h-3 w-3 text-amber-400" /> Cancelled after {pullStatus.done}/{pullStatus.total} games.</>
                      )}
                      {pullStatus.status === "error" && (
                        <><XCircle className="h-3 w-3 text-red-400" /> Something went wrong.</>
                      )}
                    </div>

                    {pullStatus.status === "running" && (
                      <div className="h-1.5 w-full rounded-full bg-bg-elevated overflow-hidden">
                        <div
                          className="h-full bg-purple-500 transition-all duration-500"
                          style={{ width: `${Math.round((pullStatus.done / Math.max(pullStatus.total, 1)) * 100)}%` }}
                        />
                      </div>
                    )}

                    {(pullStatus.status === "done" || pullStatus.status === "cancelled") && pullStatus.log && pullStatus.log.length > 0 && (
                      <div>
                        <button
                          onClick={() => setShowPullLog(v => !v)}
                          className="flex items-center gap-1 text-xs text-purple-400 hover:text-purple-300 transition-colors"
                        >
                          {showPullLog ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                          {showPullLog ? "Hide" : "Show"} full pull log ({pullStatus.log.length} games)
                        </button>
                        {showPullLog && (
                          <div className="mt-2 max-h-64 overflow-y-auto rounded border border-border/30 bg-bg-elevated/50 text-xs divide-y divide-border/20">
                            {pullStatus.log.map(entry => (
                              <div key={entry.appid} className="flex items-center justify-between px-3 py-1.5 gap-3">
                                <span className="text-text-secondary truncate flex-1">{entry.name}</span>
                                <span className={cn(
                                  "shrink-0 font-medium",
                                  entry.status === "ok" && "text-green-400",
                                  entry.status === "no_reviews" && "text-amber-400",
                                  entry.status === "already_saved" && "text-text-muted",
                                  entry.status === "error" && "text-red-400",
                                )}>
                                  {entry.status === "ok" && `+${entry.count} reviews`}
                                  {entry.status === "no_reviews" && "no reviews on Steam"}
                                  {entry.status === "already_saved" && "already up to date"}
                                  {entry.status === "error" && (entry.reason ?? "error")}
                                </span>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}

                    {(pullStatus.status === "done" || pullStatus.status === "nothing_new") && (
                      <p className="text-xs text-text-muted">
                        Want to refresh existing reviews?{" "}
                        <button
                          onClick={() => handlePullLibrary(true)}
                          className="text-purple-400 hover:text-purple-300 underline underline-offset-2"
                        >
                          Re-pull all games
                        </button>
                      </p>
                    )}
                  </div>
                )}
              </div>

              {/* Expand */}
              <div className="flex items-start justify-between gap-4 py-3">
                <div>
                  <p className="font-medium text-text-primary text-sm">Expand to popular games</p>
                  <p className="text-xs text-text-muted mt-0.5">
                    Adds reviews for top-rated games beyond your library (up to 150 games).
                    Improves recommendation quality for games you haven&apos;t played yet.
                  </p>
                  {expandStatus && expandStatus.status !== "idle" && (
                    <div className="mt-2">
                      <div className="flex items-center gap-2 text-xs text-text-secondary">
                        {expandStatus.status === "running"
                          ? <><Loader2 className="h-3 w-3 animate-spin text-green-400" /> Fetching {expandStatus.done}/{expandStatus.total} games…</>
                          : expandStatus.status === "done"
                          ? <><CheckCircle2 className="h-3 w-3 text-green-400" /> Done — {expandStatus.total} games processed</>
                          : <><XCircle className="h-3 w-3 text-red-400" /> Failed</>
                        }
                      </div>
                      {expandStatus.status === "running" && (
                        <div className="mt-1.5 h-1.5 w-full rounded-full bg-bg-elevated overflow-hidden">
                          <div
                            className="h-full bg-green-500 transition-all duration-500"
                            style={{ width: `${Math.round((expandStatus.done / Math.max(expandStatus.total, 1)) * 100)}%` }}
                          />
                        </div>
                      )}
                    </div>
                  )}
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={handleExpand}
                  disabled={expandStatus?.status === "running"}
                  className="shrink-0"
                >
                  {expandStatus?.status === "running" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : "Expand"}
                </Button>
              </div>
            </section>

            {/* Semantic Embeddings */}
            <section className="rounded-xl border border-bg-border bg-bg-surface p-6">
              <h2 className="flex items-center gap-2 text-sm font-medium text-text-muted uppercase tracking-wide mb-1">
                <Brain className="h-4 w-4" /> Semantic Search (RAG)
              </h2>
              <p className="text-xs text-text-muted mb-4">
                Converts every review into a mathematical vector so the AI can find reviews
                that match <em>your taste</em>, not just the most-upvoted ones. Run this after pulling
                reviews to make AI insights significantly more personal.
              </p>

              <EmbedSection />
            </section>

            {/* Search */}
            <section className="rounded-xl border border-bg-border bg-bg-surface p-6">
              <h2 className="flex items-center gap-2 text-sm font-medium text-text-muted uppercase tracking-wide mb-4">
                <Search className="h-4 w-4" /> Search Coverage
              </h2>
              <p className="text-xs text-text-muted mb-3">
                Check whether a specific game has reviews collected and is contributing to the AI.
              </p>
              <Input
                value={searchQuery}
                onChange={(e) => handleSearch(e.target.value)}
                placeholder="Search by game name…"
                className="mb-3"
              />
              {searching && <div className="text-xs text-text-muted flex items-center gap-1"><Loader2 className="h-3 w-3 animate-spin" /> Searching…</div>}
              {!searching && searchQuery.length >= 2 && searchResults.length === 0 && (
                <p className="text-xs text-text-muted">
                  Not found in dataset.{" "}
                  <button onClick={() => handlePullLibrary()} className="text-purple-400 hover:underline">
                    Pull your library
                  </button>{" "}
                  to add it.
                </p>
              )}
              {searchResults.length > 0 && (
                <div className="space-y-2">
                  {searchResults.map((r) => (
                    <div key={r.steam_appid} className="flex items-center justify-between rounded-lg bg-bg-elevated px-3 py-2 text-xs">
                      <div>
                        <span className="font-medium text-text-primary">{r.game_name}</span>
                        <span className="ml-2 text-text-muted">{r.review_count} reviews · avg {r.avg_playtime_hours}h played</span>
                      </div>
                      <span className={cn(
                        "rounded-full px-2 py-0.5 text-[10px] font-medium",
                        r.source === "library"
                          ? "bg-purple-600/20 text-purple-300"
                          : "bg-green-600/20 text-green-300"
                      )}>
                        {r.source}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </section>

            {/* HLTB Enrichment */}
            <section className="rounded-xl border border-bg-border bg-bg-surface p-6 space-y-4">
              <h2 className="text-sm font-medium text-text-muted uppercase tracking-wide">HLTB Enrichment</h2>
              <p className="text-xs text-text-muted leading-relaxed">
                Fetches playtime estimates from HowLongToBeat.com for all games in the catalog.
                <strong className="text-amber-400"> Rate-limited (1 game every 2 seconds)</strong> to avoid
                blocking the application. Safe to run in the background while using the app.
              </p>

              <HltbEnrichmentSection />
            </section>

            {/* Embeddings */}
            <section className="rounded-xl border border-bg-border bg-bg-surface p-6 space-y-4">
              <h2 className="text-sm font-medium text-text-muted uppercase tracking-wide">Generate Embeddings</h2>
              <p className="text-xs text-text-muted leading-relaxed">
                Converts every review into a mathematical vector so the AI can find reviews
                that match <em>your taste</em>, not just the most-upvoted ones. Run this after pulling
                reviews to make AI insights significantly more personal.
              </p>

              <EmbedSection />
            </section>

            {/* Export */}
            <section className="rounded-xl border border-bg-border bg-bg-surface p-6">
              <h2 className="flex items-center gap-2 text-sm font-medium text-text-muted uppercase tracking-wide mb-2">
                <Download className="h-4 w-4" /> Export Training Data
              </h2>
              <p className="text-xs text-text-muted mb-4">
                Download all training pairs as JSONL for fine-tuning with unsloth / LoRA.
                Alpaca format is compatible with most fine-tuning frameworks.
              </p>
              <div className="flex gap-2">
                <a href={getDatasetExportUrl("alpaca")} download>
                  <Button size="sm" variant="outline" className="gap-1.5">
                    <Download className="h-3.5 w-3.5" />
                    Alpaca format
                  </Button>
                </a>
                <a href={getDatasetExportUrl("sharegpt")} download>
                  <Button size="sm" variant="outline" className="gap-1.5">
                    <Download className="h-3.5 w-3.5" />
                    ShareGPT format
                  </Button>
                </a>
              </div>
              {datasetStats && datasetStats.training_pairs === 0 && (
                <p className="text-xs text-amber-400/80 mt-3 flex items-center gap-1">
                  <AlertTriangle className="h-3 w-3" />
                  No training pairs yet — pull your library first.
                </p>
              )}
            </section>

          </div>
        )}
      </main>
    </div>
  )
}

function StatCard({ label, value, color }: { label: string; value: string | number; color: string }) {
  const colors: Record<string, string> = {
    purple: "text-purple-400",
    green:  "text-green-400",
    blue:   "text-blue-400",
    yellow: "text-yellow-400",
  }
  return (
    <div className="rounded-lg bg-bg-elevated p-3">
      <p className={cn("text-xl font-orbitron font-bold", colors[color] ?? "text-text-primary")}>{value}</p>
      <p className="text-xs text-text-muted mt-0.5">{label}</p>
    </div>
  )
}
