import Image from "next/image"

/**
 * The landscape cover slot shared by every list card (Recommendation,
 * Discover, Continue Playing) — same box, same fallback, same eager-load
 * threshold for the first few rows above the fold.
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
    <div className="relative h-24 w-40 shrink-0 overflow-hidden rounded-lg bg-bg-elevated">
      {src ? (
        <Image
          src={src}
          alt={alt}
          fill
          sizes="160px"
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
