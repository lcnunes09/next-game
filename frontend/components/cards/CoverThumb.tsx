import Image from "next/image"

/**
 * The portrait cover slot shared by every list card (Recommendation,
 * Discover, Continue Playing) — same box, same fallback, same eager-load
 * threshold for the first few rows above the fold. Matches Catalog/
 * Library's GameCard aspect (aspect-3/4) on purpose: callers now pass a
 * curated box-art cover here first (Steam's portrait cover or IGDB's
 * igdb_cover_url), the same source Catalog/Library already use — a real
 * user report showed IGDB's landscape "artwork" is frequently a secondary
 * promotional banner, not the game's actual key art, so even a technically
 * correct crop of it can lose the title logo and full composition a
 * portrait cover keeps intact.
 */
export function CoverThumb({
  src,
  alt,
  priority = false,
  rank,
}: {
  src: string | null | undefined
  alt: string
  priority?: boolean
  /** 1-indexed position — shows a numbered badge for the top few cards. */
  rank?: number
}) {
  return (
    <div className="relative aspect-3/4 w-28 shrink-0 overflow-hidden rounded-lg bg-bg-elevated">
      {src ? (
        <Image
          src={src}
          alt={alt}
          fill
          sizes="112px"
          className="object-cover"
          unoptimized
          priority={priority}
          loading={priority ? undefined : "lazy"}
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
