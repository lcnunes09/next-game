"use client"

import Image from "next/image"
import { useEffect, useState } from "react"
import { Eye, EyeOff, Gamepad2 } from "lucide-react"
import { Skeleton } from "@/components/ui/skeleton"
import { formatPlaytime } from "@/lib/utils"
import { getHiddenGames, updateUserGame } from "@/lib/api"
import type { SessionData } from "@/lib/session"
import type { UserGame } from "@/types"

/** Games hidden from the library, with a one-click restore. */
export function HiddenGamesTab({ session }: { session: SessionData | null }) {
  const [hiddenGames, setHiddenGames] = useState<UserGame[]>([])
  // Mounted only while the tab is open, and it fetches immediately, so the
  // loading state is the correct starting point.
  const [loadingHidden, setLoadingHidden] = useState(true)

  useEffect(() => {
    if (!session?.steamId) return
    getHiddenGames(session.steamId)
      .then(setHiddenGames)
      .catch(() => {})
      .finally(() => setLoadingHidden(false))
  }, [session?.steamId])

  async function handleUnhide(appId: number) {
    if (!session) return
    await updateUserGame(session.steamId, appId, { hidden: false })
    setHiddenGames((prev) => prev.filter((g) => g.game.steam_appid !== appId))
  }

  return (
    <section className="space-y-3">
      <p className="text-sm text-text-muted">
        Games you&apos;ve hidden from your library. Click{" "}
        <Eye className="inline h-3.5 w-3.5 mx-0.5" /> to restore them.
      </p>

      {loadingHidden ? (
        <div className="space-y-3">
          {[...Array(4)].map((_, i) => (
            <Skeleton key={i} className="h-16 w-full rounded-xl" />
          ))}
        </div>
      ) : hiddenGames.length === 0 ? (
        <div className="rounded-xl border border-bg-border bg-bg-surface p-12 text-center">
          <EyeOff className="mx-auto h-8 w-8 text-text-muted mb-3" />
          <p className="text-text-secondary">No hidden games</p>
          <p className="text-xs text-text-muted mt-1">
            Open a game in your library and click &quot;Hide&quot; to exclude it.
          </p>
        </div>
      ) : (
        <div className="space-y-2">
          {hiddenGames.map((ug) => (
            <div
              key={ug.id}
              className="flex items-center gap-3 rounded-xl border border-bg-border bg-bg-surface px-4 py-3"
            >
              {ug.game.header_image ? (
                <Image
                  src={ug.game.header_image}
                  alt={ug.game.name}
                  width={72}
                  height={34}
                  className="rounded-md object-cover shrink-0"
                  unoptimized
                />
              ) : (
                <div className="h-8 w-16 rounded-md bg-bg-elevated shrink-0 flex items-center justify-center">
                  <Gamepad2 className="h-4 w-4 text-text-muted" />
                </div>
              )}

              <div className="flex-1 min-w-0">
                <p className="text-sm font-medium text-text-primary truncate">{ug.game.name}</p>
                <p className="text-xs text-text-muted">{formatPlaytime(ug.playtime_minutes)} played</p>
              </div>

              {ug.game.steam_appid != null && (
                <button
                  onClick={() => handleUnhide(ug.game.steam_appid!)}
                  className="flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs text-text-muted hover:text-green-400 hover:bg-green-600/10 border border-bg-border transition-colors shrink-0"
                >
                  <Eye className="h-3.5 w-3.5" />
                  Unhide
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </section>
  )
}
