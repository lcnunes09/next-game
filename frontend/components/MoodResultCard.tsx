"use client"

import { useState } from "react"
import dynamic from "next/dynamic"
import { Heart } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { Card } from "@/components/ui/card"
import { CoverThumb } from "@/components/cards/CoverThumb"
import { CardTitleRow } from "@/components/cards/CardTitleRow"
import { addToWishlist, removeFromWishlist } from "@/lib/api"
import { coverThumbSrcs } from "@/lib/utils"
import type { MoodMatch } from "@/types"
import { toast } from "sonner"

// Same code-split pattern DiscoverCard/RecommendationCard already use —
// 1195 lines, only mounted once the modal actually opens.
const GameDetailModal = dynamic(
  () => import("@/components/GameDetailModal").then((mod) => mod.GameDetailModal),
  { ssr: false }
)

/**
 * One Mood Search result. Deliberately not DiscoverCard/RecommendationCard —
 * those are wired to the persisted RecommendationDelivered/scoring/rotation
 * system (delivered_id, strength_score, diversity_badge, ...), fields a
 * mood-search match has no honest value for. This reuses only the shared
 * primitives (CoverThumb, CardTitleRow) every list card is built from.
 */
export function MoodResultCard({
  match,
  onWishlistChange,
}: {
  match: MoodMatch
  onWishlistChange?: () => void
}) {
  const [showDetailsModal, setShowDetailsModal] = useState(false)
  const [wishlistBusy, setWishlistBusy] = useState(false)
  const [inWishlist, setInWishlist] = useState(false)

  const genreSubtitle = match.game?.genres?.length ? match.game.genres.slice(0, 3).join(", ") : null

  async function handleWishlistToggle(e: React.MouseEvent) {
    e.stopPropagation()
    setWishlistBusy(true)
    try {
      if (inWishlist) {
        await removeFromWishlist(match.game_id)
        setInWishlist(false)
      } else {
        await addToWishlist(match.game_id)
        setInWishlist(true)
      }
      onWishlistChange?.()
    } catch {
      toast.error("Couldn't update your wishlist")
    } finally {
      setWishlistBusy(false)
    }
  }

  return (
    <>
      <Card
        padded={false}
        interactive
        className="flex cursor-pointer gap-3 p-3"
        onClick={() => match.game && setShowDetailsModal(true)}
      >
        <CoverThumb srcs={coverThumbSrcs(match.steam_appid, match.game, match.header_image)} alt={match.name} />
        <div className="min-w-0 flex-1 space-y-1.5">
          <CardTitleRow
            name={match.name}
            subtitle={genreSubtitle && <p className="text-xs text-text-muted">{genreSubtitle}</p>}
            badges={
              match.in_backlog ? (
                <Badge variant="backlog" size="sm">In your backlog</Badge>
              ) : (
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-7 w-7 text-text-muted hover:text-danger-400"
                  onClick={handleWishlistToggle}
                  disabled={wishlistBusy}
                  aria-label={inWishlist ? "Remove from wishlist" : "Add to wishlist"}
                >
                  <Heart className={inWishlist ? "h-3.5 w-3.5 fill-danger-500 text-danger-500" : "h-3.5 w-3.5"} />
                </Button>
              )
            }
          />
          <p className="text-sm text-text-secondary">{match.reason}</p>
        </div>
      </Card>

      {match.game && showDetailsModal && (
        <GameDetailModal game={match.game} open={showDetailsModal} onOpenChange={setShowDetailsModal} />
      )}
    </>
  )
}
