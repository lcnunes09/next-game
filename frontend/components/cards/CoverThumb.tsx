"use client"

import { useState } from "react"
import Image from "next/image"

/**
 * The portrait cover slot shared by every list card (Recommendation,
 * Discover, Continue Playing) — same box, same fallback, same eager-load
 * threshold for the first few rows above the fold. Matches Catalog/
 * Library's GameCard aspect (aspect-3/4) on purpose: callers pass a
 * curated box-art cover here first (Steam's portrait cover or IGDB's
 * igdb_cover_url), the same source Catalog/Library already use — a real
 * user report showed IGDB's landscape "artwork" is frequently a secondary
 * promotional banner, not the game's actual key art, so even a technically
 * correct crop of it can lose the title logo and full composition a
 * portrait cover keeps intact.
 *
 * Takes an ordered list of candidates, not a single src, and cascades
 * through them live on load failure — confirmed live as a real, necessary
 * behavior: Steam's deterministic library_600x900.jpg URL genuinely 404s
 * for an unreleased game (the asset isn't generated until closer to
 * release), and with no live fallback every such game rendered a broken
 * image instead of the perfectly good igdb_cover_url sitting right behind
 * it in the priority chain. GameCard.tsx already solved this same problem
 * for its own single Steam-cover tier (onError + a failed-flag); this
 * generalizes it to however many candidates a caller passes.
 */
export function CoverThumb({
  srcs,
  alt,
  priority = false,
  rank,
}: {
  /** Ordered best-first; nulls/empties are filtered out automatically. */
  srcs: (string | null | undefined)[]
  alt: string
  priority?: boolean
  /** 1-indexed position — shows a numbered badge for the top few cards. */
  rank?: number
}) {
  const candidates = srcs.filter((s): s is string => !!s)
  const [failedCount, setFailedCount] = useState(0)
  const src = candidates[failedCount]

  return (
    <div className="relative aspect-3/4 w-28 shrink-0 overflow-hidden rounded-lg bg-bg-elevated">
      {src ? (
        <Image
          key={src}
          src={src}
          alt={alt}
          fill
          sizes="112px"
          className="object-cover"
          unoptimized
          priority={priority}
          loading={priority ? undefined : "lazy"}
          onError={() => setFailedCount((n) => n + 1)}
        />
      ) : (
        <div className="absolute inset-0 flex items-center justify-center text-2xl">🎮</div>
      )}
      {rank != null && (
        <div className="absolute top-1 left-1 flex h-5 w-5 items-center justify-center rounded-full bg-purple-600 text-xs font-orbitron font-bold text-white">
          {rank}
        </div>
      )}
    </div>
  )
}
