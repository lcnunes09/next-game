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
