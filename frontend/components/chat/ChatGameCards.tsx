import { Badge } from "@/components/ui/badge"
import { CoverThumb } from "@/components/cards/CoverThumb"
import { coverThumbSrcs } from "@/lib/utils"
import type { ChatGameRef } from "@/types"

/** The most cards under one answer; the backend sends no more than this. */
export const MAX_CHAT_CARDS = 5

const STATUS_VARIANTS = ["played", "playing", "backlog", "paused", "abandoned"] as const
type StatusVariant = (typeof STATUS_VARIANTS)[number]

function statusVariant(status: string): StatusVariant | "secondary" {
  return (STATUS_VARIANTS as readonly string[]).includes(status) ? (status as StatusVariant) : "secondary"
}

/**
 * The library games an answer names, as small cards: cover, name, status and
 * hours, read from the player's own rows. The cards show what the library
 * says, so they stay right even when the wording of the answer is not.
 */
export function ChatGameCards({ games }: { games?: ChatGameRef[] }) {
  if (!games || games.length === 0) return null
  return (
    <ul aria-label="Games in this answer" className="mt-3 flex flex-wrap gap-2">
      {games.slice(0, MAX_CHAT_CARDS).map((g) => (
        <li
          key={g.game_id}
          className="flex w-52 items-center gap-2 rounded-lg border border-bg-border bg-bg-surface p-2"
        >
          <div className="w-9 shrink-0">
            <CoverThumb
              srcs={coverThumbSrcs(g.steam_appid, {
                header_image: g.header_image,
                igdb_cover_url: g.igdb_cover_url,
                igdb_artwork_url: null,
                igdb_artwork_width: null,
                igdb_artwork_height: null,
              })}
              alt=""
            />
          </div>
          <div className="min-w-0 flex-1">
            <p className="truncate text-xs font-medium text-text-primary">{g.name}</p>
            <div className="mt-1 flex items-center gap-1.5">
              <Badge variant={statusVariant(g.status)} size="sm">{g.status}</Badge>
              <span className="text-2xs text-text-muted">{g.hours} h</span>
            </div>
          </div>
        </li>
      ))}
    </ul>
  )
}
