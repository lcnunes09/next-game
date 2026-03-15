"use client"

import Image from "next/image"
import { useState, useRef, useEffect } from "react"
import { motion } from "framer-motion"
import { Sparkles, ChevronDown, BookOpen, Map, Trophy, Star, ExternalLink, RefreshCw, Info, Target, Compass, Gem, HelpCircle } from "lucide-react"
import { Progress } from "@/components/ui/progress"
import { cn, formatHltb, scoreToPercent, genreColors } from "@/lib/utils"
import type { Recommendation } from "@/types"
import { getExplanation } from "@/lib/api"
import { SimpleMarkdown } from "@/components/SimpleMarkdown"

interface RecommendationCardProps {
  rec: Recommendation
  steamId: string
  index?: number
}

function InfoTooltip({ children }: { children: React.ReactNode }) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    function close(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener("mousedown", close)
    return () => document.removeEventListener("mousedown", close)
  }, [open])

  return (
    <div className="relative inline-flex" ref={ref}>
      <button
        type="button"
        aria-label="More information"
        onClick={() => setOpen((v) => !v)}
        className="text-text-muted hover:text-purple-400 transition-colors"
      >
        <Info className="h-3 w-3" />
      </button>
      {open && (
        <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-2 w-56 rounded-lg border border-bg-border bg-bg-elevated p-2.5 text-xs text-text-secondary shadow-xl z-200">
          {children}
          <div className="absolute top-full left-1/2 -translate-x-1/2 -mt-px border-4 border-transparent border-t-bg-border" />
        </div>
      )}
    </div>
  )
}

export function RecommendationCard({ rec, steamId, index = 0 }: RecommendationCardProps) {
  const [expanded, setExpanded] = useState(false)
  const [explanation, setExplanation] = useState(rec.explanation_text ?? "")
  
  // Debug logging for first card
  useEffect(() => {
    if (index === 0) {
      console.log("[RecommendationCard] First rec:", {
        name: rec.name,
        diversity_badge: rec.diversity_badge,
        diversity_score: rec.diversity_score,
        using_learned_ranker: rec.using_learned_ranker
      })
    }
  }, [rec, index])
  const [loadingExplanation, setLoadingExplanation] = useState(false)

  const game = rec.game
  const matchPct = scoreToPercent(rec.score)
  
  async function loadExplanation(forceRefresh = false) {
    if (explanation && !forceRefresh) {
      setExpanded((v) => !v)
      return
    }
    setExpanded(true)
    setLoadingExplanation(true)
    if (forceRefresh) setExplanation("")
    try {
      const data = await getExplanation(steamId, rec.steam_appid, forceRefresh)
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
        "rounded-xl border border-bg-border bg-bg-card",
        "transition-all duration-300 hover:border-purple-600/30",
        index === 0 && "border-purple-600/40 shadow-purple-glow"
      )}
    >
      <div className="flex gap-4 p-4">
        {/* Cover */}
        <div className="relative h-24 w-40 shrink-0 overflow-hidden rounded-lg bg-bg-elevated">
          {rec.header_image || game?.header_image ? (
            <Image
              src={(rec.header_image ?? game?.header_image)!}
              alt={rec.name ?? "Game"}
              fill
              className="object-cover"
              unoptimized
              priority={index !== undefined && index < 3}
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
            <div className="flex items-center gap-2">
              {/* Diversity Badge */}
              {rec.diversity_badge && (
                <div
                  className={cn(
                    "flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[10px] font-medium",
                    rec.diversity_badge === "Familiar" && "bg-blue-500/80 text-white",
                    rec.diversity_badge === "New territory" && "bg-purple-500/80 text-white",
                    rec.diversity_badge === "Hidden gem" && "bg-amber-500/80 text-white",
                    rec.diversity_badge === "Insufficient data" && "bg-gray-500/80 text-white"
                  )}
                  title={
                    rec.diversity_badge === "Insufficient data"
                      ? "Not enough metadata to calculate similarity. Add genres, themes, or Steam tags."
                      : rec.diversity_badge === "Familiar"
                      ? "Familiar — High semantic similarity to your taste profile"
                      : rec.diversity_badge === "New territory"
                      ? "New territory — Balances familiarity with exploration"
                      : "Hidden gem — A serendipitous discovery outside your usual genres"
                  }
                >
                  {rec.diversity_badge === "Familiar" && <Target className="h-3 w-3" />}
                  {rec.diversity_badge === "New territory" && <Compass className="h-3 w-3" />}
                  {rec.diversity_badge === "Hidden gem" && <Gem className="h-3 w-3" />}
                  {rec.diversity_badge === "Insufficient data" && <HelpCircle className="h-3 w-3" />}
                  {rec.diversity_score !== null && rec.diversity_badge !== "Insufficient data" && (
                    <span className="font-bold">{(rec.diversity_score * 100).toFixed(0)}%</span>
                  )}
                </div>
              )}
              <a
                href={`https://store.steampowered.com/app/${rec.steam_appid}`}
                target="_blank"
                rel="noopener noreferrer"
                aria-label={`View ${rec.name ?? "game"} on Steam`}
                className="shrink-0 text-text-muted hover:text-purple-400 transition-colors"
                onClick={(e) => e.stopPropagation()}
              >
                <ExternalLink className="h-4 w-4" />
              </a>
            </div>
          </div>

          {/* Genres */}
          <div className="flex items-center gap-2 flex-wrap">
            {game?.genres && game.genres.length > 0 && (
              <div className="flex flex-wrap gap-1">
                {game.genres.slice(0, 3).map((g) => (
                  <span key={g} className={cn("rounded-full border px-2 py-0.5 text-xs", genreColors(g))}>
                    {g}
                  </span>
                ))}
              </div>
            )}
          </div>

          {/* Match row */}
          <div className="flex items-center gap-1.5 text-xs">
            <Sparkles className="h-3 w-3 text-purple-400 shrink-0" />
            <span className="text-text-muted">Match</span>
            <InfoTooltip>
              <p className="font-medium text-purple-400 mb-1">Match Score</p>
              <p className="italic text-text-muted mb-2">&quot;Does this play like my favorites?&quot;</p>
              <p>Looks at this game&apos;s genres, themes, and play style, then compares them to your most-played games. Higher % means it plays more like games you&apos;ve already put hours into.</p>
              {(rec.using_learned_ranker === false || rec.using_learned_ranker === null) && (
                <p className="mt-2 text-amber-400/90 text-[10px] border-t border-bg-border pt-1.5">
                  <strong>Note:</strong> Using content-based ranking. The learned ranker will be available once you&apos;ve played more games and provided feedback.
                </p>
              )}
            </InfoTooltip>
            <Progress value={matchPct} color="purple" className="flex-1 max-w-[80px]" aria-label={`Match: ${matchPct}%`} />
            <span className="font-medium text-purple-300">{matchPct}%</span>
            {(rec.using_learned_ranker === false || rec.using_learned_ranker === null) && (
              <span className="ml-1 text-[9px] uppercase tracking-wider text-amber-400/70 font-medium" title="Using content-based fallback">
                Basic
              </span>
            )}
          </div>

          {/* Strength row */}
          {rec.strength_score !== null && rec.strength_score !== undefined && (
            <div className="flex items-center gap-1.5 text-xs">
              <Star className="h-3 w-3 text-amber-400 shrink-0" />
              <span className="text-text-muted">Strength</span>
              <InfoTooltip>
                <p className="font-medium text-amber-400 mb-1">Strength Score</p>
                <p className="italic text-text-muted mb-2">&quot;How confident are we this is good?&quot;</p>
                <p className="mb-2">This is an <strong>uncalibrated</strong> score showing how confident the system is about this recommendation based on multiple factors.</p>
                {rec.strength_factors && Object.keys(rec.strength_factors).length > 0 && (
                  <>
                    <p className="text-[10px] text-text-muted mb-1">Contributing factors:</p>
                    <ul className="text-[10px] space-y-0.5">
                      {Object.entries(rec.strength_factors).map(([factor, value]) => (
                        <li key={factor} className="flex justify-between gap-2">
                          <span className="text-text-muted">{factor}:</span>
                          <span className={cn(
                            "font-medium",
                            value.startsWith("+") && "text-green-400",
                            value.startsWith("-") && "text-red-400",
                            !value.startsWith("+") && !value.startsWith("-") && "text-text-primary"
                          )}>{value}</span>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
                <p className="mt-2 text-amber-400/90 text-[10px] border-t border-bg-border pt-1.5">
                  <strong>Note:</strong> This will become a calibrated confidence score once the system learns from your play outcomes.
                </p>
              </InfoTooltip>
              <Progress value={rec.strength_score} color="amber" className="flex-1 max-w-[80px]" aria-label={`Strength: ${Math.round(rec.strength_score)}%`} />
              <span className="font-medium text-amber-300">{Math.round(rec.strength_score)}%</span>
            </div>
          )}

          {/* HLTB + IGDB row */}
          <div className="flex items-center gap-3 text-xs flex-wrap">
            {game?.hltb_main ? (
              <span className="flex items-center gap-1 text-text-muted" title="Main story (HowLongToBeat)">
                <BookOpen className="h-3 w-3 text-blue-400/80" />
                <span className="text-text-muted text-[10px] uppercase tracking-wide">Story</span>
                <span>{formatHltb(game.hltb_main)}</span>
              </span>
            ) : null}
            {game?.hltb_extra ? (
              <span className="flex items-center gap-1 text-text-muted" title="Main + extras (HowLongToBeat)">
                <Map className="h-3 w-3 text-teal-400/80" />
                <span className="text-text-muted text-[10px] uppercase tracking-wide">Extra</span>
                <span>{formatHltb(game.hltb_extra)}</span>
              </span>
            ) : null}
            {game?.hltb_completionist ? (
              <span className="flex items-center gap-1 text-text-muted" title="100% / completionist (HowLongToBeat)">
                <Trophy className="h-3 w-3 text-amber-400/80" />
                <span className="text-text-muted text-[10px] uppercase tracking-wide">100%</span>
                <span>{formatHltb(game.hltb_completionist)}</span>
              </span>
            ) : null}
            {game?.igdb_rating ? (
              <span className="flex items-center gap-1 text-text-muted ml-auto">
                <Star className="h-3 w-3 text-yellow-500/70" />
                <span>{Math.round(game.igdb_rating)}</span>
                <InfoTooltip>
                  <p className="font-medium text-text-primary mb-1">IGDB Community Score</p>
                  <p>Score out of 100 from IGDB (Internet Game Database), based on community ratings. 70+ is generally well-received; 85+ is considered excellent.</p>
                </InfoTooltip>
              </span>
            ) : null}
          </div>
        </div>
      </div>

      {/* Explanation toggle */}
      <div className="border-t border-bg-border">
        <button
          onClick={() => loadExplanation(false)}
          className="flex w-full items-center justify-between px-4 py-2 text-xs text-text-muted hover:text-text-secondary transition-colors"
        >
          <span className="flex items-center gap-1.5">
            <Sparkles className="h-3 w-3 text-purple-500" />
            {expanded ? "Hide AI insight" : "Why you'd like this"}
          </span>
          <ChevronDown className={cn("h-3.5 w-3.5 transition-transform", expanded && "rotate-180")} />
        </button>

        {expanded && (
          <div className="px-4 pb-4 space-y-2">
            {loadingExplanation ? (
              <div className="flex items-center gap-2 text-xs text-text-muted">
                <span className="inline-block h-3 w-3 rounded-full border-2 border-purple-500 border-t-transparent animate-spin" />
                Generating personalised insight…
              </div>
            ) : (
              <>
                <SimpleMarkdown text={explanation} />
                <button
                  onClick={() => loadExplanation(true)}
                  className="text-xs text-text-muted hover:text-purple-400 transition-colors flex items-center gap-1"
                >
                  <RefreshCw className="h-2.5 w-2.5" />
                  Regenerate
                </button>
              </>
            )}
          </div>
        )}
      </div>
    </motion.div>
  )
}
