"use client"

import { useState, useEffect, useCallback } from "react"
import Link from "next/link"
import { getTasteProfile } from "@/lib/api"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { EmptyState } from "@/components/ui/empty-state"
import { SectionHeader } from "@/components/ui/section-header"
import { Card } from "@/components/ui/card"
import { InfoTooltip } from "@/components/InfoTooltip"
import {
  AlertCircle, Gamepad2,
  ClipboardList, Quote,
} from "lucide-react"
import { toast } from "sonner"
import type { TasteProfileRead, TasteProfileGenreExamples } from "@/types"

/**
 * One ranked genre/theme entry — a number (rank order, not a percentage)
 * plus the real games that earned it that rank. Replaces a bar sized to a
 * bare weight number, which was confirmed to communicate nothing on its
 * own ("this graphic tells me nothing") — naming the games behind it does.
 */
function RankedExampleRow({ rank, entry }: { rank: number; entry: TasteProfileGenreExamples }) {
  return (
    <div className="flex items-start gap-3">
      <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-bg-elevated font-orbitron text-xs font-bold text-text-muted">
        {rank}
      </span>
      <div className="min-w-0">
        <p className="text-sm font-medium text-text-primary">{entry.name}</p>
        <p className="truncate text-xs text-text-muted" title={entry.example_games.join(", ")}>
          {entry.example_games.join(", ")}
        </p>
      </div>
    </div>
  )
}

function PlayHistorySection({ data }: { data: TasteProfileRead["play_history"] }) {
  const hasEntries = data.top_genres.length > 0 || data.top_themes.length > 0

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
        {hasEntries && (
          <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
            {data.top_genres.length > 0 && (
              <div className="space-y-3">
                <p className="text-xs font-medium uppercase tracking-wide text-text-secondary">Genres</p>
                {data.top_genres.map((g, i) => (
                  <RankedExampleRow key={g.name} rank={i + 1} entry={g} />
                ))}
              </div>
            )}
            {data.top_themes.length > 0 && (
              <div className="space-y-3">
                <p className="text-xs font-medium uppercase tracking-wide text-text-secondary">Themes</p>
                {data.top_themes.map((t, i) => (
                  <RankedExampleRow key={t.name} rank={i + 1} entry={t} />
                ))}
              </div>
            )}
          </div>
        )}
      </Card>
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
        This is the system&apos;s inferred understanding of your taste, built
        from how you&apos;ve actually played and what you&apos;ve told us — not
        your likes/dislikes on recommendations or your personal ratings and
        reviews, which live on Feedback History. See{" "}
        <span className="text-text-secondary">How It Works</span>{" "}for the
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
      <QuestionnaireSection data={profile.questionnaire} />
    </div>
  )
}
