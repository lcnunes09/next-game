"use client"

import { useState, useEffect } from "react"
import { getFeedbackStats, type FeedbackStats } from "@/lib/api"
import { ThumbsUp, ThumbsDown, Clock } from "lucide-react"

interface LearnedPreferencesTabProps {
  steamId: string
}

export default function LearnedPreferencesTab({ steamId }: LearnedPreferencesTabProps) {
  const [stats, setStats] = useState<FeedbackStats | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    const loadStats = async () => {
      setLoading(true)
      try {
        const data = await getFeedbackStats(steamId)
        setStats(data)
      } catch (err) {
        console.error("Failed to load feedback stats:", err)
      } finally {
        setLoading(false)
      }
    }
    loadStats()
  }, [steamId])

  if (loading) {
    return <div className="text-center text-text-secondary py-8">Loading preferences...</div>
  }

  if (!stats || (stats.total_likes === 0 && stats.total_dislikes === 0)) {
    return (
      <div className="text-center py-12">
        <p className="text-text-secondary mb-4">
          No feedback data yet. Like or dislike recommendations to help us learn your preferences.
        </p>
        <p className="text-xs text-text-muted">
          The more feedback you give, the better we can understand what you&apos;re looking for.
        </p>
      </div>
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
          <ThumbsDown className="w-8 h-8 text-red-400 mx-auto mb-2" />
          <div className="text-3xl font-bold text-text-primary">{stats.total_dislikes}</div>
          <div className="text-sm text-text-secondary">Games Disliked</div>
        </div>
        {stats.avg_liked_length && (
          <div className="bg-bg-elevated border border-bg-border rounded-lg p-6 text-center">
            <Clock className="w-8 h-8 text-amber-400 mx-auto mb-2" />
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
                  <div className="h-2 bg-bg-base rounded-full overflow-hidden">
                    <div
                      className="h-full bg-purple-500"
                      style={{ width: `${(count / stats.total_likes) * 100}%` }}
                    />
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {(stats.disliked_genres?.length ?? 0) > 0 && (
        <div className="bg-bg-elevated border border-bg-border rounded-lg p-6">
          <h3 className="text-lg font-semibold text-text-primary mb-4 flex items-center gap-2">
            <ThumbsDown className="w-5 h-5 text-red-400" />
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
                  <div className="h-2 bg-bg-base rounded-full overflow-hidden">
                    <div
                      className="h-full bg-red-500"
                      style={{ width: `${(count / stats.total_dislikes) * 100}%` }}
                    />
                  </div>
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
            <ThumbsDown className="w-5 h-5 text-red-400" />
            Developers You Dislike
          </h3>
          <div className="flex flex-wrap gap-2">
            {(stats.disliked_developers ?? []).slice(0, 12).map(({ developer, count }) => (
              <div
                key={developer}
                className="px-3 py-1.5 bg-red-500/20 border border-red-500/30 rounded-full text-sm"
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
