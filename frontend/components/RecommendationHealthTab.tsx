"use client"

import { useState, useEffect, useCallback } from "react"
import { Sparkles } from "lucide-react"
import { getRecommendationQualityStats } from "@/lib/api"
import { RecommendationHealth } from "@/components/RecommendationHealth"
import { EmptyState } from "@/components/ui/empty-state"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import type { RecommendationQualityStats } from "@/types"

export default function RecommendationHealthTab() {
  const [stats, setStats] = useState<RecommendationQualityStats | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError(false)
    try {
      const data = await getRecommendationQualityStats()
      setStats(data)
    } catch (err) {
      console.error("Failed to load recommendation quality stats:", err)
      setError(true)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  if (loading) {
    return (
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        {[...Array(3)].map((_, i) => <Skeleton key={i} className="h-32 rounded-xl" />)}
      </div>
    )
  }

  if (error) {
    return (
      <EmptyState
        icon={Sparkles}
        title="Couldn't load recommendation health"
        description="Something went wrong fetching these numbers."
        action={
          <Button variant="outline" size="sm" onClick={load}>
            Try again
          </Button>
        }
      />
    )
  }

  // Every section can independently report no_data (a fresh account with
  // zero retrains/batches/explanations yet) — that's not a fetch failure,
  // so it gets its own honest empty state instead of an all-dash grid.
  const hasNoData =
    stats != null &&
    stats.ranker.status !== "evaluated" &&
    stats.comparisons.status !== "evaluated" &&
    stats.explanations.status !== "evaluated"

  if (!stats || hasNoData) {
    return (
      <EmptyState
        icon={Sparkles}
        title="Not enough data yet"
        description="Recommendation health builds up as the ranker retrains, batches are generated, and explanations are viewed. Check back after using NextGame a bit more."
      />
    )
  }

  return <RecommendationHealth stats={stats} />
}
