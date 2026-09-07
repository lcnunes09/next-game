/**
 * IGDB's own "where is this actually available" list — a different
 * question from lib/platforms.ts's PLATFORM_CONFIG, which is this user's
 * own ownership evidence (steam/xbox/playstation, from linked-account
 * sync). Shown verbatim, exactly as IGDB reports it — no bucketing into a
 * smaller set of families, so "PlayStation 4" and "PlayStation 5" read as
 * the two distinct entries they are, not a merged "PlayStation" label.
 */

/**
 * A single-entry list is a platform exclusive. Requires real data — an
 * empty/missing list is "we don't know," never treated as exclusive.
 */
export function isPlatformExclusive(igdbPlatforms: string[] | null | undefined): boolean {
  return (igdbPlatforms?.length ?? 0) === 1
}
