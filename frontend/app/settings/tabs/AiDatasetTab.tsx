"use client"

import { useEffect, useState } from "react"
import {
  AlertTriangle, Brain, Database, Search, Download, RefreshCw,
  CheckCircle2, Loader2, XCircle, ChevronDown, ChevronUp,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { Input } from "@/components/ui/input"
import { UnmatchedIgdbModal } from "@/components/UnmatchedIgdbModal"
import { cn } from "@/lib/utils"
import {
  getDatasetStats, getModelStatus, pullLibraryReviews, cancelPullLibrary, getPullStatus,
  expandDataset, getExpandStatus, searchDataset, getDatasetExportUrl,
  triggerEmbed, getEmbedStatus, type EmbedStatus,
  getHltbEnrichmentStatus, triggerHltbEnrichment, cancelHltbEnrichment, type HltbEnrichmentStatus,
  getRecheckUnmatchedStatus, triggerRecheckUnmatched, cancelRecheckUnmatched, type RecheckUnmatchedStatus,
} from "@/lib/api"
import type {
  DatasetStats, DatasetPullStatus, ModelStatus, GameSearchResult,
} from "@/lib/api"
import type { SessionData } from "@/lib/session"

// ── HLTB Enrichment section component ────────────────────────────────────────
function HltbEnrichmentSection() {
  const [status, setStatus] = useState<HltbEnrichmentStatus | null>(null)
  const [loading, setLoading] = useState(false)

  // Poll while running
  useEffect(() => {
    if (status?.status !== "running") return
    const id = setInterval(async () => {
      const s = await getHltbEnrichmentStatus().catch(() => null)
      if (s) setStatus(s)
      if (s?.status !== "running") clearInterval(id)
    }, 3000)
    return () => clearInterval(id)
  }, [status?.status])

  // Load initial status
  useEffect(() => {
    getHltbEnrichmentStatus().then(setStatus).catch(() => {})
  }, [])

  async function handleEnrich() {
    setLoading(true)
    const res = await triggerHltbEnrichment().catch(() => null)
    if (res) {
      // Immediately poll for status
      const s = await getHltbEnrichmentStatus().catch(() => null)
      if (s) setStatus(s)
    }
    setLoading(false)
  }

  async function handleCancel() {
    await cancelHltbEnrichment().catch(() => null)
    // Status will update on the next poll cycle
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
              {status.status === "idle" && status.total_unenriched > 0 && status.blocked_by && (
                <><Loader2 className="h-3 w-3 animate-spin text-blue-400" />
                {status.total_unenriched} games need HLTB enrichment — waiting on Recheck Unmatched Games to
                finish with the shared HowLongToBeat rate limit.</>
              )}
              {status.status === "idle" && status.total_unenriched > 0 && !status.blocked_by && (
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
            {status.message && status.status !== "running" && !status.blocked_by && (
              <p className="text-xs text-text-muted">{status.message}</p>
            )}
          </div>
        )}
      </div>
      <div className="flex flex-col gap-1.5 shrink-0">
        <Button
          size="sm"
          onClick={handleEnrich}
          disabled={loading || status?.status === "running" || status?.total_unenriched === 0}
        >
          {status?.status === "running"
            ? <><Loader2 className="h-3.5 w-3.5 animate-spin mr-1.5" />Enriching…</>
            : "Enrich HLTB"}
        </Button>
        {status?.status === "running" && (
          <Button
            size="sm"
            variant="outline"
            onClick={handleCancel}
            className="text-red-400 border-red-400/30 hover:bg-red-400/10 hover:text-red-300"
          >
            Stop
          </Button>
        )}
      </div>
    </div>
  )
}

// ── Recheck unmatched games section component ─────────────────────────────────
function RecheckUnmatchedSection() {
  const [status, setStatus] = useState<RecheckUnmatchedStatus | null>(null)
  const [loading, setLoading] = useState(false)
  const [manualMatchOpen, setManualMatchOpen] = useState(false)

  // Poll while running
  useEffect(() => {
    if (status?.status !== "running") return
    const id = setInterval(async () => {
      const s = await getRecheckUnmatchedStatus().catch(() => null)
      if (s) setStatus(s)
      if (s?.status !== "running") clearInterval(id)
    }, 3000)
    return () => clearInterval(id)
  }, [status?.status])

  // Load initial status
  useEffect(() => {
    getRecheckUnmatchedStatus().then(setStatus).catch(() => {})
  }, [])

  async function handleRecheck() {
    setLoading(true)
    const res = await triggerRecheckUnmatched().catch(() => null)
    if (res) {
      const s = await getRecheckUnmatchedStatus().catch(() => null)
      if (s) setStatus(s)
    }
    setLoading(false)
  }

  async function handleCancel() {
    await cancelRecheckUnmatched().catch(() => null)
    // Status will update on the next poll cycle
  }

  const pct = status?.batch_total ? Math.round(((status.done ?? 0) / status.batch_total) * 100) : 0

  return (
    <div className="flex items-start justify-between gap-4">
      <div className="flex-1 min-w-0">
        {status && (
          <div className="space-y-1.5">
            <div className="flex items-center gap-2 text-xs text-text-secondary flex-wrap">
              {status.status === "running" && (
                <><Loader2 className="h-3 w-3 animate-spin text-blue-400" />
                Rechecking {status.done}/{status.batch_total} games ({pct}%)… (HLTB games wait their turn if
                Enrich HLTB is already using the shared rate limit)</>
              )}
              {status.status === "complete" && (
                <><CheckCircle2 className="h-3 w-3 text-green-400" />
                Nothing to recheck — every game has either matched or been asked recently.</>
              )}
              {status.status === "idle" && status.total > 0 && (
                <><AlertTriangle className="h-3 w-3 text-amber-400" />
                {status.igdb_no_match} with no IGDB match · {status.hltb_no_match} with no HLTB data
                {status.appid_no_match > 0 && ` · ${status.appid_no_match} with no Steam listing`}.
                Worth another look after a matching fix or a library update — nothing retries these on its own.</>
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
            {status.igdb_no_match > 0 && (
              <button
                onClick={() => setManualMatchOpen(true)}
                className="text-xs text-purple-400 hover:underline"
              >
                Match {status.igdb_no_match} game{status.igdb_no_match === 1 ? "" : "s"} manually
              </button>
            )}
          </div>
        )}
      </div>
      <div className="flex flex-col gap-1.5 shrink-0">
        <Button
          size="sm"
          onClick={handleRecheck}
          disabled={loading || status?.status === "running" || status?.total === 0}
        >
          {status?.status === "running"
            ? <><Loader2 className="h-3.5 w-3.5 animate-spin mr-1.5" />Rechecking…</>
            : "Recheck Unmatched"}
        </Button>
        {status?.status === "running" && (
          <Button
            size="sm"
            variant="outline"
            onClick={handleCancel}
            className="text-red-400 border-red-400/30 hover:bg-red-400/10 hover:text-red-300"
          >
            Stop
          </Button>
        )}
      </div>
      <UnmatchedIgdbModal
        open={manualMatchOpen}
        onOpenChange={setManualMatchOpen}
        onMatched={() => getRecheckUnmatchedStatus().then(setStatus).catch(() => {})}
      />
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

/** Review dataset, embeddings, HLTB enrichment and model status. */
export function AiDatasetTab({ session }: { session: SessionData | null }) {
  const [datasetStats, setDatasetStats] = useState<DatasetStats | null>(null)
  const [modelStatus, setModelStatus] = useState<ModelStatus | null>(null)
  const [pullStatus, setPullStatus] = useState<DatasetPullStatus | null>(null)
  const [expandStatus, setExpandStatus] = useState<DatasetPullStatus | null>(null)
  const [searchQuery, setSearchQuery] = useState("")
  const [searchResults, setSearchResults] = useState<GameSearchResult[]>([])
  const [searching, setSearching] = useState(false)
  const [showPullLog, setShowPullLog] = useState(false)

  // Load dataset stats + model status when tab opens; also resume any in-progress pull
  useEffect(() => {
    if (!session?.steamId) return
    getDatasetStats().then(setDatasetStats).catch(() => {})
    getModelStatus().then(setModelStatus).catch(() => {})
    // Resume polling if a pull was running before a page refresh
    getPullStatus().then(s => {
      if (s && s.status === "running") setPullStatus(s)
    }).catch(() => {})
  }, [session?.steamId])

  // Poll pull progress
  useEffect(() => {
    if (!session?.steamId) return
    if (pullStatus?.status !== "running") return
    const id = setInterval(async () => {
      const s = await getPullStatus().catch(() => null)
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
    const res = await pullLibraryReviews(force).catch(() => null)
    if (!res) return
    if (res.status === "nothing_new") {
      setPullStatus(res)
    } else {
      setPullStatus({ ...res, status: "running" })
    }
  }

  async function handleCancelPull() {
    if (!session?.steamId) return
    await cancelPullLibrary().catch(() => null)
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

  return (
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

      {/* Recheck unmatched games */}
      <section className="rounded-xl border border-bg-border bg-bg-surface p-6 space-y-4">
        <h2 className="text-sm font-medium text-text-muted uppercase tracking-wide">Recheck Unmatched Games</h2>
        <p className="text-xs text-text-muted leading-relaxed">
          Re-attempts IGDB, HowLongToBeat, and Steam appid lookups for games that came up
          empty on a previous check. Nothing retries these on its own — a matching-quality
          fix or an upstream library update only helps a game once it&apos;s asked again.
        </p>

        <RecheckUnmatchedSection />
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
  )
}
