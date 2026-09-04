"use client"

import { useState, useEffect, useCallback } from "react"
import { getFeedbackStats, type FeedbackStats } from "@/lib/api"
import { Progress } from "@/components/ui/progress"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { EmptyState } from "@/components/ui/empty-state"
import { ThumbsUp, ThumbsDown, Clock, AlertCircle } from "lucide-react"
import { toast } from "sonner"


export default function LearnedPreferencesTab() {
  const [stats, setStats] = useState<FeedbackStats | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)

  const loadStats = useCallback(async () => {
    setLoading(true)
    setError(false)
    try {
      const data = await getFeedbackStats()
      setStats(data)
    } catch (err) {
      console.error("Failed to load feedback stats:", err)
      toast.error("Failed to load your learned preferences")
      setError(true)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadStats()
  }, [loadStats])

  if (loading) {
    return (
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        {[...Array(3)].map((_, i) => <Skeleton key={i} className="h-28 rounded-lg" />)}
      </div>
    )
  }

  // A genuine fetch failure is not the same thing as "you have no feedback
  // yet" — falling through to the friendly empty copy either way used to
  // hide real errors entirely (this catch only ever logged to the console).
  if (error) {
    return (
      <EmptyState
        icon={AlertCircle}
        title="Couldn't load your learned preferences"
        description="Something went wrong fetching this. Try again — if the problem persists, the service may be restarting."
        action={<Button onClick={loadStats} variant="secondary" size="sm">Try again</Button>}
      />
    )
  }

  if (!stats || (stats.total_likes === 0 && stats.total_dislikes === 0)) {
    return (
      <EmptyState
        icon={ThumbsUp}
        title="No feedback data yet"
        description="Like or dislike recommendations to help us learn your preferences. The more feedback you give, the better we can understand what you're looking for."
      />
    )
  }

  return (
    <div className="space-y-8">
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <div className="bg-bg-elevated border border-bg-border rounded-lg p-6 text-center">
          <ThumbsUp className="w-8 h-8 text-purple-400 mx-auto mb-2" />
          <div className="text-3xl font-bold text-text-primary">{stats.total_likes}</div>
          <div className="text-sm text-text-secondary">Games Liked</div>
        </div>
        <div className="bg-bg-elevated border border-bg-border rounded-lg p-6 text-center">
          <ThumbsDown className="w-8 h-8 text-danger-400 mx-auto mb-2" />
          <div className="text-3xl font-bold text-text-primary">{stats.total_dislikes}</div>
          <div className="text-sm text-text-secondary">Games Disliked</div>
        </div>
        {stats.avg_liked_length && (
          <div className="bg-bg-elevated border border-bg-border rounded-lg p-6 text-center">
            <Clock className="w-8 h-8 text-warning-400 mx-auto mb-2" />
            <div className="text-3xl font-bold text-text-primary">{stats.avg_liked_length.toFixed(1)}h</div>
            <div className="text-sm text-text-secondary">Avg. Liked Length</div>
          </div>
        )}
      </div>

      {(stats.liked_genres?.length ?? 0) > 0 && (
        <div className="bg-bg-elevated border border-bg-border rounded-lg p-6">
          <h3 className="text-lg font-semibold text-text-primary mb-4 flex items-center gap-2">
            <ThumbsUp className="w-5 h-5 text-purple-400" />
            Genres You Like
          </h3>
          <div className="space-y-3">
            {(stats.liked_genres ?? []).slice(0, 8).map(({ genre, count }) => (
              <div key={genre} className="flex items-center gap-3">
                <div className="flex-1">
                  <div className="flex justify-between mb-1">
                    <span className="text-sm text-text-primary">{genre}</span>
                    <span className="text-xs text-text-secondary">{count} {count === 1 ? "game" : "games"}</span>
                  </div>
                  <Progress value={(count / stats.total_likes) * 100} size="lg" color="purple" aria-label={`${genre}: ${count} liked`} />
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {(stats.disliked_genres?.length ?? 0) > 0 && (
        <div className="bg-bg-elevated border border-bg-border rounded-lg p-6">
          <h3 className="text-lg font-semibold text-text-primary mb-4 flex items-center gap-2">
            <ThumbsDown className="w-5 h-5 text-danger-400" />
            Genres You Dislike
          </h3>
          <div className="space-y-3">
            {(stats.disliked_genres ?? []).slice(0, 8).map(({ genre, count }) => (
              <div key={genre} className="flex items-center gap-3">
                <div className="flex-1">
                  <div className="flex justify-between mb-1">
                    <span className="text-sm text-text-primary">{genre}</span>
                    <span className="text-xs text-text-secondary">{count} {count === 1 ? "game" : "games"}</span>
                  </div>
                  <Progress value={(count / stats.total_dislikes) * 100} size="lg" color="danger" aria-label={`${genre}: ${count} disliked`} />
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {(stats.liked_developers?.length ?? 0) > 0 && (
        <div className="bg-bg-elevated border border-bg-border rounded-lg p-6">
          <h3 className="text-lg font-semibold text-text-primary mb-4 flex items-center gap-2">
            <ThumbsUp className="w-5 h-5 text-purple-400" />
            Developers You Like
          </h3>
          <div className="flex flex-wrap gap-2">
            {(stats.liked_developers ?? []).slice(0, 12).map(({ developer, count }) => (
              <div
                key={developer}
                className="px-3 py-1.5 bg-purple-500/20 border border-purple-500/30 rounded-full text-sm"
              >
                <span className="text-text-primary">{developer}</span>
                <span className="text-text-secondary ml-1.5">×{count}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {(stats.disliked_developers?.length ?? 0) > 0 && (
        <div className="bg-bg-elevated border border-bg-border rounded-lg p-6">
          <h3 className="text-lg font-semibold text-text-primary mb-4 flex items-center gap-2">
            <ThumbsDown className="w-5 h-5 text-danger-400" />
            Developers You Dislike
          </h3>
          <div className="flex flex-wrap gap-2">
            {(stats.disliked_developers ?? []).slice(0, 12).map(({ developer, count }) => (
              <div
                key={developer}
                className="px-3 py-1.5 bg-danger-500/20 border border-danger-500/30 rounded-full text-sm"
              >
                <span className="text-text-primary">{developer}</span>
                <span className="text-text-secondary ml-1.5">×{count}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
