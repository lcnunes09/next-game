"use client"

import { useState, useEffect, use } from "react"
import Image from "next/image"
import Link from "next/link"
import { ArrowLeft, Clock, Trophy, Star, Building2, Calendar, Monitor, Edit3 } from "lucide-react"
import { NavBar } from "@/components/NavBar"
import { Badge } from "@/components/ui/badge"
import { Progress } from "@/components/ui/progress"
import { Skeleton } from "@/components/ui/skeleton"
import { Button } from "@/components/ui/button"
import { ReviewForm } from "@/components/ReviewForm"
import { cn, formatPlaytime, formatHltb, formatRating, genreColors, getStatusLabel } from "@/lib/utils"
import type { UserGame } from "@/types"
import { getUserGame } from "@/lib/api"
import { getSession } from "@/lib/session"

export default function GameDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params)
  const [session, setSession] = useState<{ steamId: string; name: string; avatar: string } | null>(null)
  const [steamId, setSteamId] = useState("")
  const [userGame, setUserGame] = useState<UserGame | null>(null)
  const [loading, setLoading] = useState(true)
  const [showReviewForm, setShowReviewForm] = useState(false)

  useEffect(() => {
    getSession().then((s) => { if (s) { setSession(s); setSteamId(s.steamId) } })
  }, [])

  useEffect(() => {
    if (!steamId) return
    getUserGame(steamId, Number(id))
      .then(setUserGame)
      .catch(() => null)
      .finally(() => setLoading(false))
  }, [steamId, id])

  const game = userGame?.game

  return (
    <>
      {session && <NavBar session={session} />}
      <main className="mx-auto max-w-4xl px-4 md:px-6 py-6">
        <Link href="/library" className="inline-flex items-center gap-1.5 text-sm text-text-muted hover:text-text-primary mb-6 transition-colors">
          <ArrowLeft className="h-4 w-4" /> Back to Library
        </Link>

        {loading ? (
          <div className="space-y-4">
            <Skeleton className="h-64 w-full rounded-xl" />
            <Skeleton className="h-8 w-64" />
            <Skeleton className="h-4 w-full" />
          </div>
        ) : userGame && game ? (
          <div className="space-y-6">
            {/* Hero */}
            <div className="relative h-56 rounded-xl overflow-hidden">
              {game.header_image ? (
                <Image src={game.header_image} alt={game.name} fill className="object-cover" unoptimized />
              ) : (
                <div className="absolute inset-0 bg-gradient-radial from-purple-900/30 to-bg-card" />
              )}
              <div className="absolute inset-0 bg-gradient-to-t from-bg-base to-transparent" />
              <div className="absolute bottom-4 left-4">
                <Badge variant={userGame.status as "played" | "playing" | "backlog"}>
                  {getStatusLabel(userGame.status)}
                </Badge>
              </div>
            </div>

            <div className="grid md:grid-cols-3 gap-6">
              <div className="md:col-span-2 space-y-4">
                <div>
                  <h1 className="font-orbitron text-2xl font-bold text-text-primary mb-2">{game.name}</h1>
                  <div className="flex flex-wrap gap-1.5">
                    {game.genres?.map((g) => (
                      <span key={g} className={cn("rounded-full border px-2.5 py-0.5 text-xs", genreColors(g))}>{g}</span>
                    ))}
                  </div>
                </div>

                {game.description && (
                  <p className="text-sm text-text-secondary leading-relaxed">{game.description}</p>
                )}

                {userGame.achievement_count > 0 && (
                  <div className="rounded-lg border border-bg-border bg-bg-card p-4">
                    <h3 className="text-sm font-medium text-text-primary mb-3 flex items-center gap-2">
                      <Trophy className="h-4 w-4 text-yellow-500" /> Achievements
                    </h3>
                    <div className="flex items-center justify-between text-sm mb-2">
                      <span className="text-text-muted">{userGame.achievement_unlocked}/{userGame.achievement_count} unlocked</span>
                      <span className="text-text-primary font-medium">
                        {Math.round(userGame.achievement_unlocked / userGame.achievement_count * 100)}%
                      </span>
                    </div>
                    <Progress
                      value={Math.round(userGame.achievement_unlocked / userGame.achievement_count * 100)}
                      color={userGame.achievement_unlocked === userGame.achievement_count ? "green" : "purple"}
                    />
                  </div>
                )}
              </div>

              {/* Sidebar */}
              <div className="space-y-3">
                {[
                  { icon: Clock, label: "Time Played", value: formatPlaytime(userGame.playtime_minutes), color: "" },
                  { icon: Monitor, label: "Main Story", value: formatHltb(game.hltb_main), color: "green" },
                  { icon: Star, label: "IGDB Rating", value: formatRating(game.igdb_rating), color: "yellow" },
                  { icon: Building2, label: "Developer", value: game.developer ?? "—", color: "" },
                  { icon: Calendar, label: "Released", value: game.release_year?.toString() ?? "—", color: "" },
                ].map(({ icon: Icon, label, value, color }) => (
                  <div key={label} className="flex items-center gap-3 rounded-lg bg-bg-card border border-bg-border p-3">
                    <Icon className={`h-4 w-4 flex-shrink-0 ${color === "green" ? "text-green-400" : color === "yellow" ? "text-yellow-400" : "text-text-muted"}`} />
                    <div>
                      <p className="text-xs text-text-muted">{label}</p>
                      <p className="text-sm text-text-primary">{value}</p>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Review Section */}
            <div className="mt-8">
              {!showReviewForm ? (
                <Button
                  onClick={() => setShowReviewForm(true)}
                  variant="outline"
                  className="gap-2"
                >
                  <Edit3 className="h-4 w-4" />
                  Write a Review
                </Button>
              ) : (
                <ReviewForm
                  steamId={steamId}
                  gameId={game.id}
                  gameName={game.name}
                  onSuccess={() => setShowReviewForm(false)}
                  onCancel={() => setShowReviewForm(false)}
                />
              )}
            </div>
          </div>
        ) : (
          <div className="text-center py-20 text-text-muted">Game not found in your library.</div>
        )}
      </main>
    </>
  )
}
