import { type ClassValue, clsx } from "clsx"
import { twMerge } from "tailwind-merge"
import type { GameStatus, Game } from "@/types"

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

/** Shared by every HLTB auto-enrichment loop (recommendations, discover,
 * wishlist) via runBounded below — HLTB's own backend rate bucket is
 * 0.5 req/s, so the real ceiling is server-side; this is about not letting
 * one slow request block the next, not raising throughput past that. */
export const HLTB_ENRICHMENT_CONCURRENCY = 3

/**
 * Runs `fn` over `items` with at most `concurrency` calls in flight at once
 * (a small worker pool pulling from a shared index), rather than fully
 * sequential `for (...) { await fn(item) }`. Used for auto-enrichment loops
 * (HLTB data for recommendations/discover/wishlist cards) where the real
 * throughput ceiling is the backend's own rate limiter, not this — the
 * point is not letting one slow request block the next, not bypassing the
 * backend's pacing. A failure in one call never stalls the others or the
 * pool as a whole.
 */
export async function runBounded<T>(
  items: T[],
  concurrency: number,
  fn: (item: T) => Promise<unknown>
): Promise<void> {
  let index = 0
  async function worker() {
    while (index < items.length) {
      const item = items[index++]
      try {
        await fn(item)
      } catch {
        // Silently fail for individual items — matches every caller's own
        // previous per-item try/catch discipline.
      }
    }
  }
  await Promise.all(Array.from({ length: Math.min(concurrency, items.length) }, worker))
}

/**
 * Steam's real vertical cover art — a deterministic CDN path from the
 * appid, same construction as header_image's own URL (see backend
 * api/steam.py). NOT the same as the stored capsule_image field, which
 * despite its name is Steam's tiny 32x32 profile icon (img_icon_url), not
 * cover art — confirmed by fetching a real example. This is the portrait
 * (600x900) artwork Steam's own client shows in library/grid view; using
 * it instead of the landscape header_image is what GameCard's portrait
 * framing actually needs — cropping a 460x215 banner into a 3:4 frame
 * left almost nothing recognizable.
 */
export function steamLibraryCoverUrl(steamAppid: number | null | undefined): string | null {
  // The _2x variant is a real 600x900px asset — 4x the pixels of the plain
  // 300x450px one, requested for every portrait GameCard (Library, Catalog)
  // at a rendered width of roughly 150-260px depending on column count.
  // For appid 570 (Dota 2), 600x900_2x.jpg measures 126KB vs. 600x900.jpg's
  // 46KB for the same cover — a real difference, not just a smaller
  // number in the URL. Deliberately not the `unoptimized` next/image
  // workaround (that's a separate, documented issue) — this is the
  // source URL's own size.
  return steamAppid
    ? `https://cdn.cloudflare.steamstatic.com/steam/apps/${steamAppid}/library_600x900.jpg`
    : null
}

/** Below this aspect ratio, igdb_artwork_url is treated as unusable for a
 * landscape hero slot — a near-square or mildly-portrait pick can still
 * pass the backend's own width > height filter (services/igdb_match.py)
 * at ingest time, which a wide box (CoverThumb ~5:3, the detail modal
 * ~2.8:1) then crops hard, cutting off real content. This is a second,
 * render-time line of defense, not a replacement for the backend filter. */
export const MIN_USABLE_ARTWORK_ASPECT_RATIO = 1.3

/** True when igdb_artwork_url's known dimensions are safe to render
 * object-cover in a landscape slot. Absent dimensions (legacy rows,
 * ingested before igdb_artwork_width/height existed — most of the
 * catalog) default to usable — this only rejects a *confirmed* bad
 * shape, it never invents suspicion from missing data. */
export function isUsableLandscapeArtwork(
  width: number | null | undefined,
  height: number | null | undefined
): boolean {
  if (!width || !height) return true
  return width / height >= MIN_USABLE_ARTWORK_ASPECT_RATIO
}

/**
 * The ordered, best-first cover-image candidate list shared by every
 * portrait cover slot in the app (CoverThumb's consumers — Discover,
 * Recommendations, Continue Playing, Wishlist — and Feedback History).
 * Previously hand-duplicated three times before Feedback History became
 * a fourth consumer forced the extraction.
 *
 * A real, curated box-art cover reads as the correct, complete image far
 * more often than IGDB's landscape "artwork" does, which is frequently a
 * secondary promotional banner rather than the game's actual key art — a
 * technically-correct crop of a wide banner can still lose the title
 * logo and full character composition a portrait cover would have kept
 * intact. Steam's own
 * portrait cover wins when available, then IGDB's; the landscape artwork
 * is only a last-resort fallback (still better than the placeholder),
 * gated by isUsableLandscapeArtwork — a known-bad aspect ratio skips it
 * entirely. Returns candidates only, doesn't filter nulls — CoverThumb
 * does that itself, and cascades live through them on a real load
 * failure (Steam's deterministic cover URL genuinely 404s for an
 * unreleased game).
 */
export function coverThumbSrcs(
  steamAppid: number | null | undefined,
  game: Pick<Game, "igdb_cover_url" | "igdb_artwork_url" | "igdb_artwork_width" | "igdb_artwork_height" | "header_image"> | null | undefined,
  itemHeaderImage?: string | null
): (string | null | undefined)[] {
  const artworkIsUsable = isUsableLandscapeArtwork(game?.igdb_artwork_width, game?.igdb_artwork_height)
  return [
    steamLibraryCoverUrl(steamAppid),
    game?.igdb_cover_url,
    artworkIsUsable ? game?.igdb_artwork_url : null,
    itemHeaderImage,
    game?.header_image,
  ]
}

/**
 * The landscape counterpart of coverThumbSrcs, for a wide cover box
 * (GameCard without usePortraitCover). header_image is already a
 * landscape banner, so it leads; a usable IGDB artwork is the next-best
 * wide image, and IGDB's portrait cover is a last resort before the
 * placeholder.
 */
export function landscapeCoverSrcs(
  game: Pick<Game, "igdb_cover_url" | "igdb_artwork_url" | "igdb_artwork_width" | "igdb_artwork_height" | "header_image">
): (string | null | undefined)[] {
  const artworkIsUsable = isUsableLandscapeArtwork(game.igdb_artwork_width, game.igdb_artwork_height)
  return [game.header_image, artworkIsUsable ? game.igdb_artwork_url : null, game.igdb_cover_url]
}

/**
 * Ordered candidates for the wide hero banner in the game detail view.
 * A usable IGDB widescreen artwork leads (Xbox/PlayStation sync a
 * tile/icon into header_image, so it is the more reliable banner), then
 * header_image, then IGDB's portrait cover as a last resort before the
 * placeholder. Passed to CoverImage, which walks the list on load failure.
 */
export function heroImageSrcs(
  game: Pick<Game, "igdb_cover_url" | "igdb_artwork_url" | "igdb_artwork_width" | "igdb_artwork_height" | "header_image">
): (string | null | undefined)[] {
  const artworkIsUsable = isUsableLandscapeArtwork(game.igdb_artwork_width, game.igdb_artwork_height)
  return [artworkIsUsable ? game.igdb_artwork_url : null, game.header_image, game.igdb_cover_url]
}

export function formatPlaytime(minutes: number): string {
  if (minutes < 60) return `${minutes}m`
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  if (m === 0) return `${h}h`
  return `${h}h ${m}m`
}

export function formatDaysAgo(days: number): string {
  if (days < 30) return `${days} day${days === 1 ? "" : "s"} ago`
  if (days < 365) {
    const months = Math.round(days / 30)
    return `${months} month${months === 1 ? "" : "s"} ago`
  }
  const years = Math.round(days / 365)
  return `${years} year${years === 1 ? "" : "s"} ago`
}

/** Days between now and an ISO timestamp — see formatLocalDate below for
 * the same UTC-append rationale (the backend returns naive UTC strings). */
export function daysSince(iso: string): number {
  const utc = iso.endsWith("Z") || /[+-]\d{2}:\d{2}$/.test(iso) ? iso : iso + "Z"
  const ms = Date.now() - new Date(utc).getTime()
  return Math.max(0, Math.floor(ms / 86400000))
}

function _asUtcDate(iso: string): Date {
  const utc = iso.endsWith("Z") || /[+-]\d{2}:\d{2}$/.test(iso) ? iso : iso + "Z"
  return new Date(utc)
}

/** Whether an ISO timestamp (naive UTC, as the backend returns first_release_date)
 * is still in the future — lets a card branch between "Released N days ago"
 * and "Releases in N days" for the same field. */
export function isFutureDate(iso: string): boolean {
  return _asUtcDate(iso).getTime() > Date.now()
}

/** The mirror image of daysSince — days between now and a FUTURE ISO
 * timestamp, for the Coming Soon lane's "Releases in N days" label. Same
 * UTC-append rationale. */
export function daysUntil(iso: string): number {
  const ms = _asUtcDate(iso).getTime() - Date.now()
  return Math.max(0, Math.floor(ms / 86400000))
}

export function formatDaysUntil(days: number): string {
  if (days === 0) return "today"
  if (days === 1) return "tomorrow"
  if (days < 14) return `in ${days} days`
  if (days < 60) {
    const weeks = Math.round(days / 7)
    return `in ${weeks} week${weeks === 1 ? "" : "s"}`
  }
  const months = Math.round(days / 30)
  return `in ${months} month${months === 1 ? "" : "s"}`
}

export function formatHltb(hours: number | null | undefined): string {
  if (!hours) return "—"
  if (hours < 1) return `${Math.round(hours * 60)}m`
  return `${hours.toFixed(1)}h`
}

export function formatRating(rating: number | null | undefined): string {
  if (rating == null) return "—"
  return `${Math.round(rating)}/100`
}

/**
 * IGDB's user rating (`igdb_rating`) only populates once a game has enough
 * IGDB-user votes — a small or newer title can sit with none while still
 * carrying a critic score (`igdb_aggregated_rating`, pulled from external
 * review sites) that populates independently. Every rating display should
 * fall back to the critic score rather than show nothing when that's all
 * IGDB actually has (e.g. https://www.igdb.com/games/ballionaire).
 */
export function displayIgdbRating(
  game: { igdb_rating: number | null; igdb_aggregated_rating: number | null } | null | undefined
): { value: number; isCritic: boolean } | null {
  if (!game) return null
  if (game.igdb_rating != null) return { value: game.igdb_rating, isCritic: false }
  if (game.igdb_aggregated_rating != null) return { value: game.igdb_aggregated_rating, isCritic: true }
  return null
}

/** The backend returns naive UTC strings (no tz suffix). Appending "Z" tells
 * JavaScript to treat the value as UTC so toLocale* converts to local time
 * correctly. */
export function formatLocalDate(iso: string): string {
  const utc = iso.endsWith("Z") || /[+-]\d{2}:\d{2}$/.test(iso) ? iso : iso + "Z"
  const d = new Date(utc)
  return (
    d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }) +
    " · " +
    d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })
  )
}

export function getStatusLabel(status: GameStatus | string): string {
  const labels: Record<string, string> = {
    played: "Played",
    playing: "Playing",
    backlog: "Backlog",
    paused: "Paused",
    abandoned: "Abandoned",
    catalog: "Catalog",
  }
  return labels[status] ?? status
}

export function scoreToPercent(score: number): number {
  return Math.round(score * 100)
}

export function genreColors(genre: string): string {
  const map: Record<string, string> = {
    "Role-playing (RPG)": "bg-purple-600/20 text-purple-300 border-purple-600/30",
    "Shooter": "bg-danger-600/20 text-danger-300 border-danger-600/30",
    "Strategy": "bg-info-600/20 text-info-300 border-info-600/30",
    "Adventure": "bg-green-600/20 text-green-300 border-green-600/30",
    "Puzzle": "bg-warning-600/20 text-warning-300 border-warning-600/30",
    "Platform": "bg-orange-600/20 text-orange-300 border-orange-600/30", // genre palette is config — styles-allow
    "Fighting": "bg-wishlist-600/20 text-wishlist-300 border-wishlist-600/30",
    "Sport": "bg-catalog-600/20 text-catalog-300 border-catalog-600/30",
    "Racing": "bg-warning-600/20 text-warning-300 border-warning-600/30",
    "Simulator": "bg-teal-600/20 text-teal-300 border-teal-600/30",
  }
  return map[genre] ?? "bg-bg-elevated text-text-secondary border-bg-border"
}
