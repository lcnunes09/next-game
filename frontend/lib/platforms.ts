import type { UserGame } from "@/types"

export type Platform = "steam" | "xbox" | "playstation"

export interface PlatformConfig {
  value: Platform
  label: string
  /** Short form for the badge on a cover, where space is tight. */
  short: string
  /** Tailwind classes for the active filter tab. */
  activeClass: string
  /** Tailwind classes for the badge on a card. */
  badgeClass: string
}

/**
 * Ordered as platforms were added, which is also how the API sorts them, so a
 * card's badges and the filter tabs read in the same order.
 */
export const PLATFORM_CONFIG: PlatformConfig[] = [
  {
    value: "steam",
    label: "Steam",
    short: "Steam",
    activeClass: "bg-sky-500/15 text-sky-300 border border-sky-500/25",
    badgeClass: "bg-sky-500/25 text-sky-100 border-sky-400/30",
  },
  {
    value: "xbox",
    label: "Xbox",
    short: "Xbox",
    activeClass: "bg-green-600/15 text-green-400 border border-green-600/25",
    badgeClass: "bg-green-600/30 text-green-100 border-green-500/30",
  },
  {
    value: "playstation",
    label: "PlayStation",
    short: "PS",
    activeClass: "bg-indigo-500/15 text-indigo-300 border border-indigo-500/25",
    badgeClass: "bg-indigo-500/25 text-indigo-100 border-indigo-400/30",
  },
]

const BY_VALUE = new Map(PLATFORM_CONFIG.map((p) => [p.value, p]))

export function platformConfig(value: string): PlatformConfig | undefined {
  return BY_VALUE.get(value as Platform)
}

/**
 * The platforms a library entry came from.
 *
 * Entries created before the source table existed have none, and rows returned
 * by routes that do not load sources omit the field entirely — neither is an
 * error, both just render without a badge.
 */
export function platformsOf(userGame: Pick<UserGame, "platforms">): string[] {
  return userGame.platforms ?? []
}

/**
 * Which platforms are worth offering as filters.
 *
 * Derived from the library rather than hardcoded: a filter for a platform you
 * have not linked is a tab that always returns nothing.
 */
export function availablePlatforms(games: Pick<UserGame, "platforms">[]): PlatformConfig[] {
  const present = new Set(games.flatMap(platformsOf))
  return PLATFORM_CONFIG.filter((p) => present.has(p.value))
}
