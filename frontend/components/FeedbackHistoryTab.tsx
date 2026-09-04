"use client"

import { useState, useEffect, useMemo, useCallback } from "react"
import Image from "next/image"
import { ThumbsUp, ThumbsDown, X, AlertCircle, Star, Quote } from "lucide-react"
import { getFeedbackHistory, removeFeedback, getFeedbackStats, getRatingsSummary, getRatedReviewedGames } from "@/lib/api"
import type { RecommendationFeedback, FeedbackStats, RatingsSummary, RatedReviewedGameEntry } from "@/types"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { EmptyState } from "@/components/ui/empty-state"
import { SectionHeader } from "@/components/ui/section-header"
import { Card } from "@/components/ui/card"
import { Progress } from "@/components/ui/progress"
import { StatCard } from "@/components/StatCard"
import { coverThumbSrcs } from "@/lib/utils"
import { useCoverImageCascade } from "@/lib/hooks/useCoverImageCascade"
import { toast } from "sonner"


/**
 * One feedback card's cover — a reserved aspect-3/4 box (matches Catalog/
 * Library's GameCard, and every other card's portrait slot post-refactor)
 * with a placeholder shown when there's no image, so the like/dislike
 * badge (rendered inside this same box, not the outer card) never has
 * nothing to sit on top of. A real, confirmed-live bug before this: the
 * badge was positioned relative to the *card*, and the image only
 * rendered conditionally on header_image existing — for any feedback row
 * whose game lacked one, the badge landed directly on the title text
 * instead ("🔵👍rizon Zero Dawn"). Also switches from raw header_image to
 * the same portrait-cover-first priority chain every other card in the
 * app uses (Steam's cover → igdb_cover_url → a usable igdb_artwork_url →
 * header_image) — this was the one remaining card still reading
 * header_image alone.
 */
function FeedbackCardCover({ fb }: { fb: RecommendationFeedback }) {
  const { src, onError } = useCoverImageCascade(coverThumbSrcs(fb.game?.steam_appid, fb.game))

  return (
    <div className="relative aspect-3/4 w-full overflow-hidden bg-bg-elevated">
      {src ? (
        <Image
          key={src}
          src={src}
          alt={fb.game?.name || `Game ${fb.game_id}`}
          fill
          sizes="(max-width: 768px) 50vw, (max-width: 1280px) 25vw, 20vw"
          className="object-cover"
          unoptimized
          onError={onError}
        />
      ) : (
        <div className="absolute inset-0 flex items-center justify-center text-2xl">🎮</div>
      )}

      {/* Feedback type badge — inside the image box, never over the text below it. */}
      <div
        className={`absolute top-1 left-1 z-10 p-1 rounded ${fb.feedback_type === "like" ? "bg-purple-500/90" : "bg-danger-500/90"}`}
        role="img"
        aria-label={fb.feedback_type === "like" ? "Liked" : "Disliked"}
      >
        {fb.feedback_type === "like" ? (
          <ThumbsUp className="w-3 h-3 text-white" aria-hidden="true" />
        ) : (
          <ThumbsDown className="w-3 h-3 text-white" aria-hidden="true" />
        )}
      </div>
    </div>
  )
}

/**
 * What actually drove your like/dislike verdicts — genres, themes,
 * developers. Deliberately excludes game length: liking a recommendation
 * is about fit, not duration. Independent of the All/Likes/Dislikes
 * filter above it — always reflects the full history.
 */
function FeedbackBreakdown({ stats }: { stats: FeedbackStats }) {
  const hasAny = stats.total_likes > 0 || stats.total_dislikes > 0
  if (!hasAny) return null

  return (
    <div className="mt-8 space-y-6">
      <h3 className="text-sm font-semibold text-text-primary">What Your Feedback Shows</h3>

      {(stats.liked_genres?.length ?? 0) > 0 && (
        <Card>
          <h4 className="mb-3 flex items-center gap-2 text-sm font-semibold text-text-primary">
            <ThumbsUp className="h-4 w-4 text-purple-400" />
            Genres You Like
          </h4>
          <div className="space-y-3">
            {(stats.liked_genres ?? []).slice(0, 8).map(({ genre, count }) => (
              <div key={genre} className="flex items-center gap-3">
                <div className="flex-1">
                  <div className="mb-1 flex justify-between">
                    <span className="text-sm text-text-primary">{genre}</span>
                    <span className="text-xs text-text-secondary">{count} {count === 1 ? "game" : "games"}</span>
                  </div>
                  <Progress value={(count / stats.total_likes) * 100} size="lg" color="purple" aria-label={`${genre}: ${count} liked`} />
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      {(stats.disliked_genres?.length ?? 0) > 0 && (
        <Card>
          <h4 className="mb-3 flex items-center gap-2 text-sm font-semibold text-text-primary">
            <ThumbsDown className="h-4 w-4 text-danger-400" />
            Genres You Dislike
          </h4>
          <div className="space-y-3">
            {(stats.disliked_genres ?? []).slice(0, 8).map(({ genre, count }) => (
              <div key={genre} className="flex items-center gap-3">
                <div className="flex-1">
                  <div className="mb-1 flex justify-between">
                    <span className="text-sm text-text-primary">{genre}</span>
                    <span className="text-xs text-text-secondary">{count} {count === 1 ? "game" : "games"}</span>
                  </div>
                  <Progress value={(count / stats.total_dislikes) * 100} size="lg" color="danger" aria-label={`${genre}: ${count} disliked`} />
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      {(stats.liked_themes?.length ?? 0) > 0 && (
        <Card>
          <h4 className="mb-3 flex items-center gap-2 text-sm font-semibold text-text-primary">
            <ThumbsUp className="h-4 w-4 text-purple-400" />
            Themes You Like
          </h4>
          <div className="space-y-3">
            {(stats.liked_themes ?? []).slice(0, 8).map(({ theme, count }) => (
              <div key={theme} className="flex items-center gap-3">
                <div className="flex-1">
                  <div className="mb-1 flex justify-between">
                    <span className="text-sm text-text-primary">{theme}</span>
                    <span className="text-xs text-text-secondary">{count} {count === 1 ? "game" : "games"}</span>
                  </div>
                  <Progress value={(count / stats.total_likes) * 100} size="lg" color="info" aria-label={`${theme}: ${count} liked`} />
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      {(stats.disliked_themes?.length ?? 0) > 0 && (
        <Card>
          <h4 className="mb-3 flex items-center gap-2 text-sm font-semibold text-text-primary">
            <ThumbsDown className="h-4 w-4 text-danger-400" />
            Themes You Dislike
          </h4>
          <div className="space-y-3">
            {(stats.disliked_themes ?? []).slice(0, 8).map(({ theme, count }) => (
              <div key={theme} className="flex items-center gap-3">
                <div className="flex-1">
                  <div className="mb-1 flex justify-between">
                    <span className="text-sm text-text-primary">{theme}</span>
                    <span className="text-xs text-text-secondary">{count} {count === 1 ? "game" : "games"}</span>
                  </div>
                  <Progress value={(count / stats.total_dislikes) * 100} size="lg" color="danger" aria-label={`${theme}: ${count} disliked`} />
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      {(stats.liked_developers?.length ?? 0) > 0 && (
        <Card>
          <h4 className="mb-3 flex items-center gap-2 text-sm font-semibold text-text-primary">
            <ThumbsUp className="h-4 w-4 text-purple-400" />
            Developers You Like
          </h4>
          <div className="flex flex-wrap gap-2">
            {(stats.liked_developers ?? []).slice(0, 12).map(({ developer, count }) => (
              <div key={developer} className="rounded-full border border-purple-500/30 bg-purple-500/20 px-3 py-1.5 text-sm">
                <span className="text-text-primary">{developer}</span>
                <span className="ml-1.5 text-text-secondary">×{count}</span>
              </div>
            ))}
          </div>
        </Card>
      )}

      {(stats.disliked_developers?.length ?? 0) > 0 && (
        <Card>
          <h4 className="mb-3 flex items-center gap-2 text-sm font-semibold text-text-primary">
            <ThumbsDown className="h-4 w-4 text-danger-400" />
            Developers You Dislike
          </h4>
          <div className="flex flex-wrap gap-2">
            {(stats.disliked_developers ?? []).slice(0, 12).map(({ developer, count }) => (
              <div key={developer} className="rounded-full border border-danger-500/30 bg-danger-500/20 px-3 py-1.5 text-sm">
                <span className="text-text-primary">{developer}</span>
                <span className="ml-1.5 text-text-secondary">×{count}</span>
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  )
}

/**
 * One rated/reviewed game's cover — mirrors FeedbackCardCover's reserved
 * box exactly, badge swapped for a rating pill (amber, matching GameCard's
 * own personal-rating badge convention) instead of a like/dislike thumb.
 * No badge at all when there's no numeric rating (a review-only entry).
 */
function RatedGameCover({ entry }: { entry: RatedReviewedGameEntry }) {
  const { src, onError } = useCoverImageCascade(coverThumbSrcs(entry.steam_appid, entry))

  return (
    <div className="relative aspect-3/4 w-full overflow-hidden bg-bg-elevated">
      {src ? (
        <Image
          key={src}
          src={src}
          alt={entry.name}
          fill
          sizes="(max-width: 768px) 50vw, (max-width: 1280px) 25vw, 20vw"
          className="object-cover"
          unoptimized
          onError={onError}
        />
      ) : (
        <div className="absolute inset-0 flex items-center justify-center text-2xl">🎮</div>
      )}

      {entry.personal_rating != null && (
        <div className="absolute top-1 left-1 z-10 flex items-center gap-1 rounded bg-black/70 px-1.5 py-0.5 text-xs font-medium text-warning-400">
          <Star className="h-3 w-3 fill-warning-400" aria-hidden="true" />
          {entry.personal_rating}/10
        </div>
      )}
    </div>
  )
}

function LikesDislikesSection() {
  const [allFeedbacks, setAllFeedbacks] = useState<RecommendationFeedback[]>([])
  const [feedbackStats, setFeedbackStats] = useState<FeedbackStats | null>(null)
  const [filter, setFilter] = useState<"all" | "like" | "dislike">("all")
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)

  // Both calls describe the same "Likes & Dislikes" section, so they share
  // one loading/error gate rather than two near-identical skeleton states.
  const loadFeedback = useCallback(async () => {
    setLoading(true)
    setError(false)
    try {
      const [history, stats] = await Promise.all([getFeedbackHistory(), getFeedbackStats()])
      setAllFeedbacks(history)
      setFeedbackStats(stats)
    } catch (err) {
      console.error("Failed to load feedback:", err)
      toast.error("Failed to load feedback history")
      setError(true)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadFeedback()
  }, [loadFeedback])

  // Filter feedbacks in memory (much faster than API calls)
  const filteredFeedbacks = useMemo(() => {
    if (filter === "all") return allFeedbacks
    return allFeedbacks.filter(fb => fb.feedback_type === filter)
  }, [allFeedbacks, filter])

  // Count by type for button labels
  const counts = useMemo(() => {
    const likes = allFeedbacks.filter(fb => fb.feedback_type === "like").length
    const dislikes = allFeedbacks.filter(fb => fb.feedback_type === "dislike").length
    return { all: allFeedbacks.length, likes, dislikes }
  }, [allFeedbacks])

  const handleRemove = useCallback(async (gameId: number) => {
    try {
      await removeFeedback(gameId)
      setAllFeedbacks(prev => prev.filter(fb => fb.game_id !== gameId))
      toast.success("Feedback removed")
    } catch (err) {
      console.error("Failed to remove feedback:", err)
      toast.error("Failed to remove feedback")
    }
  }, [])

  if (loading) {
    return (
      <section>
        <SectionHeader icon={ThumbsUp} title="Likes & Dislikes" />
        <div className="space-y-6">
          <div className="flex gap-2 justify-end">
            <Skeleton className="h-9 w-20" />
            <Skeleton className="h-9 w-20" />
            <Skeleton className="h-9 w-24" />
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {[...Array(6)].map((_, i) => (
              <Skeleton key={i} className="h-64 w-full" />
            ))}
          </div>
        </div>
      </section>
    )
  }

  // A genuine fetch failure is not the same thing as "you have no feedback
  // yet" — the old code fell through to the friendly empty copy either way,
  // which reads as "go like some games" when the real problem is the
  // request never succeeded.
  if (error) {
    return (
      <section>
        <SectionHeader icon={ThumbsUp} title="Likes & Dislikes" />
        <EmptyState
          icon={AlertCircle}
          title="Couldn't load your feedback history"
          description="Something went wrong fetching this. Try again — if the problem persists, the service may be restarting."
          action={<Button onClick={loadFeedback} variant="secondary" size="sm">Try again</Button>}
        />
      </section>
    )
  }

  return (
    <section>
      <SectionHeader icon={ThumbsUp} title="Likes & Dislikes" />
      <p className="mb-4 text-sm text-text-muted">
        Your feedback on AI recommendations — the genres, themes, and
        developers below are what actually drove each verdict, not how
        long a game is.
      </p>

      {filteredFeedbacks.length === 0 ? (
        <EmptyState
          icon={ThumbsUp}
          title={filter === "all" ? "No feedback yet" : filter === "like" ? "No likes yet" : "No dislikes yet"}
          description={
            filter === "all"
              ? "Like or dislike recommendations to help us learn your taste."
              : filter === "like"
                ? "Click the thumbs up button on recommendations you're interested in."
                : "Click the thumbs down button on recommendations you're not interested in."
          }
          action={
            <>
              <Button
                variant={filter === "all" ? "default" : "outline"}
                onClick={() => setFilter("all")}
                size="sm"
              >
                All
              </Button>
              <Button
                variant={filter === "like" ? "default" : "outline"}
                onClick={() => setFilter("like")}
                size="sm"
              >
                Likes
              </Button>
              <Button
                variant={filter === "dislike" ? "default" : "outline"}
                onClick={() => setFilter("dislike")}
                size="sm"
              >
                Dislikes
              </Button>
            </>
          }
        />
      ) : (
        <>
          <div className="flex gap-2 justify-end mb-4">
            <Button
              variant={filter === "all" ? "default" : "outline"}
              onClick={() => setFilter("all")}
              size="sm"
            >
              All ({counts.all})
            </Button>
            <Button
              variant={filter === "like" ? "default" : "outline"}
              onClick={() => setFilter("like")}
              size="sm"
            >
              Likes ({counts.likes})
            </Button>
            <Button
              variant={filter === "dislike" ? "default" : "outline"}
              onClick={() => setFilter("dislike")}
              size="sm"
            >
              Dislikes ({counts.dislikes})
            </Button>
          </div>

          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-3">
            {filteredFeedbacks.map(fb => (
              <div
                key={fb.id}
                className="bg-bg-elevated border border-bg-border rounded-lg overflow-hidden relative group hover:border-purple-500/50 transition-all"
              >
                <button
                  onClick={() => handleRemove(fb.game_id)}
                  className="absolute top-1 right-1 z-10 opacity-0 group-hover:opacity-100 transition-opacity p-1 bg-bg-base/90 hover:bg-bg-elevated rounded"
                  title="Remove feedback"
                >
                  <X className="w-3 h-3 text-text-secondary hover:text-text-primary" />
                </button>

                <FeedbackCardCover fb={fb} />

                <div className="p-2">
                  <h3 className="font-medium text-sm text-text-primary truncate mb-1">
                    {fb.game?.name || `Game ${fb.game_id}`}
                  </h3>
                  <p className="text-xs text-text-secondary mb-2">
                    {new Date(fb.created_at).toLocaleDateString("en-US", {
                      month: "short",
                      day: "numeric",
                    })}
                  </p>
                  {fb.game?.genres && fb.game.genres.length > 0 && (
                    <div className="flex flex-wrap gap-1">
                      {fb.game.genres.slice(0, 2).map((genre: string) => (
                        <span
                          key={genre}
                          className="text-xs px-1.5 py-0.5 bg-bg-base rounded text-text-secondary"
                        >
                          {genre}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        </>
      )}

      {feedbackStats && <FeedbackBreakdown stats={feedbackStats} />}
    </section>
  )
}

function RatingsReviewsSection() {
  const [summary, setSummary] = useState<RatingsSummary | null>(null)
  const [games, setGames] = useState<RatedReviewedGameEntry[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError(false)
    try {
      const [summaryData, gamesData] = await Promise.all([getRatingsSummary(), getRatedReviewedGames()])
      setSummary(summaryData)
      setGames(gamesData)
    } catch (err) {
      console.error("Failed to load ratings & reviews:", err)
      toast.error("Failed to load ratings & reviews")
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
      <section>
        <SectionHeader icon={Star} title="Ratings & Reviews" />
        <div className="space-y-6">
          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
            <Skeleton className="h-24 rounded-xl" />
            <Skeleton className="h-24 rounded-xl" />
            <Skeleton className="h-24 rounded-xl" />
          </div>
          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-3">
            {[...Array(5)].map((_, i) => (
              <Skeleton key={i} className="h-64 w-full" />
            ))}
          </div>
        </div>
      </section>
    )
  }

  if (error) {
    return (
      <section>
        <SectionHeader icon={Star} title="Ratings & Reviews" />
        <EmptyState
          icon={AlertCircle}
          title="Couldn't load your ratings & reviews"
          description="Something went wrong fetching this. Try again — if the problem persists, the service may be restarting."
          action={<Button onClick={load} variant="secondary" size="sm">Try again</Button>}
        />
      </section>
    )
  }

  const isEmpty = games.length === 0

  return (
    <section>
      <SectionHeader icon={Star} title="Ratings & Reviews" />
      <p className="mb-4 text-sm text-text-muted">
        Your own assessment of games you&apos;ve played — separate from
        whether a recommendation was a good match.
      </p>

      {isEmpty ? (
        <EmptyState
          icon={Star}
          title="No ratings or reviews yet"
          description="Rate a game or write a review from its detail page to see it here."
        />
      ) : (
        <div className="space-y-6">
          {summary && (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
              <StatCard
                icon={Star}
                label="Games Rated"
                value={summary.rated_count}
                sub={summary.avg_rating !== null ? `avg ${summary.avg_rating.toFixed(1)}/10` : undefined}
                color="warning"
              />
              <StatCard icon={Quote} label="Reviews Written" value={summary.reviews_written} color="purple" />
              <StatCard
                icon={ThumbsUp}
                label="Would Recommend"
                value={summary.reviews_written > 0 ? `${summary.would_recommend_count}/${summary.reviews_written}` : "—"}
                sub={summary.would_not_recommend_count > 0 ? `${summary.would_not_recommend_count} would not` : undefined}
                color="green"
              />
            </div>
          )}

          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-3">
            {games.map((entry) => (
              <div
                key={entry.game_id}
                className="bg-bg-elevated border border-bg-border rounded-lg overflow-hidden"
              >
                <RatedGameCover entry={entry} />
                <div className="p-2">
                  <h3 className="font-medium text-sm text-text-primary truncate mb-1">{entry.name}</h3>
                  {entry.review_text && (
                    <p className="text-xs text-text-secondary line-clamp-2 mb-1">{entry.review_text}</p>
                  )}
                  {entry.would_recommend != null && (
                    <span
                      className={`text-xs px-1.5 py-0.5 rounded ${entry.would_recommend ? "bg-green-500/20 text-green-400" : "bg-danger-500/20 text-danger-400"}`}
                    >
                      {entry.would_recommend ? "Would recommend" : "Would not recommend"}
                    </span>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </section>
  )
}

export default function FeedbackHistoryTab() {
  return (
    <div className="space-y-10">
      <LikesDislikesSection />
      <RatingsReviewsSection />
    </div>
  )
}
