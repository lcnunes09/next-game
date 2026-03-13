"use client"

import Image from "next/image"
import { motion } from "framer-motion"
import { Sparkles, ExternalLink, Heart } from "lucide-react"
import { Progress } from "@/components/ui/progress"
import { Button } from "@/components/ui/button"
import { cn, scoreToPercent } from "@/lib/utils"
import type { DiscoverItem as DiscoverItemType } from "@/types"

interface DiscoverCardProps {
  item: DiscoverItemType
  steamId: string
  index?: number
  isInWishlist?: boolean
  onWishlistChange?: () => void
}

export function DiscoverCard({
  item,
  steamId,
  index = 0,
  isInWishlist = false,
  onWishlistChange,
}: DiscoverCardProps) {
  const matchPct = scoreToPercent(item.score)
  const displayName = item.name ?? `Game ${item.game_id}`

  async function handleWishlistToggle() {
    if (!onWishlistChange) return
    const { addToWishlist, removeFromWishlist } = await import("@/lib/api")
    try {
      if (isInWishlist) {
        await removeFromWishlist(steamId, item.game_id)
      } else {
        await addToWishlist(steamId, item.game_id)
      }
      onWishlistChange()
    } catch {
      // Error feedback could be added (e.g. toast)
    }
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: index * 0.05, duration: 0.3 }}
      className={cn(
        "rounded-xl border border-bg-border bg-bg-card",
        "transition-all duration-300 hover:border-purple-600/30"
      )}
    >
      <div className="flex gap-4 p-4">
        {/* Cover */}
        <div className="relative h-24 w-40 shrink-0 overflow-hidden rounded-lg bg-bg-elevated">
          {item.header_image ? (
            <Image
              src={item.header_image}
              alt={displayName}
              fill
              className="object-cover"
              unoptimized
            />
          ) : (
            <div className="absolute inset-0 flex items-center justify-center text-2xl">🎮</div>
          )}
        </div>

        {/* Info */}
        <div className="flex flex-1 flex-col gap-2 min-w-0">
          <div className="flex items-start justify-between gap-2">
            <h3 className="font-medium text-text-primary truncate" title={displayName}>
              {displayName}
            </h3>
            <div className="flex items-center gap-1 shrink-0">
              {item.steam_appid != null ? (
                <a
                  href={`https://store.steampowered.com/app/${item.steam_appid}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label={`View ${displayName} on Steam`}
                  className="text-text-muted hover:text-purple-400 transition-colors"
                  onClick={(e) => e.stopPropagation()}
                >
                  <ExternalLink className="h-4 w-4" />
                </a>
              ) : (
                <span className="text-xs text-text-muted" title="Not available on Steam">
                  Not on Steam
                </span>
              )}
              {onWishlistChange && (
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-8 w-8 text-text-muted hover:text-red-400"
                  onClick={handleWishlistToggle}
                  aria-label={isInWishlist ? "Remove from wishlist" : "Add to wishlist"}
                >
                  <Heart
                    className={cn("h-4 w-4", isInWishlist && "fill-red-500 text-red-500")}
                  />
                </Button>
              )}
            </div>
          </div>

          {/* Match row */}
          <div className="flex items-center gap-1.5 text-xs">
            <Sparkles className="h-3 w-3 text-purple-400 shrink-0" />
            <span className="text-text-muted">Match</span>
            <Progress value={matchPct} color="purple" className="flex-1 max-w-[80px]" aria-label={`Match: ${matchPct}%`} />
            <span className="font-medium text-purple-300">{matchPct}%</span>
          </div>
        </div>
      </div>
    </motion.div>
  )
}
