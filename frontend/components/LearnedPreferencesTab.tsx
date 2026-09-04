"use client"

import { useState, useEffect, useCallback } from "react"
import Link from "next/link"
import { getTasteProfile } from "@/lib/api"
import { Progress, type ProgressColor } from "@/components/ui/progress"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { EmptyState } from "@/components/ui/empty-state"
import { SectionHeader } from "@/components/ui/section-header"
import { Card } from "@/components/ui/card"
import { StatCard } from "@/components/StatCard"
import { InfoTooltip } from "@/components/InfoTooltip"
import {
  ThumbsUp, ThumbsDown, Clock, AlertCircle, Gamepad2, Star,
  ClipboardList, Quote,
} from "lucide-react"
import { toast } from "sonner"
import type { TasteProfileRead } from "@/types"

/**
 * One genre/theme bar, sized relative to the section's own top entry (not
 * an absolute percentage) — mirrors Stats page's own ProgressRow visual
 * language for the same "ranked bars" job.
 */
function WeightBar({ name, weight, max, color }: { name: string; weight: number; max: number; color: ProgressColor }) {
  const pct = max > 0 ? Math.min(100, Math.round((weight / max) * 100)) : 0
  return (
    <div className="flex items-center gap-3">
      <span className="w-32 shrink-0 truncate text-sm text-text-secondary sm:w-52" title={name}>{name}</span>
      <Progress value={pct} color={color} size="lg" className="flex-1" aria-label={name} />
    </div>
  )
}

function PlayHistorySection({ data }: { data: TasteProfileRead["play_history"] }) {
  const maxGenreWeight = data.top_genres[0]?.weight ?? 0
  const maxThemeWeight = data.top_themes[0]?.weight ?? 0
  const hasBars = data.top_genres.length > 0 || data.top_themes.length > 0

  return (
    <section>
      <SectionHeader
        icon={Gamepad2}
        title="From Your Play History"
        action={
          <InfoTooltip ariaLabel="How this differs from Stats' Top Genres">
            Different from Stats&apos; Top Genres — this reflects how much you&apos;ve
            played, rated, and finished each genre, not just how many games
            you own in it.
          </InfoTooltip>
        }
      />
      <Card className="space-y-4">
        <p className="text-xs text-text-muted">{data.note}</p>
        {hasBars && (
          <>
            {data.top_genres.length > 0 && (
              <div className="space-y-2">
                <p className="text-xs font-medium uppercase tracking-wide text-text-secondary">Genres</p>
                {data.top_genres.map((g) => (
                  <WeightBar key={g.name} name={g.name} weight={g.weight} max={maxGenreWeight} color="purple" />
                ))}
              </div>
            )}
            {data.top_themes.length > 0 && (
              <div className="space-y-2">
                <p className="text-xs font-medium uppercase tracking-wide text-text-secondary">Themes</p>
                {data.top_themes.map((t) => (
                  <WeightBar key={t.name} name={t.name} weight={t.weight} max={maxThemeWeight} color="info" />
                ))}
              </div>
            )}
          </>
        )}
      </Card>
    </section>
  )
}

function RatingsSection({ data }: { data: TasteProfileRead["ratings"] }) {
  return (
    <section>
      <SectionHeader icon={Star} title="From Your Ratings & Reviews" />
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <StatCard
          icon={Star}
          label="Games Rated"
          value={data.rated_count}
          sub={data.avg_rating !== null ? `avg ${data.avg_rating.toFixed(1)}/10` : undefined}
          color="warning"
        />
        <StatCard icon={Quote} label="Reviews Written" value={data.reviews_written} color="purple" />
        <StatCard
          icon={ThumbsUp}
          label="Would Recommend"
          value={data.reviews_written > 0 ? `${data.would_recommend_count}/${data.reviews_written}` : "—"}
          sub={data.would_not_recommend_count > 0 ? `${data.would_not_recommend_count} would not` : undefined}
          color="green"
        />
      </div>
      {data.rated_count === 0 && data.reviews_written === 0 && (
        <p className="mt-2 text-xs text-text-muted">{data.note}</p>
      )}
    </section>
  )
}

function QuestionnaireSection({ data }: { data: TasteProfileRead["questionnaire"] }) {
  return (
    <section>
      <SectionHeader
        icon={ClipboardList}
        title="From Your Questionnaire"
        action={
          <Link href="/settings?tab=profile" className="text-xs text-purple-400 hover:text-purple-300">
            Edit in Settings
          </Link>
        }
      />
      {data.answers.length === 0 ? (
        <Card><p className="text-sm text-text-muted">{data.note}</p></Card>
      ) : (
        <Card padded={false} className="divide-y divide-bg-border">
          {data.answers.map((a) => (
            <div key={a.question_id} className="p-4">
              <p className="text-sm text-text-primary">{a.question_text}</p>
              <p className="mt-1 text-sm text-text-secondary">{a.answer_display}</p>
              {!a.used_in_matching && (
                <p className="mt-1 text-xs text-text-muted">Not yet factored into recommendations</p>
              )}
            </div>
          ))}
        </Card>
      )}
    </section>
  )
}

function FeedbackSection({ data }: { data: TasteProfileRead["feedback"] }) {
  const hasAny = data.total_likes > 0 || data.total_dislikes > 0
  return (
    <section>
      <SectionHeader icon={ThumbsUp} title="From Your Likes & Dislikes" />
      {!hasAny ? (
        <Card>
          <p className="text-sm text-text-muted">
            No feedback data yet. Like or dislike recommendations to add this signal.
          </p>
        </Card>
      ) : (
        <div className="space-y-6">
          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            <Card className="text-center">
              <ThumbsUp className="mx-auto mb-2 h-6 w-6 text-purple-400" />
              <div className="text-2xl font-bold text-text-primary">{data.total_likes}</div>
              <div className="text-sm text-text-secondary">Games Liked</div>
            </Card>
            <Card className="text-center">
              <ThumbsDown className="mx-auto mb-2 h-6 w-6 text-danger-400" />
              <div className="text-2xl font-bold text-text-primary">{data.total_dislikes}</div>
              <div className="text-sm text-text-secondary">Games Disliked</div>
            </Card>
            {data.avg_liked_length && (
              <Card className="text-center">
                <Clock className="mx-auto mb-2 h-6 w-6 text-warning-400" />
                <div className="text-2xl font-bold text-text-primary">{data.avg_liked_length.toFixed(1)}h</div>
                <div className="text-sm text-text-secondary">Avg. Liked Length</div>
              </Card>
            )}
          </div>

          {(data.liked_genres?.length ?? 0) > 0 && (
            <Card>
              <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-text-primary">
                <ThumbsUp className="h-4 w-4 text-purple-400" />
                Genres You Like
              </h3>
              <div className="space-y-3">
                {(data.liked_genres ?? []).slice(0, 8).map(({ genre, count }) => (
                  <div key={genre} className="flex items-center gap-3">
                    <div className="flex-1">
                      <div className="mb-1 flex justify-between">
                        <span className="text-sm text-text-primary">{genre}</span>
                        <span className="text-xs text-text-secondary">{count} {count === 1 ? "game" : "games"}</span>
                      </div>
                      <Progress value={(count / data.total_likes) * 100} size="lg" color="purple" aria-label={`${genre}: ${count} liked`} />
                    </div>
                  </div>
                ))}
              </div>
            </Card>
          )}

          {(data.disliked_genres?.length ?? 0) > 0 && (
            <Card>
              <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-text-primary">
                <ThumbsDown className="h-4 w-4 text-danger-400" />
                Genres You Dislike
              </h3>
              <div className="space-y-3">
                {(data.disliked_genres ?? []).slice(0, 8).map(({ genre, count }) => (
                  <div key={genre} className="flex items-center gap-3">
                    <div className="flex-1">
                      <div className="mb-1 flex justify-between">
                        <span className="text-sm text-text-primary">{genre}</span>
                        <span className="text-xs text-text-secondary">{count} {count === 1 ? "game" : "games"}</span>
                      </div>
                      <Progress value={(count / data.total_dislikes) * 100} size="lg" color="danger" aria-label={`${genre}: ${count} disliked`} />
                    </div>
                  </div>
                ))}
              </div>
            </Card>
          )}

          {(data.liked_developers?.length ?? 0) > 0 && (
            <Card>
              <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-text-primary">
                <ThumbsUp className="h-4 w-4 text-purple-400" />
                Developers You Like
              </h3>
              <div className="flex flex-wrap gap-2">
                {(data.liked_developers ?? []).slice(0, 12).map(({ developer, count }) => (
                  <div key={developer} className="rounded-full border border-purple-500/30 bg-purple-500/20 px-3 py-1.5 text-sm">
                    <span className="text-text-primary">{developer}</span>
                    <span className="ml-1.5 text-text-secondary">×{count}</span>
                  </div>
                ))}
              </div>
            </Card>
          )}

          {(data.disliked_developers?.length ?? 0) > 0 && (
            <Card>
              <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-text-primary">
                <ThumbsDown className="h-4 w-4 text-danger-400" />
                Developers You Dislike
              </h3>
              <div className="flex flex-wrap gap-2">
                {(data.disliked_developers ?? []).slice(0, 12).map(({ developer, count }) => (
                  <div key={developer} className="rounded-full border border-danger-500/30 bg-danger-500/20 px-3 py-1.5 text-sm">
                    <span className="text-text-primary">{developer}</span>
                    <span className="ml-1.5 text-text-secondary">×{count}</span>
                  </div>
                ))}
              </div>
            </Card>
          )}
        </div>
      )}
    </section>
  )
}

export default function LearnedPreferencesTab() {
  const [profile, setProfile] = useState<TasteProfileRead | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError(false)
    try {
      const data = await getTasteProfile()
      setProfile(data)
    } catch (err) {
      console.error("Failed to load taste profile:", err)
      toast.error("Failed to load your learned preferences")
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
      <div className="space-y-6">
        {[...Array(3)].map((_, i) => (
          <div key={i} className="space-y-3">
            <Skeleton className="h-5 w-48" />
            <Skeleton className="h-28 rounded-xl" />
          </div>
        ))}
      </div>
    )
  }

  if (error) {
    return (
      <EmptyState
        icon={AlertCircle}
        title="Couldn't load your learned preferences"
        description="Something went wrong fetching this. Try again — if the problem persists, the service may be restarting."
        action={<Button onClick={load} variant="secondary" size="sm">Try again</Button>}
      />
    )
  }

  if (!profile) {
    return null
  }

  return (
    <div className="space-y-8">
      <p className="text-sm text-text-muted">
        Everything below is a real signal the recommender actually uses —
        not just your likes and dislikes. See{" "}
        <span className="text-text-secondary">How It Works</span> for the
        technical breakdown.
      </p>

      {profile.taste_description && (
        <Card className="flex items-start gap-3">
          <Quote className="h-5 w-5 shrink-0 text-purple-400" aria-hidden="true" />
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-text-muted">Your stated taste</p>
            <p className="mt-1 text-sm text-text-secondary">{profile.taste_description}</p>
          </div>
        </Card>
      )}

      <PlayHistorySection data={profile.play_history} />
      <RatingsSection data={profile.ratings} />
      <QuestionnaireSection data={profile.questionnaire} />
      <FeedbackSection data={profile.feedback} />
    </div>
  )
}
