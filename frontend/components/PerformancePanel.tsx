"use client"

import { useEffect, useState, useCallback } from "react"
import { RefreshCw, CheckCircle, AlertTriangle, XCircle, Info, Download } from "lucide-react"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import { isExpectedMiss, describeFailure, failureAdvice } from "@/lib/performanceCalls"

// ── Types ─────────────────────────────────────────────────────────────────────

interface NavTiming {
  dns: number
  tcp: number
  ttfb: number
  domInteractive: number
  domComplete: number
  pageLoad: number
}

interface WebVitals {
  fcp: number | null
  lcp: number | null
  cls: number | null
  ttfb: number | null
}

interface ApiCall {
  label: string
  duration: number
  /** bytes transferred (0 if served from cache) */
  size: number
  cached: boolean
  status?: number
  failed?: boolean
}

interface MemoryInfo {
  usedMB: number
  totalMB: number
  limitMB: number
  pressureLevel: "low" | "medium" | "high"
}

interface CatalogMetrics {
  /** null while the catalog size is still unknown (stats not loaded yet) */
  totalCatalogGames: number | null
  catalogGamesLoaded: number
  catalogSearchActive: boolean
  catalogSearchTerm: string
  catalogLoadTime: number | null
  catalogSearchTime: number | null
}

interface PerfSnapshot {
  collectedAt: string
  nav: NavTiming | null
  vitals: WebVitals
  apiCalls: ApiCall[]
  memory: MemoryInfo | null
  totalGames: number
  domNodeCount: number
  catalog: CatalogMetrics | null
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function ms(n: number) {
  return `${Math.round(n)} ms`
}

function round1(n: number) {
  return n.toFixed(1)
}

const isNumber = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v)

/**
 * Catalog metrics are handed over through sessionStorage by the Catalog page,
 * so they can be partial (the catalog total is stored as null until stats
 * load) or stale. Validate every field instead of trusting the stored shape.
 */
function parseCatalogMetrics(raw: string | null): CatalogMetrics | null {
  if (!raw) return null
  try {
    const v = JSON.parse(raw) as Partial<Record<keyof CatalogMetrics, unknown>> | null
    if (!v || typeof v !== "object") return null
    return {
      totalCatalogGames: isNumber(v.totalCatalogGames) ? v.totalCatalogGames : null,
      catalogGamesLoaded: isNumber(v.catalogGamesLoaded) ? v.catalogGamesLoaded : 0,
      catalogSearchActive: v.catalogSearchActive === true,
      catalogSearchTerm: typeof v.catalogSearchTerm === "string" ? v.catalogSearchTerm : "",
      catalogLoadTime: isNumber(v.catalogLoadTime) ? v.catalogLoadTime : null,
      catalogSearchTime: isNumber(v.catalogSearchTime) ? v.catalogSearchTime : null,
    }
  } catch {
    return null
  }
}

function ratingForMs(
  val: number | null,
  thresholds: [number, number] // [good, needs-improvement]
): "good" | "warn" | "bad" | "unknown" {
  if (val === null) return "unknown"
  if (val <= thresholds[0]) return "good"
  if (val <= thresholds[1]) return "warn"
  return "bad"
}

function collect(totalGames: number, catalogMetrics?: CatalogMetrics): PerfSnapshot {
  // Navigation timing
  let nav: NavTiming | null = null
  const navEntries = performance.getEntriesByType("navigation") as PerformanceNavigationTiming[]
  if (navEntries.length > 0) {
    const e = navEntries[0]
    nav = {
      dns: e.domainLookupEnd - e.domainLookupStart,
      tcp: e.connectEnd - e.connectStart,
      ttfb: e.responseStart - e.requestStart,
      domInteractive: e.domInteractive - e.fetchStart,
      domComplete: e.domContentLoadedEventEnd - e.fetchStart,
      pageLoad: e.loadEventEnd - e.fetchStart,
    }
  }

  // Web vitals
  const fcpEntries = performance.getEntriesByName("first-contentful-paint")
  const lcpEntries = performance.getEntriesByType("largest-contentful-paint")
  const clsEntries = performance.getEntriesByType("layout-shift") as PerformanceEntry[]

  const cls = clsEntries.reduce((sum, e) => {
    // @ts-expect-error value is non-standard
    return sum + (e.hadRecentInput ? 0 : (e.value ?? 0))
  }, 0)

  const vitals: WebVitals = {
    fcp: fcpEntries.length ? fcpEntries[0].startTime : null,
    lcp: lcpEntries.length ? lcpEntries[lcpEntries.length - 1].startTime : null,
    cls: clsEntries.length ? cls : null,
    ttfb: nav?.ttfb ?? null,
  }

  // API calls — filter to our proxy only
  const resources = performance.getEntriesByType("resource") as PerformanceResourceTiming[]
  const apiCalls: ApiCall[] = resources
    .filter((e) => e.name.includes("/api/"))
    .map((e) => {
      const label = e.name.replace(/^.*\/api\/proxy\//, "").replace(/^.*\/api\//, "")
      // responseStatus is non-standard but available in some browsers
      const status = (e as PerformanceResourceTiming & { responseStatus?: number }).responseStatus ?? 0
      // A 404 from "does this game have a review yet?" is a normal answer, not a fault.
      const failed = !isExpectedMiss(label, status) && (e.duration === 0 || status >= 400 || (e.duration > 30000 && e.transferSize === 0))
      return {
        label,
        duration: e.duration,
        size: e.transferSize ?? 0,
        cached: e.transferSize === 0 && e.duration < 50,
        status: status > 0 ? status : undefined,
        failed,
      }
    })
    .sort((a, b) => b.duration - a.duration)

  // Memory (Chrome-only)
  // @ts-expect-error non-standard API
  const mem = performance.memory
  let memory: MemoryInfo | null = null
  if (mem) {
    const usedMB = mem.usedJSHeapSize / 1_048_576
    const totalMB = mem.totalJSHeapSize / 1_048_576
    const limitMB = mem.jsHeapSizeLimit / 1_048_576
    const pct = usedMB / limitMB
    memory = {
      usedMB,
      totalMB,
      limitMB,
      pressureLevel: pct < 0.3 ? "low" : pct < 0.6 ? "medium" : "high",
    }
  }

  return {
    collectedAt: new Date().toLocaleTimeString(),
    nav,
    vitals,
    apiCalls,
    memory,
    totalGames,
    domNodeCount: document.querySelectorAll("*").length,
    catalog: catalogMetrics || null,
  }
}

// ── UI helpers ────────────────────────────────────────────────────────────────

const RATING_ICON = {
  good: <CheckCircle className="h-4 w-4 text-green-400" />,
  warn: <AlertTriangle className="h-4 w-4 text-warning-400" />,
  bad: <XCircle className="h-4 w-4 text-danger-400" />,
  unknown: <Info className="h-4 w-4 text-text-muted" />,
}

const RATING_VALUE = {
  good: "text-green-400",
  warn: "text-warning-400",
  bad: "text-danger-400",
  unknown: "text-text-muted",
}

function MetricRow({
  label,
  value,
  rating,
  note,
}: {
  label: string
  value: string
  rating?: "good" | "warn" | "bad" | "unknown"
  note?: string
}) {
  const r = rating ?? "unknown"
  return (
    <div className="flex items-center justify-between py-2.5 px-4 border-b border-bg-border last:border-0">
      <div>
        <span className="text-sm text-text-secondary">{label}</span>
        {note && <span className="ml-2 text-xs text-text-muted">({note})</span>}
      </div>
      <div className="flex items-center gap-2">
        <span className={cn("text-sm font-mono font-medium", RATING_VALUE[r])}>{value}</span>
        {RATING_ICON[r]}
      </div>
    </div>
  )
}

function SectionCard({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-bg-border bg-bg-surface overflow-hidden">
      <div className="px-4 py-3 border-b border-bg-border bg-bg-elevated/50">
        <h3 className="text-xs font-semibold uppercase tracking-widest text-text-muted">{title}</h3>
      </div>
      {children}
    </div>
  )
}

// ── Main component ────────────────────────────────────────────────────────────

export function PerformancePanel({ 
  totalGames = 0,
  catalogMetrics
}: { 
  totalGames?: number
  catalogMetrics?: CatalogMetrics
}) {
  const [snap, setSnap] = useState<PerfSnapshot | null>(null)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(() => {
    try {
      // Try to load catalog metrics from sessionStorage if not provided
      const metrics =
        catalogMetrics ??
        (typeof window !== "undefined"
          ? parseCatalogMetrics(window.sessionStorage.getItem("catalog_metrics"))
          : null)
      setSnap(collect(totalGames, metrics ?? undefined))
      setError(null)
    } catch (e) {
      setSnap(null)
      setError(e instanceof Error ? e.message : "Unknown error")
    }
  }, [totalGames, catalogMetrics])

  const exportJson = useCallback(() => {
    if (!snap) return
    
    const exportData = {
      timestamp: new Date().toISOString(),
      url: window.location.href,
      userAgent: navigator.userAgent,
      viewport: {
        width: window.innerWidth,
        height: window.innerHeight,
      },
      metrics: snap,
    }
    
    const blob = new Blob([JSON.stringify(exportData, null, 2)], { type: "application/json" })
    const url = URL.createObjectURL(blob)
    const a = document.createElement("a")
    a.href = url
    a.download = `performance-${new Date().toISOString().replace(/[:.]/g, "-")}.json`
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(url)
  }, [snap])

  useEffect(() => {
    // Give PerformanceObserver time to populate LCP/CLS before first collect
    const t = setTimeout(refresh, 300)
    return () => clearTimeout(t)
  }, [refresh])

  return (
    <div className="space-y-5">
      {/* Toolbar */}
      <div className="flex items-center justify-between">
        <div>
          <p className="text-sm text-text-muted">
            Snapshot of browser performance metrics collected at runtime.
            {snap && (
              <span className="ml-2 text-xs text-text-muted">
                Captured at {snap.collectedAt}
              </span>
            )}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button 
            variant="outline" 
            size="sm" 
            onClick={exportJson} 
            disabled={!snap}
            className="gap-1.5 shrink-0"
          >
            <Download className="h-3.5 w-3.5" />
            Export JSON
          </Button>
          <Button variant="outline" size="sm" onClick={refresh} className="gap-1.5 shrink-0">
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </Button>
        </div>
      </div>

      {error ? (
        <div
          role="alert"
          className="rounded-xl border border-danger-600/30 bg-danger-600/5 px-4 py-6 text-center text-sm"
        >
          <p className="font-medium text-danger-400">Couldn&apos;t collect performance metrics</p>
          <p className="mt-1 text-xs text-text-muted">
            {error}. Use Refresh to try again, or reload the page.
          </p>
        </div>
      ) : !snap ? (
        <div className="text-center py-12 text-text-muted text-sm">Collecting metrics…</div>
      ) : (
        <>
          {/* ── Core Web Vitals ── */}
          <SectionCard title="Core Web Vitals">
            <MetricRow
              label="First Contentful Paint (FCP)"
              value={snap.vitals.fcp !== null ? ms(snap.vitals.fcp) : "—"}
              rating={ratingForMs(snap.vitals.fcp, [1800, 3000])}
              note="good ≤1.8 s"
            />
            <MetricRow
              label="Largest Contentful Paint (LCP)"
              value={snap.vitals.lcp !== null ? ms(snap.vitals.lcp) : "—"}
              rating={ratingForMs(snap.vitals.lcp, [2500, 4000])}
              note="good ≤2.5 s"
            />
            <MetricRow
              label="Cumulative Layout Shift (CLS)"
              value={snap.vitals.cls !== null ? round1(snap.vitals.cls) : "—"}
              rating={
                snap.vitals.cls === null
                  ? "unknown"
                  : snap.vitals.cls <= 0.1
                  ? "good"
                  : snap.vitals.cls <= 0.25
                  ? "warn"
                  : "bad"
              }
              note="good ≤0.1"
            />
            <MetricRow
              label="Time to First Byte (TTFB)"
              value={snap.vitals.ttfb !== null ? ms(snap.vitals.ttfb) : "—"}
              rating={ratingForMs(snap.vitals.ttfb, [800, 1800])}
              note="good ≤800 ms"
            />
          </SectionCard>

          {/* ── Navigation Timing ── */}
          {snap.nav ? (
            <SectionCard title="Navigation Timing">
              <MetricRow
                label="DNS Lookup"
                value={ms(snap.nav.dns)}
                rating={ratingForMs(snap.nav.dns, [50, 200])}
              />
              <MetricRow
                label="TCP Connect"
                value={ms(snap.nav.tcp)}
                rating={ratingForMs(snap.nav.tcp, [100, 500])}
              />
              <MetricRow
                label="DOM Interactive"
                value={ms(snap.nav.domInteractive)}
                rating={ratingForMs(snap.nav.domInteractive, [1500, 3500])}
              />
              <MetricRow
                label="DOM Complete"
                value={ms(snap.nav.domComplete)}
                rating={ratingForMs(snap.nav.domComplete, [2000, 4500])}
              />
              <MetricRow
                label="Page Load (total)"
                value={ms(snap.nav.pageLoad)}
                rating={ratingForMs(snap.nav.pageLoad, [2500, 5000])}
              />
            </SectionCard>
          ) : (
            <SectionCard title="Navigation Timing">
              <div className="px-4 py-6 text-sm text-text-muted text-center">
                Navigation timing not available. Reload the page to capture it.
              </div>
            </SectionCard>
          )}

          {/* ── API Calls ── */}
          <SectionCard title={`API Calls (${snap.apiCalls.length} recorded)`}>
            {snap.apiCalls.length === 0 ? (
              <div className="px-4 py-6 text-sm text-text-muted text-center">
                No API calls recorded. Navigate to the Library page first, then return here.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-bg-border text-text-muted">
                      <th className="text-left px-4 py-2 font-medium">Endpoint</th>
                      <th className="text-right px-4 py-2 font-medium">Duration</th>
                      <th className="text-right px-4 py-2 font-medium">Size</th>
                      <th className="text-right px-4 py-2 font-medium">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {snap.apiCalls.map((call, i) => {
                      const dRating = call.failed ? "bad" : ratingForMs(call.duration, [200, 800])
                      return (
                        <tr
                          key={i}
                          className={cn(
                            "border-b border-bg-border/50 last:border-0 hover:bg-bg-elevated/30",
                            call.failed && "bg-danger-600/5"
                          )}
                        >
                          <td className="px-4 py-2.5 font-mono text-text-secondary truncate max-w-[260px]">
                            {call.label}
                            {call.failed && (
                              <span className="ml-2 text-xs text-danger-400">(failed)</span>
                            )}
                          </td>
                          <td className={cn("px-4 py-2.5 text-right font-mono", RATING_VALUE[dRating])}>
                            {ms(call.duration)}
                          </td>
                          <td className="px-4 py-2.5 text-right text-text-muted">
                            {call.cached
                              ? "cached"
                              : call.size > 0
                              ? `${(call.size / 1024).toFixed(1)} KB`
                              : call.failed
                              ? "timeout"
                              : "—"}
                          </td>
                          <td className="px-4 py-2.5 text-right">
                            <span className="inline-flex items-center gap-1.5">
                              {call.status && (
                                <span className={cn(
                                  "text-xs font-mono",
                                  call.status >= 500 ? "text-danger-400" :
                                  call.status >= 400 ? "text-warning-400" :
                                  call.status >= 300 ? "text-info-400" :
                                  "text-green-400"
                                )}>
                                  {call.status}
                                </span>
                              )}
                              {RATING_ICON[dRating]}
                            </span>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>

                {/* Summary row */}
                <div className="flex items-center justify-between px-4 py-2 bg-bg-elevated/30 border-t border-bg-border text-xs text-text-muted">
                  <span>Total API overhead</span>
                  <span className="font-mono font-medium text-text-secondary">
                    {ms(snap.apiCalls.reduce((s, c) => s + c.duration, 0))}
                  </span>
                </div>
              </div>
            )}
          </SectionCard>

          {/* ── Virtual Rendering ── */}
          <SectionCard title="Virtual Rendering">
            <MetricRow
              label="Games in library"
              value={snap.totalGames.toLocaleString()}
            />
            <MetricRow
              label="Current DOM nodes"
              value={snap.domNodeCount.toLocaleString()}
              rating={snap.domNodeCount < 1500 ? "good" : snap.domNodeCount < 3000 ? "warn" : "bad"}
              note="good <1 500"
            />
            <MetricRow
              label="Estimated DOM without virtualiser"
              value={snap.totalGames > 0 ? (snap.totalGames * 22).toLocaleString() : "—"}
              note="~22 nodes / card"
            />
            <MetricRow
              label="DOM reduction"
              value={
                snap.totalGames > 0
                  ? `${(100 - (snap.domNodeCount / (snap.totalGames * 22)) * 100).toFixed(0)}%`
                  : "—"
              }
              rating="good"
            />
          </SectionCard>

          {/* ── Memory ── */}
          <SectionCard title="Memory (JS Heap)">
            {snap.memory ? (
              <>
                <MetricRow
                  label="Heap used"
                  value={`${round1(snap.memory.usedMB)} MB`}
                  rating={snap.memory.pressureLevel === "low" ? "good" : snap.memory.pressureLevel === "medium" ? "warn" : "bad"}
                />
                <MetricRow
                  label="Heap allocated"
                  value={`${round1(snap.memory.totalMB)} MB`}
                />
                <MetricRow
                  label="Heap limit"
                  value={`${round1(snap.memory.limitMB)} MB`}
                />
                <MetricRow
                  label="Pressure"
                  value={`${((snap.memory.usedMB / snap.memory.limitMB) * 100).toFixed(0)}%`}
                  rating={snap.memory.pressureLevel === "low" ? "good" : snap.memory.pressureLevel === "medium" ? "warn" : "bad"}
                />
              </>
            ) : (
              <div className="px-4 py-6 text-sm text-text-muted text-center">
                Heap metrics are only available in Chromium-based browsers.
              </div>
            )}
          </SectionCard>

          {/* ── Catalog Metrics ── */}
          {snap.catalog && (
            <SectionCard title="Catalog Performance">
              <MetricRow
                label="Total catalog games"
                value={
                  snap.catalog.totalCatalogGames !== null
                    ? snap.catalog.totalCatalogGames.toLocaleString()
                    : "—"
                }
              />
              <MetricRow
                label="Games loaded"
                value={snap.catalog.catalogGamesLoaded.toLocaleString()}
                note={
                  snap.catalog.totalCatalogGames
                    ? `${((snap.catalog.catalogGamesLoaded / snap.catalog.totalCatalogGames) * 100).toFixed(1)}% of total`
                    : undefined
                }
              />
              {snap.catalog.catalogSearchActive && (
                <>
                  <MetricRow
                    label="Search term"
                    value={`"${snap.catalog.catalogSearchTerm}"`}
                  />
                  {snap.catalog.catalogSearchTime !== null && (
                    <MetricRow
                      label="Search time"
                      value={ms(snap.catalog.catalogSearchTime)}
                      rating={ratingForMs(snap.catalog.catalogSearchTime, [200, 500])}
                      note="with PostgreSQL index"
                    />
                  )}
                </>
              )}
              {snap.catalog.catalogLoadTime !== null && (
                <MetricRow
                  label="Initial load time"
                  value={ms(snap.catalog.catalogLoadTime)}
                  rating={ratingForMs(snap.catalog.catalogLoadTime, [500, 1000])}
                  note="50 games per page"
                />
              )}
            </SectionCard>
          )}

          {/* ── Recommendations ── */}
          <Recommendations snap={snap} />
        </>
      )}
    </div>
  )
}

// ── Recommendations engine ────────────────────────────────────────────────────

function Recommendations({ snap }: { snap: PerfSnapshot }) {
  const items: { type: "good" | "warn" | "bad"; text: string }[] = []

  // LCP
  if (snap.vitals.lcp !== null) {
    if (snap.vitals.lcp > 4000)
      items.push({ type: "bad", text: `LCP is ${ms(snap.vitals.lcp)} — consider lazy-loading off-screen images and optimising the largest element in the viewport.` })
    else if (snap.vitals.lcp > 2500)
      items.push({ type: "warn", text: `LCP is ${ms(snap.vitals.lcp)} — above the 2.5 s threshold. Review image sizes and server response time.` })
    else
      items.push({ type: "good", text: `LCP ${ms(snap.vitals.lcp)} is excellent.` })
  }

  // FCP
  if (snap.vitals.fcp !== null && snap.vitals.fcp > 3000)
    items.push({ type: "warn", text: `FCP is ${ms(snap.vitals.fcp)}. First paint is slow — check for render-blocking scripts or large CSS bundles.` })

  // TTFB
  if (snap.vitals.ttfb !== null && snap.vitals.ttfb > 800)
    items.push({ type: "warn", text: `TTFB ${ms(snap.vitals.ttfb)} is above 800 ms. The FastAPI backend may be cold-starting or the container network is adding latency.` })

  // Failed API calls
  const failedCalls = snap.apiCalls.filter((c) => c.failed)
  if (failedCalls.length > 0)
    items.push({ type: "bad", text: `${failedCalls.length} API call(s) failed or timed out: ${failedCalls.map((c) => describeFailure(c.label, c.status)).join(", ")}. ${failureAdvice(failedCalls.map((c) => c.status))}` })

  // Slow API calls - but distinguish between expected slow calls and problematic ones
  const slowCalls = snap.apiCalls.filter((c) => !c.failed && c.duration > 800)
  const expectedSlowEndpoints = ["stats/", "library/", "recommendations/", "catalog/"]
  const unexpectedSlowCalls = slowCalls.filter((c) => 
    !expectedSlowEndpoints.some(ep => c.label.includes(ep))
  )
  
  if (unexpectedSlowCalls.length > 0) {
    items.push({ type: "warn", text: `${unexpectedSlowCalls.length} unexpected slow API call(s): ${unexpectedSlowCalls.map((c) => c.label).join(", ")}. These should be faster - check backend logs.` })
  }
  
  // Only warn about expected slow calls if they're VERY slow (>3s) on first load
  const verySlowExpectedCalls = slowCalls.filter((c) => 
    c.duration > 3000 && expectedSlowEndpoints.some(ep => c.label.includes(ep))
  )
  if (verySlowExpectedCalls.length > 0) {
    items.push({ type: "warn", text: `${verySlowExpectedCalls.length} API call(s) exceeded 3s: ${verySlowExpectedCalls.map((c) => `${c.label} (${ms(c.duration)})`).join(", ")}. First-time stats/library/catalog queries are expected to be slow (1-2s), but >3s suggests a problem.` })
  }

  // Very slow calls (possible background tasks)
  const verySlowCalls = snap.apiCalls.filter((c) => !c.failed && c.duration > 30000)
  if (verySlowCalls.length > 0)
    items.push({ type: "bad", text: `${verySlowCalls.length} API call(s) took over 30 seconds: ${verySlowCalls.map((c) => `${c.label} (${ms(c.duration)})`).join(", ")}. Backend may be blocked by long-running tasks (check Celery).` })

  // All fast (or acceptably slow)
  if (snap.apiCalls.length > 0 && unexpectedSlowCalls.length === 0 && verySlowExpectedCalls.length === 0 && failedCalls.length === 0) {
    if (slowCalls.length === 0) {
      items.push({ type: "good", text: `All ${snap.apiCalls.length} API calls completed under 800 ms — excellent!` })
    } else {
      items.push({ type: "good", text: `All API calls completed successfully. ${slowCalls.length} expected slow call(s) (stats/library/catalog aggregations) took 1-2s on first load, which is normal.` })
    }
  }

  // DOM nodes
  if (snap.domNodeCount > 3000)
    items.push({ type: "bad", text: `${snap.domNodeCount.toLocaleString()} DOM nodes is high. Verify the virtual list is active — it should keep visible nodes under ~500 even with thousands of games.` })
  else if (snap.totalGames > 100)
    items.push({ type: "good", text: `Virtual scrolling is keeping DOM nodes low (${snap.domNodeCount.toLocaleString()} for ${snap.totalGames} games).` })

  // CLS
  if (snap.vitals.cls !== null && snap.vitals.cls > 0.1)
    items.push({ type: "warn", text: `CLS score ${round1(snap.vitals.cls)} indicates layout shifts. Ensure images have explicit width/height to avoid reflows.` })

  // Memory pressure
  if (snap.memory?.pressureLevel === "high")
    items.push({ type: "bad", text: `JS heap is at high pressure (${round1(snap.memory.usedMB)} / ${round1(snap.memory.limitMB)} MB). Check for event listener leaks or large in-memory data structures.` })

  if (items.length === 0)
    items.push({ type: "good", text: "No performance issues detected." })

  const icon = { good: <CheckCircle className="h-4 w-4 text-green-400 shrink-0 mt-0.5" />, warn: <AlertTriangle className="h-4 w-4 text-warning-400 shrink-0 mt-0.5" />, bad: <XCircle className="h-4 w-4 text-danger-400 shrink-0 mt-0.5" /> }

  return (
    <SectionCard title="Recommendations">
      <div className="divide-y divide-bg-border">
        {items.map((item, i) => (
          <div key={i} className="flex items-start gap-3 px-4 py-3">
            {icon[item.type]}
            <p className="text-sm text-text-secondary leading-relaxed">{item.text}</p>
          </div>
        ))}
      </div>
    </SectionCard>
  )
}
