"use client"

import Image from "next/image"
import { useState } from "react"
import { motion } from "framer-motion"
import { Sparkles, ChevronDown, Clock, Star, ExternalLink } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Progress } from "@/components/ui/progress"
import { cn, formatHltb, scoreToPercent, genreColors } from "@/lib/utils"
import type { Recommendation } from "@/types"
import { getExplanation } from "@/lib/api"

interface RecommendationCardProps {
  rec: Recommendation
  steamId: string
  index?: number
}

export function RecommendationCard({ rec, steamId, index = 0 }: RecommendationCardProps) {
  const [expanded, setExpanded] = useState(false)
  const [explanation, setExplanation] = useState(rec.explanation_text ?? "")
  const [loadingExplanation, setLoadingExplanation] = useState(false)

  const game = rec.game
  const matchPct = scoreToPercent(rec.score)

  async function loadExplanation() {
    if (explanation) {
      setExpanded((v) => !v)
      return
    }
    setExpanded(true)
    setLoadingExplanation(true)
    try {
      const data = await getExplanation(steamId, rec.steam_appid)
      setExplanation(data.explanation)
    } catch {
      setExplanation("Unable to generate explanation right now.")
    } finally {
      setLoadingExplanation(false)
    }
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: index * 0.05, duration: 0.3 }}
      className={cn(
        "rounded-xl border border-bg-border bg-bg-card overflow-hidden",
        "transition-all duration-300 hover:border-purple-600/30",
        index === 0 && "border-purple-600/40 shadow-purple-glow"
      )}
    >
      <div className="flex gap-4 p-4">
        {/* Cover */}
        <div className="relative h-24 w-40 flex-shrink-0 overflow-hidden rounded-lg bg-bg-elevated">
          {rec.header_image || game?.header_image ? (
            <Image
              src={(rec.header_image ?? game?.header_image)!}
              alt={rec.name ?? "Game"}
              fill
              className="object-cover"
              unoptimized
            />
          ) : (
            <div className="absolute inset-0 flex items-center justify-center text-2xl">🎮</div>
          )}
          {index < 3 && (
            <div className="absolute top-1 left-1 flex h-5 w-5 items-center justify-center rounded-full bg-purple-600 text-xs font-orbitron font-bold text-white">
              {index + 1}
            </div>
          )}
        </div>

        {/* Info */}
        <div className="flex flex-1 flex-col gap-2 min-w-0">
          <div className="flex items-start justify-between gap-2">
            <div>
              <h3 className="font-medium text-text-primary truncate">
                {rec.name ?? game?.name ?? `App ${rec.steam_appid}`}
              </h3>
              {game?.developer && (
                <p className="text-xs text-text-muted">{game.developer}</p>
              )}
            </div>
            <a
              href={`https://store.steampowered.com/app/${rec.steam_appid}`}
              target="_blank"
              rel="noopener noreferrer"
              className="flex-shrink-0 text-text-muted hover:text-purple-400 transition-colors"
              onClick={(e) => e.stopPropagation()}
            >
              <ExternalLink className="h-4 w-4" />
            </a>
          </div>

          {/* Genres */}
          {game?.genres && game.genres.length > 0 && (
            <div className="flex flex-wrap gap-1">
              {game.genres.slice(0, 3).map((g) => (
                <span key={g} className={cn("rounded-full border px-2 py-0.5 text-xs", genreColors(g))}>
                  {g}
                </span>
              ))}
            </div>
          )}

          {/* Match score */}
          <div className="flex items-center gap-3 text-xs">
            <div className="flex items-center gap-1.5 flex-1">
              <Sparkles className="h-3 w-3 text-purple-400" />
              <span className="text-text-muted">Match</span>
              <Progress value={matchPct} color="purple" className="flex-1 max-w-[80px]" />
              <span className="font-medium text-purple-300">{matchPct}%</span>
            </div>
            {game?.hltb_main && (
              <span className="flex items-center gap-1 text-text-muted">
                <Clock className="h-3 w-3" />
                {formatHltb(game.hltb_main)}
              </span>
            )}
            {game?.igdb_rating && (
              <span className="flex items-center gap-1 text-text-muted">
                <Star className="h-3 w-3 text-yellow-500/60" />
                {Math.round(game.igdb_rating)}
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Explanation toggle */}
      <div className="border-t border-bg-border">
        <button
          onClick={loadExplanation}
          className="flex w-full items-center justify-between px-4 py-2 text-xs text-text-muted hover:text-text-secondary transition-colors"
        >
          <span className="flex items-center gap-1.5">
            <Sparkles className="h-3 w-3 text-purple-500" />
            {expanded ? "Hide AI insight" : "Why you'd like this"}
          </span>
          <ChevronDown className={cn("h-3.5 w-3.5 transition-transform", expanded && "rotate-180")} />
        </button>

        {expanded && (
          <div className="px-4 pb-4">
            {loadingExplanation ? (
              <div className="flex items-center gap-2 text-xs text-text-muted">
                <span className="inline-block h-3 w-3 rounded-full border-2 border-purple-500 border-t-transparent animate-spin" />
                Generating insight…
              </div>
            ) : (
              <p className="text-sm text-text-secondary leading-relaxed">{explanation}</p>
            )}
          </div>
        )}
      </div>
    </motion.div>
  )
}
