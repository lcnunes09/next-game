"use client"

import Image from "next/image"
import { useState } from "react"
import { Clock, Trophy, Star, Monitor, Users, Gamepad2, Building2, Calendar } from "lucide-react"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Progress } from "@/components/ui/progress"
import {
  cn,
  formatPlaytime,
  formatHltb,
  formatRating,
  getStatusLabel,
  genreColors,
} from "@/lib/utils"
import type { UserGame, GameStatus } from "@/types"
import { updateUserGame } from "@/lib/api"

interface GameDetailModalProps {
  userGame: UserGame | null
  steamId: string
  open: boolean
  onOpenChange: (open: boolean) => void
  onUpdate?: (updated: UserGame) => void
}

const STATUS_OPTIONS: { value: GameStatus; label: string }[] = [
  { value: "backlog", label: "Backlog" },
  { value: "playing", label: "Playing" },
  { value: "played", label: "Played" },
]

export function GameDetailModal({
  userGame,
  steamId,
  open,
  onOpenChange,
  onUpdate,
}: GameDetailModalProps) {
  const [saving, setSaving] = useState(false)
  const [localStatus, setLocalStatus] = useState(userGame?.status ?? "backlog")
  const [localRating, setLocalRating] = useState(userGame?.personal_rating ?? 0)

  if (!userGame) return null
  const { game } = userGame

  const achievementPct =
    userGame.achievement_count > 0
      ? Math.round((userGame.achievement_unlocked / userGame.achievement_count) * 100)
      : 0

  async function handleSave() {
    if (!userGame) return
    setSaving(true)
    try {
      const updated = await updateUserGame(steamId, game.steam_appid, {
        status: localStatus,
        personal_rating: localRating || undefined,
      })
      onUpdate?.(updated)
      onOpenChange(false)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl">
        {/* Hero image */}
        <div className="relative h-44 w-full overflow-hidden rounded-t-xl">
          {game.header_image ? (
            <Image
              src={game.header_image}
              alt={game.name}
              fill
              className="object-cover"
              unoptimized
            />
          ) : (
            <div className="absolute inset-0 bg-gradient-radial from-purple-900/30 to-bg-card" />
          )}
          <div className="absolute inset-0 bg-gradient-to-t from-bg-card via-bg-card/60 to-transparent" />
        </div>

        <div className="px-6 pb-6 -mt-12 relative">
          <DialogHeader className="px-0 pb-4">
            <DialogTitle className="text-xl">{game.name}</DialogTitle>
            <div className="flex flex-wrap gap-1.5 mt-2">
              {game.genres?.map((g) => (
                <span key={g} className={cn("rounded-full border px-2.5 py-0.5 text-xs", genreColors(g))}>
                  {g}
                </span>
              ))}
              {game.game_modes?.slice(0, 2).map((m) => (
                <Badge key={m} variant="secondary">{m}</Badge>
              ))}
            </div>
          </DialogHeader>

          {/* Stats grid */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4">
            <StatBox icon={Clock} label="Played" value={formatPlaytime(userGame.playtime_minutes)} />
            <StatBox icon={Gamepad2} label="Main Story" value={formatHltb(game.hltb_main)} color="green" />
            <StatBox icon={Gamepad2} label="100%" value={formatHltb(game.hltb_completionist)} />
            <StatBox icon={Star} label="IGDB" value={formatRating(game.igdb_rating)} color="yellow" />
          </div>

          {/* Achievements */}
          {userGame.achievement_count > 0 && (
            <div className="mb-4 rounded-lg bg-bg-elevated p-3">
              <div className="flex items-center justify-between mb-2 text-sm">
                <span className="flex items-center gap-1.5 text-text-secondary">
                  <Trophy className="h-3.5 w-3.5 text-yellow-500" />
                  Achievements
                </span>
                <span className="text-text-primary font-medium">
                  {userGame.achievement_unlocked}/{userGame.achievement_count}
                  <span className="text-text-muted ml-1">({achievementPct}%)</span>
                </span>
              </div>
              <Progress value={achievementPct} color={achievementPct === 100 ? "green" : "purple"} />
            </div>
          )}

          {/* Meta */}
          <div className="mb-4 flex flex-wrap gap-4 text-sm text-text-secondary">
            {game.developer && (
              <span className="flex items-center gap-1.5">
                <Building2 className="h-3.5 w-3.5" />
                {game.developer}
              </span>
            )}
            {game.release_year && (
              <span className="flex items-center gap-1.5">
                <Calendar className="h-3.5 w-3.5" />
                {game.release_year}
              </span>
            )}
          </div>

          {/* Description */}
          {game.description && (
            <p className="mb-4 text-sm text-text-secondary line-clamp-3 leading-relaxed">
              {game.description}
            </p>
          )}

          {/* Status editor */}
          <div className="flex items-center gap-2 border-t border-bg-border pt-4">
            <div className="flex rounded-md border border-bg-border overflow-hidden">
              {STATUS_OPTIONS.map(({ value, label }) => (
                <button
                  key={value}
                  onClick={() => setLocalStatus(value)}
                  className={cn(
                    "px-3 py-1.5 text-xs transition-colors",
                    localStatus === value
                      ? value === "played"
                        ? "bg-green-500/20 text-green-400"
                        : value === "playing"
                        ? "bg-purple-600/20 text-purple-300"
                        : "bg-bg-elevated text-text-primary"
                      : "text-text-muted hover:text-text-secondary"
                  )}
                >
                  {label}
                </button>
              ))}
            </div>

            {/* Rating */}
            <div className="flex items-center gap-1 ml-2">
              {[...Array(10)].map((_, i) => (
                <button
                  key={i}
                  onClick={() => setLocalRating(i + 1 === localRating ? 0 : i + 1)}
                  className={cn(
                    "h-5 w-5 text-xs transition-colors",
                    i < localRating ? "text-yellow-400" : "text-text-muted hover:text-yellow-600"
                  )}
                >
                  ★
                </button>
              ))}
            </div>

            <Button
              onClick={handleSave}
              disabled={saving}
              size="sm"
              className="ml-auto"
            >
              {saving ? "Saving…" : "Save"}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}

function StatBox({
  icon: Icon,
  label,
  value,
  color,
}: {
  icon: React.ElementType
  label: string
  value: string
  color?: "green" | "yellow"
}) {
  return (
    <div className="rounded-lg bg-bg-elevated px-3 py-2">
      <div className="flex items-center gap-1.5 text-xs text-text-muted mb-1">
        <Icon className="h-3 w-3" />
        {label}
      </div>
      <span
        className={cn(
          "text-sm font-semibold",
          color === "green" ? "text-green-400" : color === "yellow" ? "text-yellow-400" : "text-text-primary"
        )}
      >
        {value}
      </span>
    </div>
  )
}
