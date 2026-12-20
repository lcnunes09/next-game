"use client"

import { useState, memo } from "react"
import Image from "next/image"
import { Clock, Trophy, Star, Check, Heart, ThumbsUp, ThumbsDown } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Skeleton } from "@/components/ui/skeleton"
import { PlatformGlyph } from "@/components/PlatformGlyph"
import { Progress } from "@/components/ui/progress"
import { cn, formatPlaytime, formatHltb, getStatusLabel, steamLibraryCoverUrl, displayIgdbRating } from "@/lib/utils"
import { platformConfig, platformsOf } from "@/lib/platforms"
import { isPlatformExclusive } from "@/lib/igdbPlatforms"
import type { UserGame } from "@/types"
import { toast } from "sonner"

// Idle cover actions stay out of the way on hover-capable pointers, but a
// touch screen has no hover and a keyboard user can focus an invisible
// button, so both reveal them; coarse pointers also get a 44px hit area.
// Release platforms drawn on a card before the rest fold into a +N badge, so a
// widely-released game does not grow a card taller than its neighbours.
const AVAILABLE_ON_SHOWN = 3

// Library cards keep this row whether or not details have arrived, so a card
// does not grow (and the virtual grid does not jump) when they do.
const DETAILS_SLOT = "flex min-h-5 flex-wrap gap-1"

const COVER_ACTION =
  "flex items-center justify-center rounded-full p-1.5 backdrop-blur-sm transition-all duration-200 pointer-coarse:min-h-11 pointer-coarse:min-w-11"
const COVER_ACTION_IDLE =
  "bg-black/50 border border-white/10 opacity-0 group-hover:opacity-100 focus-visible:opacity-100 pointer-coarse:opacity-100"

interface GameCardProps {
  userGame: UserGame
  /** Receives the card's own game back — lets the parent pass one stable
   *  callback (e.g. via useCallback) across every card in a grid instead of
   *  a per-card closure, which is what makes memo() below actually work. */
  onClick?: (userGame: UserGame) => void
  onFavoriteToggle?: (updated: UserGame) => void
  /** Catalog grid only — toggles this game's wishlist membership. Receives
   *  the new state and the game's name (for a parent-side toast) so the
   *  parent can update its own list, and message the user, without a
   *  per-card closure or a stale-array lookup. */
  onWishlistToggle?: (gameId: number, isWishlisted: boolean, gameName: string) => void
  /** Catalog grid only — like/dislike as recommendation-system input for a
   *  game found by browsing rather than being suggested. Receives the new
   *  state (null when toggling the same feedback off again) and the game's
   *  name, same reasoning as onWishlistToggle above. */
  onFeedbackChange?: (gameId: number, feedbackType: "like" | "dislike" | null, gameName: string) => void
  hideBadge?: boolean
  usePortraitCover?: boolean
  /** Library grid: true for covers in the first ~viewport of virtual rows (LCP). */
  priority?: boolean
}

function GameCardImpl({
  userGame,
  onClick,
  onFavoriteToggle,
  onWishlistToggle,
  onFeedbackChange,
  hideBadge,
  usePortraitCover,
  priority = false,
}: GameCardProps) {
  const { game, playtime_minutes, achievement_unlocked, achievement_count, status, personal_rating, is_favorite, in_library, is_wishlisted, feedback_type } = userGame
  const platforms = platformsOf(userGame)
  // Where IGDB says this game is released at all — distinct from `platforms`
  // above, which is only where THIS USER owns it. Shown as IGDB reports it,
  // no bucketing into a smaller set of families.
  const availableOn = game.igdb_platforms ?? []
  const isPlatformExclusiveGame = isPlatformExclusive(game.igdb_platforms)

  // header_image is a landscape banner (460x215) — fine for the default
  // landscape frame, but cropped into portrait it loses almost everything
  // recognizable. Steam's real portrait cover lives at a separate,
  // deterministic URL; falls back to header_image if that specific asset
  // doesn't exist for this appid (rare, but not guaranteed for every app).
  // For a non-Steam game (no steam_appid), igdb_cover_url — IGDB's own
  // portrait box art, a real, correctly-shaped fallback — comes next,
  // before header_image's landscape-cropped-into-portrait last resort.
  const [portraitCoverFailed, setPortraitCoverFailed] = useState(false)
  const portraitCoverUrl = !portraitCoverFailed ? steamLibraryCoverUrl(game.steam_appid) : null
  const coverImage = (usePortraitCover && (portraitCoverUrl || game.igdb_cover_url)) || game.header_image

  const achievementPct = achievement_count > 0
    ? Math.round((achievement_unlocked / achievement_count) * 100)
    : 0

  const igdbRating = displayIgdbRating(game)

  // Prefer Main Story, since it's the most broadly comparable figure across
  // games, but fall back to whichever HLTB stat the game actually has — a
  // real, common case for a niche or newly-listed title with only a
  // Completionist time submitted. Gating on hltb_main alone hid the stat
  // entirely for those games instead of showing what's there. hltb_coop
  // last: an MMO or co-op-only game has no single-player fields at all.
  const hltbDisplay = game.hltb_main || game.hltb_extra || game.hltb_completionist || game.hltb_coop

  async function handleFavorite(e: React.MouseEvent) {
    e.stopPropagation()
    if (!onFavoriteToggle || game.id == null) return
    try {
      const { updateUserGame } = await import("@/lib/api")
      const updated = await updateUserGame(game.id, { is_favorite: !is_favorite })
      onFavoriteToggle(updated)
    } catch {
      toast.error("Failed to update favorite")
    }
  }

  async function handleWishlist(e: React.MouseEvent) {
    e.stopPropagation()
    if (!onWishlistToggle || game.id == null) return
    const next = !is_wishlisted
    try {
      const { addToWishlist, removeFromWishlist } = await import("@/lib/api")
      await (next ? addToWishlist(game.id) : removeFromWishlist(game.id))
      onWishlistToggle(game.id, next, game.name)
    } catch {
      toast.error(next ? "Failed to add to wishlist" : "Failed to remove from wishlist")
    }
  }

  async function handleFeedback(e: React.MouseEvent, type: "like" | "dislike") {
    e.stopPropagation()
    if (!onFeedbackChange || game.id == null) return
    const next = feedback_type === type ? null : type
    try {
      const { giveFeedback, removeFeedback } = await import("@/lib/api")
      await (next ? giveFeedback(game.id, next) : removeFeedback(game.id))
      onFeedbackChange(game.id, next, game.name)
    } catch {
      toast.error("Failed to save feedback")
    }
  }

  return (
    <div
      onClick={() => onClick?.(userGame)}
      className={cn(
        "group relative flex flex-col overflow-hidden rounded-xl border border-bg-border bg-bg-card",
        "cursor-pointer transition-all duration-300",
        "hover:border-purple-600/40 hover:shadow-card-hover hover:-translate-y-0.5",
        status === "playing" && "border-purple-600/30 shadow-purple-glow"
      )}
    >
      {/* Cover image */}
      <div className={`relative w-full overflow-hidden bg-bg-elevated ${usePortraitCover ? "aspect-3/4" : "aspect-460/215"}`}>
        {coverImage ? (
          <Image
            src={coverImage}
            alt={game.name}
            fill
            sizes="(max-width: 640px) 50vw, (max-width: 1024px) 33vw, 20vw"
            className="object-cover transition-transform duration-500 group-hover:scale-105"
            priority={priority}
            loading={priority ? undefined : "lazy"}
            unoptimized
            onError={() => {
              if (usePortraitCover && portraitCoverUrl) setPortraitCoverFailed(true)
            }}
          />
        ) : (
          <div className="absolute inset-0 bg-linear-to-br from-purple-900/30 via-bg-elevated to-bg-elevated flex flex-col items-center justify-center gap-1">
            <span className="text-3xl opacity-40">🎮</span>
            <span className="text-2xs text-text-muted opacity-60 px-2 text-center line-clamp-2">{game.name}</span>
          </div>
        )}

        {/* Already owned — catalog rows only. Without this a game you own is
            indistinguishable from one you don't, and the catalog looks like it
            is offering you something new. */}
        {in_library && (
          <div
            title="Already in your library"
            className="absolute top-2 left-2 flex items-center gap-1 rounded-full bg-green-700 px-2 py-0.5 text-xs font-medium text-white backdrop-blur-sm"
          >
            <Check className="h-3 w-3" aria-hidden="true" />
            In library
          </div>
        )}

        {/* Personal rating — top-right */}
        {personal_rating && (
          <div className="absolute top-2 right-2 flex items-center gap-1 rounded-full bg-black/60 px-2 py-0.5 text-xs text-warning-400 backdrop-blur-sm">
            <Star className="h-3 w-3 fill-warning-400" />
            {personal_rating}/10
          </div>
        )}

        {/* Favorite / wishlist / like-dislike buttons — bottom-left, visible
            on hover or when active. Each only renders if the parent wired
            its handler, so a page that doesn't use one (e.g. the catalog
            page never passes onFavoriteToggle) just doesn't show it. */}
        {(onFavoriteToggle || onWishlistToggle || onFeedbackChange) && (
          <div className="absolute bottom-2 left-2 flex items-center gap-1">
            {onFeedbackChange && (
              <>
                <button
                  onClick={(e) => handleFeedback(e, "like")}
                  title={feedback_type === "like" ? "Remove like" : "Like — recommend more like this"}
                  aria-label={feedback_type === "like" ? "Remove like" : "Like — recommend more like this"}
                  className={cn(
                    COVER_ACTION,
                    feedback_type === "like"
                      ? "bg-green-500/20 border border-green-500/40 opacity-100"
                      : COVER_ACTION_IDLE
                  )}
                >
                  <ThumbsUp className={cn("h-3.5 w-3.5", feedback_type === "like" ? "fill-green-400 text-green-400" : "text-white/70")} />
                </button>
                <button
                  onClick={(e) => handleFeedback(e, "dislike")}
                  title={feedback_type === "dislike" ? "Remove dislike" : "Dislike — recommend less like this"}
                  aria-label={feedback_type === "dislike" ? "Remove dislike" : "Dislike — recommend less like this"}
                  className={cn(
                    COVER_ACTION,
                    feedback_type === "dislike"
                      ? "bg-danger-500/20 border border-danger-500/40 opacity-100"
                      : COVER_ACTION_IDLE
                  )}
                >
                  <ThumbsDown className={cn("h-3.5 w-3.5", feedback_type === "dislike" ? "fill-danger-400 text-danger-400" : "text-white/70")} />
                </button>
              </>
            )}
            {onFavoriteToggle && (
              <button
                onClick={handleFavorite}
                title={is_favorite ? "Remove from favorites" : "Add to favorites"}
                aria-label={is_favorite ? "Remove from favorites" : "Add to favorites"}
                className={cn(
                  COVER_ACTION,
                  is_favorite
                    ? "bg-warning-500/20 border border-warning-500/40 opacity-100"
                    : COVER_ACTION_IDLE
                )}
              >
                <Star className={cn("h-3.5 w-3.5", is_favorite ? "fill-warning-400 text-warning-400" : "text-white/70")} />
              </button>
            )}
            {onWishlistToggle && (
              <button
                onClick={handleWishlist}
                title={is_wishlisted ? "Remove from wishlist" : "Add to wishlist"}
                aria-label={is_wishlisted ? "Remove from wishlist" : "Add to wishlist"}
                className={cn(
                  COVER_ACTION,
                  is_wishlisted
                    ? "bg-wishlist-500/20 border border-wishlist-500/40 opacity-100"
                    : COVER_ACTION_IDLE
                )}
              >
                <Heart className={cn("h-3.5 w-3.5", is_wishlisted ? "fill-wishlist-400 text-wishlist-400" : "text-white/70")} />
              </button>
            )}
          </div>
        )}

        {/* Where this entry came from. A game owned on two platforms is one
            entry with two sources, and without this it looks identical to a
            single-platform one. */}
        {platforms.length > 0 && (
          <div className="absolute bottom-2 right-2 flex gap-1">
            {platforms.map((platform) => {
              const config = platformConfig(platform)
              if (!config) return null
              return (
                <Badge
                  key={platform}
                  variant="none"
                  size="sm"
                  title={`In your ${config.label} library`}
                  className={cn("backdrop-blur-sm", config.badgeClass, "bg-black/60")}
                >
                  <PlatformGlyph config={config} />
                </Badge>
              )
            })}
          </div>
        )}

        {/* Playing glow border */}
        {status === "playing" && (
          <div className="absolute inset-0 border-2 border-purple-500/40 rounded-xl pointer-events-none" />
        )}
      </div>

      {/* Info */}
      <div className="flex flex-1 flex-col gap-2 p-3">
        {/* Title row — status badge lives here on the dark card background, never
            overlaid on the cover image, so contrast is always guaranteed (WCAG 1.4.3
            and 1.4.11). The badge can use its full coloured design without a dark scrim. */}
        <div className="flex items-start justify-between gap-2">
          <h2 title={game.name} className="line-clamp-1 text-sm font-medium text-text-primary group-hover:text-purple-300 transition-colors">
            {game.name}
          </h2>
          {!hideBadge && (
            <Badge
              variant={status as "played" | "playing" | "backlog" | "paused" | "abandoned" | "catalog"}
              className="text-xs shrink-0"
            >
              {getStatusLabel(status)}
            </Badge>
          )}
        </div>

        {/* Genres, or a placeholder while details load. Library rows carry
            details_state and always reserve the row; catalog rows do not. */}
        {userGame.details_state === "pending" ? (
          <div data-slot="details" className={DETAILS_SLOT}>
            <Skeleton aria-hidden="true" className="h-5 w-2/3" />
            <span className="sr-only">Details loading</span>
          </div>
        ) : (userGame.details_state !== undefined || (game.genres && game.genres.length > 0)) && (
          <div data-slot={userGame.details_state !== undefined ? "details" : undefined} className={DETAILS_SLOT}>
            {(game.genres ?? []).slice(0, 2).map((g) => (
              <Badge key={g} variant="secondary" size="sm">
                {g}
              </Badge>
            ))}
          </div>
        )}

        {/* Available on — IGDB's own release-platform list, verbatim, shown
            even for an owned game (this user's copy is only one of
            possibly several). */}
        {availableOn.length > 0 && (
          <div className="flex flex-wrap items-center gap-1">
            {isPlatformExclusiveGame ? (
              <Badge variant="secondary" size="sm" title={`Only released on ${availableOn[0]}`}>
                {availableOn[0]} Exclusive
              </Badge>
            ) : (
              <>
                {availableOn.slice(0, AVAILABLE_ON_SHOWN).map((platform) => (
                  <Badge key={platform} variant="outline" size="sm" title={`Available on ${platform}`}>
                    {platform}
                  </Badge>
                ))}
                {availableOn.length > AVAILABLE_ON_SHOWN && (
                  <Badge
                    variant="outline"
                    size="sm"
                    title={`Also available on ${availableOn.slice(AVAILABLE_ON_SHOWN).join(", ")}`}
                  >
                    +{availableOn.length - AVAILABLE_ON_SHOWN}
                  </Badge>
                )}
              </>
            )}
          </div>
        )}

        {/* Stats row */}
        <div className="mt-auto flex items-center gap-3 text-xs text-text-muted">
          {playtime_minutes > 0 && (
            <span className="flex items-center gap-1">
              <Clock className="h-3 w-3" />
              {formatPlaytime(playtime_minutes)}
            </span>
          )}

          {hltbDisplay && (
            <span className="flex items-center gap-1 text-green-500">
              HLTB {formatHltb(hltbDisplay)}
            </span>
          )}

          {achievement_count > 0 ? (
            <span className="flex items-center gap-1 ml-auto">
              <Trophy className="h-3 w-3 text-warning-500/60" />
              {achievementPct}%
            </span>
          ) : igdbRating ? (
            <span className="flex items-center gap-1 ml-auto" title={igdbRating.isCritic ? "IGDB Critic Rating" : "IGDB Rating"}>
              <Star className="h-3 w-3 text-warning-500/60" />
              {Math.round(igdbRating.value)}/100
            </span>
          ) : null}
        </div>

        {/* Achievement bar — only for games that have achievements */}
        {achievement_count > 0 && (
          <Progress
            value={achievementPct}
            size="sm"
            color={achievementPct === 100 ? "success" : "purple"}
            aria-label={`Achievement completion: ${achievementPct}%`}
          />
        )}
      </div>
    </div>
  )
}

// Without memoization, typing in Recommendations' Mood Search re-renders
// every visible card on the page (zero React.memo usage anywhere before
// this) — this and the other three card components below fix that.
// Memoization alone doesn't help if a parent hands this a new onClick/onWishlistToggle/
// onFeedbackChange closure on every render — see GameCard's own prop
// contract comments above, and the useCallback usage at each of this
// component's callers (Library, Catalog).
export const GameCard = memo(GameCardImpl)
