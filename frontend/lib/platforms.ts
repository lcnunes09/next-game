import { mdiMicrosoftXbox, mdiNintendoSwitch, mdiSonyPlaystation, mdiSteam } from "@mdi/js"
import type { UserGame } from "@/types"
/** The platform id of Steam, the one source with its own sync route. */
export const STEAM_PLATFORM = "steam"

export type Platform =
  | "steam" | "xbox" | "playstation" | "ps5" | "ps4" | "ps3" | "ps2" | "ps1" | "ps_vita" | "pspc" | "switch"

export interface PlatformConfig {
  value: Platform
  label: string
  /** 24x24 path of the platform's logo (Material Design Icons). */
  icon: string
  /**
   * Console marker drawn beside a PlayStation logo, so a PS4 copy and a PS5
   * copy stay distinguishable now that they share one mark.
   */
  suffix?: string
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
    icon: mdiSteam,
    activeClass: "bg-sky-500/15 text-sky-300 border border-sky-500/25",
    badgeClass: "bg-sky-500/25 text-sky-100 border-sky-400/30",
  },
  {
    value: "xbox",
    label: "Xbox",
    icon: mdiMicrosoftXbox,
    activeClass: "bg-green-600/15 text-green-400 border border-green-600/25",
    badgeClass: "bg-green-600/30 text-green-100 border-green-500/30",
  },
  {
    value: "playstation",
    label: "PlayStation",
    icon: mdiSonyPlaystation,
    activeClass: "bg-indigo-500/15 text-indigo-300 border border-indigo-500/25",
    badgeClass: "bg-indigo-500/25 text-indigo-100 border-indigo-400/30",
  },
  // The four below are the specific-console evidence PSN sync writes per
  // title (see backend platforms.py's PS_CONSOLES) — "playstation" above is
  // now only a fallback for a title trophy data had nothing console-specific
  // for. Same indigo family, since they're all still "PlayStation" at a
  // glance, just distinguished enough to tell PS4 from PS5 on a card.
  {
    value: "ps5",
    label: "PS5",
    icon: mdiSonyPlaystation,
    suffix: "5",
    activeClass: "bg-indigo-500/15 text-indigo-300 border border-indigo-500/25",
    badgeClass: "bg-indigo-500/25 text-indigo-100 border-indigo-400/30",
  },
  {
    value: "ps4",
    label: "PS4",
    icon: mdiSonyPlaystation,
    suffix: "4",
    activeClass: "bg-blue-600/15 text-blue-300 border border-blue-600/25",
    badgeClass: "bg-blue-600/25 text-blue-100 border-blue-500/30",
  },
  {
    value: "ps3",
    label: "PS3",
    icon: mdiSonyPlaystation,
    suffix: "3",
    activeClass: "bg-slate-500/15 text-slate-300 border border-slate-500/25",
    badgeClass: "bg-slate-500/25 text-slate-100 border-slate-400/30",
  },
  // PS1/PS2 have no PSN sync behind them — Sony's trophy system doesn't
  // cover them — so they only ever come from a manually recorded copy (see
  // GameDetailModal's "+ Add another copy"). See backend platforms.py's
  // PS_CONSOLES docstring.
  {
    value: "ps2",
    label: "PS2",
    icon: mdiSonyPlaystation,
    suffix: "2",
    activeClass: "bg-stone-500/15 text-stone-300 border border-stone-500/25",
    badgeClass: "bg-stone-500/25 text-stone-100 border-stone-400/30",
  },
  {
    value: "ps1",
    label: "PS1",
    icon: mdiSonyPlaystation,
    suffix: "1",
    activeClass: "bg-zinc-500/15 text-zinc-300 border border-zinc-500/25",
    badgeClass: "bg-zinc-500/25 text-zinc-100 border-zinc-400/30",
  },
  {
    value: "ps_vita",
    label: "PS Vita",
    icon: mdiSonyPlaystation,
    suffix: "Vita",
    activeClass: "bg-violet-500/15 text-violet-300 border border-violet-500/25",
    badgeClass: "bg-violet-500/25 text-violet-100 border-violet-400/30",
  },
  {
    value: "pspc",
    label: "PS PC",
    icon: mdiSonyPlaystation,
    suffix: "PC",
    activeClass: "bg-cyan-500/15 text-cyan-300 border border-cyan-500/25",
    badgeClass: "bg-cyan-500/25 text-cyan-100 border-cyan-400/30",
  },
  {
    value: "switch",
    label: "Nintendo Switch",
    icon: mdiNintendoSwitch,
    activeClass: "bg-red-500/15 text-red-300 border border-red-500/25",
    badgeClass: "bg-red-500/25 text-red-100 border-red-400/30",
  },
]

const BY_VALUE = new Map(PLATFORM_CONFIG.map((p) => [p.value, p]))

export function platformConfig(value: string): PlatformConfig | undefined {
  return BY_VALUE.get(value as Platform)
}

/**
 * Platforms worth offering when manually recording a copy of a game.
 *
 * Excludes "playstation" — that generic value only exists as PSN sync's own
 * fallback for a title its trophy data had no specific console evidence for
 * (see backend platforms.py's PS_CONSOLES docstring). Picking it by hand
 * defeats the entire point of tracking consoles individually, so a manual
 * add always names a real console instead.
 */
export const ADDABLE_PLATFORM_CONFIG: PlatformConfig[] = PLATFORM_CONFIG.filter(
  (p) => p.value !== "playstation"
)

const PS_CONSOLE_VALUES = new Set(["ps5", "ps4", "ps3", "ps2", "ps1", "ps_vita", "pspc"])

/**
 * The specific consoles a source stuck on generic "playstation" can be
 * corrected to (see GameDetailModal's platform-fix control). Excludes
 * "playstation" itself for the same reason ADDABLE_PLATFORM_CONFIG does,
 * and excludes Steam/Xbox since this correction is PlayStation-only.
 */
export const PS_CONSOLE_CONFIG: PlatformConfig[] = PLATFORM_CONFIG.filter((p) =>
  PS_CONSOLE_VALUES.has(p.value)
)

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
 * have not linked is a tab that always returns nothing. Filters over
 * ADDABLE_PLATFORM_CONFIG (excludes generic "playstation"), not the full
 * PLATFORM_CONFIG — that generic bucket should never be offered as a filter
 * even for a straggler row PSN sync couldn't resolve to a specific console
 * (see backend platforms.py's PS_CONSOLES docstring); such a row still shows
 * under "All", just not under any specific platform tab.
 */
export function availablePlatforms(games: Pick<UserGame, "platforms">[]): PlatformConfig[] {
  const present = new Set(games.flatMap(platformsOf))
  return ADDABLE_PLATFORM_CONFIG.filter((p) => present.has(p.value))
}
