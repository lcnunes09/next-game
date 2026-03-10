"use client"

import Image from "next/image"
import { motion } from "framer-motion"
import { Clock, Trophy, Star, ChevronRight } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { cn, formatPlaytime, formatHltb, getStatusLabel } from "@/lib/utils"
import type { UserGame } from "@/types"

interface GameCardProps {
  userGame: UserGame
  onClick?: () => void
  index?: number
}

export function GameCard({ userGame, onClick, index = 0 }: GameCardProps) {
  const { game, playtime_minutes, achievement_unlocked, achievement_count, status, personal_rating } = userGame

  const achievementPct = achievement_count > 0
    ? Math.round((achievement_unlocked / achievement_count) * 100)
    : 0

  return (
    <motion.div
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: index * 0.03, duration: 0.25 }}
      onClick={onClick}
      className={cn(
        "group relative flex flex-col overflow-hidden rounded-xl border border-bg-border bg-bg-card",
        "cursor-pointer transition-all duration-300",
        "hover:border-purple-600/40 hover:shadow-card-hover hover:-translate-y-0.5",
        status === "playing" && "border-purple-600/30 shadow-purple-glow"
      )}
    >
      {/* Cover image */}
      <div className="relative aspect-[460/215] w-full overflow-hidden bg-bg-elevated">
        {game.header_image ? (
          <Image
            src={game.header_image}
            alt={game.name}
            fill
            sizes="(max-width: 640px) 100vw, (max-width: 1024px) 50vw, 33vw"
            className="object-cover transition-transform duration-500 group-hover:scale-105"
            unoptimized
          />
        ) : (
          <div className="absolute inset-0 bg-gradient-radial from-purple-900/20 to-bg-elevated flex items-center justify-center">
            <span className="text-3xl">🎮</span>
          </div>
        )}

        {/* Status indicator */}
        <div className="absolute top-2 left-2">
          <Badge
            variant={status as "played" | "playing" | "backlog"}
            className="text-xs"
          >
            {getStatusLabel(status)}
          </Badge>
        </div>

        {/* Personal rating */}
        {personal_rating && (
          <div className="absolute top-2 right-2 flex items-center gap-1 rounded-full bg-black/60 px-2 py-0.5 text-xs text-yellow-400 backdrop-blur-sm">
            <Star className="h-3 w-3 fill-yellow-400" />
            {personal_rating}/10
          </div>
        )}

        {/* Playing indicator */}
        {status === "playing" && (
          <div className="absolute inset-0 border-2 border-purple-500/40 rounded-xl pointer-events-none" />
        )}
      </div>

      {/* Info */}
      <div className="flex flex-1 flex-col gap-2 p-3">
        <h3 className="line-clamp-1 text-sm font-medium text-text-primary group-hover:text-purple-300 transition-colors">
          {game.name}
        </h3>

        {/* Genres */}
        {game.genres && game.genres.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {game.genres.slice(0, 2).map((g) => (
              <span
                key={g}
                className="rounded-full bg-bg-elevated px-2 py-0.5 text-xs text-text-muted"
              >
                {g}
              </span>
            ))}
          </div>
        )}

        {/* Stats row */}
        <div className="mt-auto flex items-center gap-3 text-xs text-text-muted">
          <span className="flex items-center gap-1">
            <Clock className="h-3 w-3" />
            {formatPlaytime(playtime_minutes)}
          </span>
          {game.hltb_main && (
            <span className="flex items-center gap-1 text-green-500/70">
              HLTB {formatHltb(game.hltb_main)}
            </span>
          )}
          {achievement_count > 0 && (
            <span className="flex items-center gap-1 ml-auto">
              <Trophy className="h-3 w-3 text-yellow-500/60" />
              {achievementPct}%
            </span>
          )}
        </div>

        {/* Achievement bar */}
        {achievement_count > 0 && (
          <div className="h-0.5 w-full rounded-full bg-bg-elevated overflow-hidden">
            <div
              className="h-full bg-gradient-to-r from-purple-600 to-green-500 rounded-full transition-all duration-700"
              style={{ width: `${achievementPct}%` }}
            />
          </div>
        )}
      </div>

      {/* Hover arrow */}
      <ChevronRight className="absolute right-2 bottom-2 h-4 w-4 text-text-muted opacity-0 group-hover:opacity-100 transition-opacity" />
    </motion.div>
  )
}
