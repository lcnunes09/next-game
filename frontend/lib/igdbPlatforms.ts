/**
 * IGDB's own "where is this actually available" — a different question
 * from lib/platforms.ts's PLATFORM_CONFIG, which is this user's own
 * ownership evidence (steam/xbox/playstation, from linked-account sync).
 * IGDB's platform-name vocabulary ("PC (Microsoft Windows)", "PlayStation
 * 5", "Xbox Series X|S") is its own catalog-wide taxonomy, so it gets its
 * own normalization here rather than being folded into PLATFORM_CONFIG.
 */

export type PlatformFamily = "pc" | "playstation" | "xbox" | "switch" | "other"

interface FamilyMeta {
  label: string
  badgeClass: string
}

const FAMILY_META: Record<PlatformFamily, FamilyMeta> = {
  pc: { label: "PC", badgeClass: "bg-sky-500/25 text-sky-100 border-sky-400/30" },
  playstation: { label: "PlayStation", badgeClass: "bg-indigo-500/25 text-indigo-100 border-indigo-400/30" },
  xbox: { label: "Xbox", badgeClass: "bg-green-600/30 text-green-100 border-green-500/30" },
  switch: { label: "Switch", badgeClass: "bg-red-500/25 text-red-100 border-red-400/30" },
  other: { label: "Other", badgeClass: "bg-zinc-500/25 text-zinc-100 border-zinc-400/30" },
}

// Checked in this order, first match wins — stable display order too.
const FAMILY_MATCHERS: { family: PlatformFamily; test: RegExp }[] = [
  { family: "pc", test: /^(PC|Mac|Linux)\b/i },
  { family: "playstation", test: /PlayStation/i },
  { family: "xbox", test: /Xbox/i },
  { family: "switch", test: /Nintendo Switch/i },
]

/** IGDB's raw platform name ("Xbox Series X|S") -> a small canonical family. */
export function platformFamily(igdbPlatformName: string): PlatformFamily {
  const match = FAMILY_MATCHERS.find((m) => m.test.test(igdbPlatformName))
  return match ? match.family : "other"
}

export function familyMeta(family: PlatformFamily): FamilyMeta {
  return FAMILY_META[family]
}

/**
 * The distinct families a game's igdb_platforms list spans, in a stable
 * display order. Null/empty input (never checked, or IGDB reported none)
 * returns an empty list rather than fabricating a claim.
 */
export function availabilityFamilies(igdbPlatforms: string[] | null | undefined): PlatformFamily[] {
  if (!igdbPlatforms || igdbPlatforms.length === 0) return []
  const present = new Set(igdbPlatforms.map(platformFamily))
  const order: PlatformFamily[] = ["pc", "playstation", "xbox", "switch", "other"]
  return order.filter((f) => present.has(f))
}

/**
 * A single-family game is a platform exclusive. Requires real data — an
 * empty/missing list is "we don't know," never treated as exclusive.
 */
export function isPlatformExclusive(igdbPlatforms: string[] | null | undefined): boolean {
  return availabilityFamilies(igdbPlatforms).length === 1
}
