"use client"

import { useState, useEffect } from "react"
import { Sparkles, RefreshCw, MessageSquare } from "lucide-react"
import { NavBar } from "@/components/NavBar"
import { RecommendationCard } from "@/components/RecommendationCard"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import type { Recommendation } from "@/types"
import { getRecommendations, refreshRecommendations, moodSearch } from "@/lib/api"

export default function RecommendationsPage() {
  const [session, setSession] = useState<{ steamId: string; name: string; avatar: string } | null>(null)
  const [steamId, setSteamId] = useState("")
  const [recs, setRecs] = useState<Recommendation[]>([])
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [moodQuery, setMoodQuery] = useState("")
  const [moodResult, setMoodResult] = useState("")
  const [moodLoading, setMoodLoading] = useState(false)

  useEffect(() => {
    fetch("/api/session")
      .then((r) => r.json())
      .then((s) => {
        if (s?.steamId) {
          setSession(s)
          setSteamId(s.steamId)
        }
      })
  }, [])

  useEffect(() => {
    if (!steamId) return
    setLoading(true)
    getRecommendations(steamId, 20)
      .then(setRecs)
      .catch(() => setRecs([]))
      .finally(() => setLoading(false))
  }, [steamId])

  async function handleRefresh() {
    if (!steamId) return
    setRefreshing(true)
    try {
      await refreshRecommendations(steamId)
      await new Promise((r) => setTimeout(r, 2000))
      const fresh = await getRecommendations(steamId, 20)
      setRecs(fresh)
    } finally {
      setRefreshing(false)
    }
  }

  async function handleMoodSearch() {
    if (!steamId || !moodQuery.trim()) return
    setMoodLoading(true)
    setMoodResult("")
    try {
      const { response } = await moodSearch(steamId, moodQuery)
      setMoodResult(response)
    } catch {
      setMoodResult("Sorry, couldn't process that request. Is the AI server running?")
    } finally {
      setMoodLoading(false)
    }
  }

  return (
    <>
      {session && <NavBar session={session} />}

      <main className="mx-auto max-w-4xl px-4 md:px-6 py-6 space-y-6">
        {/* Header */}
        <div className="flex items-start justify-between">
          <div>
            <h1 className="font-orbitron text-2xl font-bold text-text-primary">
              <span className="gaming-gradient">For You</span>
            </h1>
            <p className="text-sm text-text-muted mt-0.5">
              Personalised picks based on your playtime & taste
            </p>
          </div>
          <Button
            onClick={handleRefresh}
            disabled={refreshing}
            variant="secondary"
            size="sm"
            className="gap-2"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
            Refresh
          </Button>
        </div>

        {/* Mood search box */}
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
            >
              {moodLoading ? (
                <span className="h-3.5 w-3.5 rounded-full border-2 border-purple-400 border-t-transparent animate-spin" />
              ) : (
                <Sparkles className="h-3.5 w-3.5" />
              )}
            </Button>
          </div>

          {moodResult && (
            <div className="mt-3 rounded-lg bg-bg-elevated p-3 text-sm text-text-secondary whitespace-pre-line leading-relaxed">
              {moodResult}
            </div>
          )}
        </div>

        {/* Recommendations list */}
        {loading ? (
          <div className="space-y-3">
            {[...Array(6)].map((_, i) => (
              <Skeleton key={i} className="h-32 rounded-xl" />
            ))}
          </div>
        ) : recs.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-20 text-center">
            <Sparkles className="h-12 w-12 text-purple-500/40 mb-4" />
            <h3 className="font-orbitron text-lg text-text-primary mb-2">No recommendations yet</h3>
            <p className="text-text-muted text-sm max-w-sm mb-4">
              Sync your Steam library and click Refresh to generate personalised picks.
            </p>
            <Button onClick={handleRefresh} disabled={refreshing}>
              Generate Recommendations
            </Button>
          </div>
        ) : (
          <div className="space-y-3">
            {recs.map((rec, i) => (
              <RecommendationCard key={rec.id} rec={rec} steamId={steamId} index={i} />
            ))}
          </div>
        )}
      </main>
    </>
  )
}
