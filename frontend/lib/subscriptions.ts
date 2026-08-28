/**
 * Subscription catalogs a discover recommendation can be reachable through
 * (Game Pass, PS Plus) — mirrors backend/subscriptions.py's constants.
 *
 * Colors reuse platforms.ts's existing green (Xbox family) / indigo
 * (PlayStation family) so a subscription badge reads as "the same family"
 * as that platform's ownership badge on GameCard, not an unrelated color.
 */
export interface SubscriptionSourceConfig {
  value: string
  label: string
  /** Short form for the badge, where space is tight. */
  short: string
  badgeClass: string
}

export const SUBSCRIPTION_SOURCE_CONFIG: SubscriptionSourceConfig[] = [
  {
    value: "gamepass_console",
    label: "Xbox Game Pass (Console)",
    short: "Game Pass",
    badgeClass: "bg-green-600/25 text-green-100 border-green-500/30",
  },
  {
    value: "gamepass_pc",
    label: "PC Game Pass",
    short: "Game Pass",
    badgeClass: "bg-green-600/25 text-green-100 border-green-500/30",
  },
  {
    value: "gamepass_ea_play",
    label: "EA Play",
    short: "EA Play",
    badgeClass: "bg-green-600/25 text-green-100 border-green-500/30",
  },
  {
    value: "ps_plus",
    label: "PlayStation Plus",
    short: "PS Plus",
    badgeClass: "bg-indigo-500/25 text-indigo-100 border-indigo-400/30",
  },
]

const BY_VALUE = new Map(SUBSCRIPTION_SOURCE_CONFIG.map((s) => [s.value, s]))

export function subscriptionSourceConfig(value: string): SubscriptionSourceConfig | undefined {
  return BY_VALUE.get(value)
}

/** One badge per distinct short label (all 3 Game Pass tiers collapse to one "Game Pass" badge). */
export function dedupedSubscriptionBadges(sources: string[] | null | undefined): SubscriptionSourceConfig[] {
  if (!sources || sources.length === 0) return []
  const seen = new Set<string>()
  const out: SubscriptionSourceConfig[] = []
  for (const source of sources) {
    const config = subscriptionSourceConfig(source)
    if (!config || seen.has(config.short)) continue
    seen.add(config.short)
    out.push(config)
  }
  return out
}

export interface SubscriptionFilterConfig {
  value: string
  label: string
  activeClass: string
}

/**
 * The two subscription filter chips a Library game can also match, on top
 * of its actual platform. "Game Pass" collapses the console/PC tiers
 * (matching how their badges already share one "Game Pass" short label) —
 * EA Play stays its own distinct badge and isn't offered as a filter. A
 * game satisfies both its platform tab and a subscription tab at once —
 * owning it on Xbox and it being on Game Pass isn't either/or.
 */
export const SUBSCRIPTION_FILTER_CONFIG: SubscriptionFilterConfig[] = [
  {
    value: "gamepass",
    label: "Game Pass",
    activeClass: "bg-green-600/15 text-green-400 border border-green-600/25",
  },
  {
    value: "ps_plus",
    label: "PS Plus",
    activeClass: "bg-indigo-500/15 text-indigo-300 border border-indigo-500/25",
  },
]

export function gameMatchesSubscriptionFilter(sources: string[] | null | undefined, value: string): boolean {
  if (!sources) return false
  if (value === "gamepass") return sources.includes("gamepass_console") || sources.includes("gamepass_pc")
  if (value === "ps_plus") return sources.includes("ps_plus")
  return false
}

/** Is this filter value a subscription (not a real platform)? Drives the
 * Library page's "browse the whole catalog, not just played titles" mode. */
export function isSubscriptionFilterValue(value: string): boolean {
  return SUBSCRIPTION_FILTER_CONFIG.some((s) => s.value === value)
}

/**
 * Only offer a chip for a subscription actually present among these games —
 * same "don't offer a tab that always returns nothing" rule
 * availablePlatforms() follows for real platforms.
 */
export function availableSubscriptionFilters(
  games: { subscription_sources?: string[] | null }[]
): SubscriptionFilterConfig[] {
  return SUBSCRIPTION_FILTER_CONFIG.filter((s) =>
    games.some((g) => gameMatchesSubscriptionFilter(g.subscription_sources, s.value))
  )
}
