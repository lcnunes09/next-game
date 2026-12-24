import type { SyncDetails, SyncSource, SyncSourceAction, SyncStatus } from "@/lib/api"

/** Where accounts are linked and re-linked. */
export const ACCOUNTS_HREF = "/settings?tab=platforms"

const STEAM_PRIVACY_HREF = "https://steamcommunity.com/my/edit/settings"
const HIDDEN_KEY = "ng_sources_hidden"
const READY_DISMISSED_KEY = "ng_ready_notice_dismissed"

export type ChipIcon = "check" | "spinner" | "alert" | "dash" | "clock"

const HOUR_MS = 3_600_000
const DAY_MS = 24 * HOUR_MS

/**
 * A source is outdated once its last sync is older than this. Steam syncs
 * nightly, so a miss means something is wrong; the other sources sync only
 * when the owner presses Sync.
 */
export const OUTDATED_AFTER_MS = { steam: 2 * DAY_MS, other: 14 * DAY_MS } as const

export interface Chip {
  label: string
  text: string
  icon: ChipIcon
  /** Set only for a not-connected source: the chip links to the accounts page. */
  href: string | null
  /** A synced source whose last sync is older than its limit: shown amber with a Sync now action. */
  outdated: boolean
  /** A plain explanation shown beside the chip, or null when the chip says it all. */
  note: string | null
}

export interface ErrorCopy {
  title: string
  body: string
  actionLabel: string
  action: SyncSourceAction
  /** Optional outside help page (opens in a new tab). */
  helpHref: string | null
}

export interface DetailsLine {
  text: string
  helper: string
  percent: number
  /** Blocked: no bar, only the text. */
  paused: boolean
}

function games(n: number): string {
  return `${n} ${n === 1 ? "game" : "games"}`
}

/**
 * Nintendo's parental controls service appears to record play time only from
 * about the day a console was paired and to keep no history (believed, not
 * confirmed), so a first Switch sync can succeed with nothing to import. This says so instead of a bare "0 games".
 */
export const SWITCH_NO_PLAY_DATA_NOTE =
  "Nintendo usually only reports games played after your console was paired. Play something, wait about a day, then sync again."

/**
 * The note for a source that synced successfully but has no games, or null.
 * Only the Switch has one: an account that already has games, or one that has
 * not synced, never gets it.
 */
export function emptySyncNote(platform: string, gameCount: number, synced: boolean): string | null {
  return platform === "switch" && synced && gameCount === 0 ? SWITCH_NO_PLAY_DATA_NOTE : null
}

/** "just now", "5m ago", "7h ago", "3d ago"; null when there is no usable time. */
export function ageText(iso: string | null, now: number): string | null {
  if (!iso) return null
  const then = Date.parse(iso)
  if (Number.isNaN(then)) return null
  const age = Math.max(0, now - then)
  if (age < 60_000) return "just now"
  if (age < HOUR_MS) return `${Math.floor(age / 60_000)}m ago`
  if (age < DAY_MS) return `${Math.floor(age / HOUR_MS)}h ago`
  return `${Math.floor(age / DAY_MS)}d ago`
}

export function isOutdated(source: SyncSource, now: number): boolean {
  if (source.status !== "synced" || !source.last_sync_at) return false
  const then = Date.parse(source.last_sync_at)
  if (Number.isNaN(then)) return false
  const limit = source.platform === "steam" ? OUTDATED_AFTER_MS.steam : OUTDATED_AFTER_MS.other
  return now - then > limit
}

function outdatedSources(status: SyncStatus, now: number): SyncSource[] {
  return (status.sources ?? []).filter((s) => isOutdated(s, now))
}

export function chipFor(source: SyncSource, now: number): Chip {
  const base = { label: source.label, href: null, outdated: false, note: null }
  switch (source.status) {
    case "synced": {
      const age = ageText(source.last_sync_at, now)
      const outdated = isOutdated(source, now)
      const note = emptySyncNote(source.platform, source.game_count, true)
      const count = note ? "No games yet" : games(source.game_count)
      const parts = [count, age, outdated ? "Outdated" : null].filter(Boolean)
      return { ...base, text: parts.join(" · "), icon: outdated ? "clock" : note ? "dash" : "check", outdated, note }
    }
    case "syncing":
      return {
        ...base,
        text: source.game_count > 0 ? `Syncing, ${games(source.game_count)} so far` : "Syncing",
        icon: "spinner",
      }
    case "needs_attention":
      return { ...base, text: "Needs attention", icon: "alert" }
    default:
      return { ...base, text: "Not connected", icon: "dash", href: ACCOUNTS_HREF }
  }
}

/** Plain-language error for a source, mapped from `error_code` only. */
export function errorCopyFor(source: SyncSource): ErrorCopy | null {
  if (source.status !== "needs_attention") return null
  const { label } = source
  switch (source.error_code) {
    case "steam_profile_private":
      return {
        title: "Steam can't see your games.",
        body: 'Your Steam profile\'s game details are set to private. Set "Game details" to Public in Steam, then try again.',
        actionLabel: "Try again",
        action: "retry",
        helpHref: STEAM_PRIVACY_HREF,
      }
    case "steam_profile_not_found":
      return {
        title: "Steam can't find your profile.",
        body: "Make sure your Steam profile is set to public, then try again.",
        actionLabel: "Try again",
        action: "retry",
        helpHref: STEAM_PRIVACY_HREF,
      }
    case "token_expired":
      return {
        title: `${label} needs you to sign in again.`,
        body: `Your other sources are fine. Reconnect ${label} to keep it up to date.`,
        actionLabel: `Reconnect ${label}`,
        action: "reconnect",
        helpHref: null,
      }
    case "not_synced_yet":
      return {
        title: `${label} hasn't synced yet.`,
        body: "Run a first sync to bring your games in.",
        actionLabel: "Sync now",
        action: "retry",
        helpHref: null,
      }
    default:
      return {
        title: `${label} sync didn't finish.`,
        body: "Something went wrong while syncing. Your other sources are fine.",
        actionLabel: "Try again",
        action: "retry",
        helpHref: null,
      }
  }
}

export function detailsLineFor(details: SyncDetails | undefined): DetailsLine | null {
  if (!details || (details.state !== "running" && details.state !== "blocked")) return null
  if (details.state === "blocked") {
    return {
      text: "Some game details are still waiting. They fill in on their own.",
      helper: "You can keep browsing.",
      percent: 0,
      paused: true,
    }
  }
  const { details_done: done, total_games: total } = details
  return {
    text: `Loading game details: ${done} of ${total}`,
    helper: "You can keep browsing. This can take a while.",
    percent: total > 0 ? Math.round((done / total) * 100) : 0,
    paused: false,
  }
}

/**
 * Whether a Steam sync may replace the whole page with its progress screen.
 * Only an empty library has nothing else to show; once games exist they stay
 * on screen and progress is reported by the sources card instead.
 */
export function syncTakesOverPage(gameCount: number): boolean {
  return gameCount === 0
}

/** Whether anything is moving: a source syncing or details loading. */
export function isBusy(status: SyncStatus | null): boolean {
  if (!status) return false
  return (
    (status.sources ?? []).some((s) => s.status === "syncing") ||
    status.details?.state === "running"
  )
}

function failing(status: SyncStatus): SyncSource[] {
  return (status.sources ?? []).filter((s) => s.status === "needs_attention")
}

/** A remembered yes/no for this browser, or null when nothing (or junk) is stored. */
function loadFlag(key: string): boolean | null {
  if (typeof window === "undefined") return null
  try {
    const raw = localStorage.getItem(key)
    return raw === "1" ? true : raw === "0" ? false : null
  } catch {
    return null
  }
}

function saveFlag(key: string, value: boolean): void {
  try {
    localStorage.setItem(key, value ? "1" : "0")
  } catch {
    // Private mode or a full quota: the choice just does not persist.
  }
}

/** The remembered choice, or null when the owner never made one. */
export function loadSourcesHidden(): boolean | null {
  return loadFlag(HIDDEN_KEY)
}

export function saveSourcesHidden(hidden: boolean): void {
  saveFlag(HIDDEN_KEY, hidden)
}

/** Whether the owner dismissed the "library ready" notice in this browser. */
export function loadReadyNoticeDismissed(): boolean {
  return loadFlag(READY_DISMISSED_KEY) === true
}

export function saveReadyNoticeDismissed(): void {
  saveFlag(READY_DISMISSED_KEY, true)
}

export interface ReadyNotice {
  title: string
  body: string
}

function listJoin(parts: string[]): string {
  return parts.length < 2 ? parts.join("") : `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`
}

/**
 * The one-time "library ready" notice: shown once something synced with games
 * and nothing is still syncing. Null while there is nothing to announce.
 */
export function readyNoticeFor(status: SyncStatus | null): ReadyNotice | null {
  if (!status) return null
  const sources = status.sources ?? []
  if (sources.some((s) => s.status === "syncing")) return null
  const synced = sources.filter((s) => s.status === "synced" && s.game_count > 0)
  if (synced.length === 0) return null

  const counts = synced.map((s, i) => `${i === 0 ? games(s.game_count) : s.game_count} from ${s.label}`)
  const state = status.details?.state
  const tail = state === "running" || state === "blocked"
    ? "Game details are still loading. You can keep browsing."
    : "All game details are loaded."
  return { title: "Your library is ready.", body: `${listJoin(counts)}. ${tail}` }
}

/** Identifies the current set of failing sources, or null when none fail. */
export function errorSignature(status: SyncStatus | null): string | null {
  if (!status) return null
  const failed = failing(status).map((s) => `${s.platform}:${s.error_code ?? ""}`).sort()
  return failed.length > 0 ? failed.join(",") : null
}

/** Something synced, everything is fresh, and nothing is moving or failing: the card has no news. */
export function isQuiet(status: SyncStatus | null, now: number): boolean {
  if (!status) return false
  const sources = status.sources ?? []
  return (
    sources.some((s) => s.status === "synced") &&
    outdatedSources(status, now).length === 0 &&
    !sources.some((s) => s.status === "syncing" || s.status === "needs_attention") &&
    status.details?.state !== "running"
  )
}

/**
 * Whether the card shows. A source that needs attention shows it by itself,
 * without storing anything, so the remembered choice applies again once the
 * problem clears. Hiding the card during an error acknowledges that set of
 * errors (`acknowledgedErrors`); it stays hidden until the set changes or the
 * page reloads. With no remembered choice the card shows only when it has news,
 * and the ready notice counts as news until it is dismissed (`readyNoticeUp`).
 */
export function isCardVisible(
  stored: boolean | null,
  status: SyncStatus | null,
  now: number,
  acknowledgedErrors: string | null = null,
  readyNoticeUp: boolean = false
): boolean {
  const errors = errorSignature(status)
  if (errors !== null && errors !== acknowledgedErrors) return true
  if (stored !== null) return !stored
  return readyNoticeUp || !isQuiet(status, now)
}

export interface AttentionDot {
  level: "danger" | "warning"
  reason: string
}

/** What the toggle's dot says when the card is hidden: red for a failure, amber for outdated, else null. */
export function attentionDotFor(status: SyncStatus | null, now: number): AttentionDot | null {
  if (!status) return null
  const bad = failing(status).length
  if (bad > 0) {
    return { level: "danger", reason: bad === 1 ? "1 source needs attention" : `${bad} sources need attention` }
  }
  const old = outdatedSources(status, now).length
  if (old > 0) return { level: "warning", reason: old === 1 ? "1 source outdated" : `${old} sources outdated` }
  return null
}

function failureAnnouncement(source: SyncSource): string {
  switch (source.error_code) {
    case "steam_profile_private":
      return "Steam can't see your games. Set your profile to public, then try again."
    case "token_expired":
      return `${source.label} needs you to sign in again. Your other sources are fine.`
    default:
      return `${source.label} sync didn't finish. Try again.`
  }
}

/** One announcement for a milestone (started, finished, failed), or null for plain count ticks. */
export function syncMilestone(prev: SyncStatus | null, next: SyncStatus): string | null {
  if (!prev) return null
  const before = new Map((prev.sources ?? []).map((s) => [s.platform, s]))
  const sources = next.sources ?? []

  for (const s of sources) {
    const was = before.get(s.platform)
    if (s.status === "needs_attention" && was?.status !== "needs_attention") return failureAnnouncement(s)
  }
  for (const s of sources) {
    const was = before.get(s.platform)
    if (was?.status === "syncing" && s.status === "synced") {
      const tail = next.details?.state === "running" ? " Loading game details." : ""
      const note = emptySyncNote(s.platform, s.game_count, true)
      return note ? `${s.label} synced. No games yet. ${note}` : `${s.label} synced. ${games(s.game_count)}.${tail}`
    }
  }
  for (const s of sources) {
    const was = before.get(s.platform)
    if (s.status === "syncing" && was?.status !== "syncing") return `Syncing your ${s.label} library.`
  }
  if (prev.details?.state === "running" && next.details?.state === "done") {
    return "Your library is ready. All details loaded."
  }
  return null
}
