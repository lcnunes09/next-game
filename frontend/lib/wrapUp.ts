import type { WrapUpCard, WrapUpGameRef, WrapUpPlatform, WrapUpStatus } from "@/types"

export const WRAP_UP_PLATFORMS: { value: WrapUpPlatform; label: string }[] = [
  { value: "playstation", label: "PlayStation" },
  { value: "xbox", label: "Xbox" },
  { value: "steam", label: "Steam" },
  { value: "nintendo", label: "Nintendo" },
]

export const PLATFORM_LABEL: Record<WrapUpPlatform, string> = Object.fromEntries(
  WRAP_UP_PLATFORMS.map((p) => [p.value, p.label])
) as Record<WrapUpPlatform, string>

/** Shown on every card so a partial or missing number is never mistaken for a full one. */
export const STATUS_LABEL: Record<WrapUpStatus, string> = {
  available: "Complete",
  partial: "Partial",
  no_data: "No data yet",
  needs_data: "Needs new data",
}

/**
 * The badge on a card. A card that measured its coverage says so in words
 * ("12 of 14 games rated"). "Complete" is printed only with the numbers behind
 * it: the backend marks a card available only at 90% coverage or more, and an
 * available card without coverage falls back to "Partial" rather than claim it.
 */
export function badgeLabel(card: WrapUpCard): string {
  const text = card.coverage?.text
  if (card.status === "available") return text ? `${STATUS_LABEL.available} · ${text}` : STATUS_LABEL.partial
  if (card.status === "partial" && text) return text
  return STATUS_LABEL[card.status]
}

export const CARD_TITLES: Record<WrapUpCard["id"], string> = {
  total_hours: "Total hours",
  games_played: "Games played",
  top_game: "Top game",
  top_ten: "Most played",
  comebacks: "Welcome back",
  taste: "What you like to play",
  completion: "Top of the set",
  calendar: "Play calendar",
  rhythm: "Your rhythm",
  new_vs_classic: "New and classic",
  ratings: "Your ratings",
  player_type: "Player type",
}

/** The hours a ranking card sorts a game by, and whether they are all-time or the year's. */
export function rankedHours(g: WrapUpGameRef): { hours: number; basis: "all_time" | "year" } {
  return { hours: g.hours ?? g.lifetime_hours, basis: g.hours_basis ?? "all_time" }
}

/** "80 all-time hours" or "12 hours counted this year"; never the bare word "hours" for an all-time figure. */
export function rankedHoursText(g: WrapUpGameRef): string {
  const { hours, basis } = rankedHours(g)
  return `${formatHours(hours)} ${basis === "year" ? "hours counted this year" : "all-time hours"}`
}

/** The short form for list rows: "80h all-time" or "12h counted this year". */
export function rankedHoursShort(g: WrapUpGameRef): string {
  const { hours, basis } = rankedHours(g)
  return `${formatHours(hours)}h ${basis === "year" ? "counted this year" : "all-time"}`
}

/** 12.0 shows as "12", 1234.4 as "1,234.4". */
export function formatHours(hours: number): string {
  return hours.toLocaleString("en-US", { maximumFractionDigits: 1 })
}

export interface CalendarCell {
  date: string
  count: number
  /** 0 = no play, 1 to 4 = share of the busiest day. */
  level: 0 | 1 | 2 | 3 | 4
}

function isoDate(d: Date): string {
  return d.toISOString().slice(0, 10)
}

/**
 * The year as Monday-first weeks of seven cells. Cells before 1 January and after
 * 31 December are `null` so the grid lines up with the weekday rows.
 */
export function calendarWeeks(year: number, days: Record<string, number>): (CalendarCell | null)[][] {
  const busiest = Math.max(1, ...Object.values(days))
  const levelOf = (count: number): CalendarCell["level"] => {
    if (count <= 0) return 0
    const share = count / busiest
    return share < 0.25 ? 1 : share < 0.5 ? 2 : share < 0.75 ? 3 : 4
  }

  const cells: (CalendarCell | null)[] = []
  const start = new Date(Date.UTC(year, 0, 1))
  for (let pad = (start.getUTCDay() + 6) % 7; pad > 0; pad--) cells.push(null)
  for (let d = start; d.getUTCFullYear() === year; d = new Date(d.getTime() + 86_400_000)) {
    const date = isoDate(d)
    const count = days[date] ?? 0
    cells.push({ date, count, level: levelOf(count) })
  }
  while (cells.length % 7 !== 0) cells.push(null)

  const weeks: (CalendarCell | null)[][] = []
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7))
  return weeks
}

const CLOUD_MIN_REM = 0.9
const CLOUD_MAX_REM = 2.6

/** A font size in rem per word, the heaviest largest. */
export function cloudSizes<T extends { weight: number }>(words: T[]): number[] {
  const heaviest = Math.max(...words.map((w) => w.weight), 0)
  if (heaviest <= 0) return words.map(() => CLOUD_MIN_REM)
  return words.map((w) => CLOUD_MIN_REM + (CLOUD_MAX_REM - CLOUD_MIN_REM) * (w.weight / heaviest))
}
