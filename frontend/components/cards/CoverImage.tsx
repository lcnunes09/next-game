"use client"

import Image from "next/image"
import { useCoverImageCascade } from "@/lib/hooks/useCoverImageCascade"

/**
 * The single cover-image renderer behind every card's cover box (GameCard,
 * CoverThumb, Feedback History). It fills its nearest positioned parent,
 * walks an ordered list of candidate URLs when one fails to load, and
 * swaps in a neutral placeholder once none are left — so no card can end
 * up showing the browser's broken-image glyph and alt text.
 *
 * Candidates can genuinely all fail: Steam's deterministic library cover
 * and legacy header.jpg paths both 404 for many demos and newer apps,
 * whose store assets live at hashed URLs that cannot be built from the
 * appid alone.
 *
 * The box (size, aspect ratio, badges overlaid on it) stays with each
 * caller; this component only owns what is drawn inside it.
 */
export function CoverImage({
  srcs,
  alt,
  sizes,
  priority = false,
  className = "object-cover",
  placeholderTitle,
}: {
  /** Ordered best-first; nulls and empty strings are skipped. */
  srcs: (string | null | undefined)[]
  alt: string
  sizes: string
  /** Eager-load for covers above the fold (LCP). */
  priority?: boolean
  className?: string
  /** Shown under the placeholder icon. Leave out where the box is too small. */
  placeholderTitle?: string
}) {
  const { src, onError } = useCoverImageCascade(srcs)

  if (!src) return <CoverPlaceholder title={placeholderTitle} />

  return (
    <Image
      // A new element per candidate, so a failed load never lingers on
      // the next one.
      key={src}
      src={src}
      alt={alt}
      fill
      sizes={sizes}
      className={className}
      unoptimized
      priority={priority}
      loading={priority ? undefined : "lazy"}
      onError={onError}
    />
  )
}

function CoverPlaceholder({ title }: { title?: string }) {
  return (
    <div
      data-testid="cover-placeholder"
      className="absolute inset-0 flex flex-col items-center justify-center gap-1 bg-linear-to-br from-purple-900/30 via-bg-elevated to-bg-elevated"
    >
      {/* Decorative: the card's own heading already names the game. */}
      <span aria-hidden="true" className="text-3xl opacity-40">🎮</span>
      {title && (
        <span aria-hidden="true" className="line-clamp-2 px-2 text-center text-2xs text-text-muted opacity-60">
          {title}
        </span>
      )}
    </div>
  )
}
