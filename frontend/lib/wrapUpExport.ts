import { formatHours, PLATFORM_LABEL, rankedHours, rankedHoursShort, rankedHoursText } from "@/lib/wrapUp"
import type { WrapUpCard, WrapUpPlatform, WrapUpRead } from "@/types"

/**
 * Image export of the wrap-up (specs/year-wrap-up.md, Phase 3).
 *
 * Two steps keep the rules testable without a canvas:
 *   1. `buildExportPlan` decides WHAT may be said. It only reads cards that are
 *      `available` or `partial`, and labels all-time hours as all-time.
 *   2. `drawExport` only draws that plan.
 * Nothing is uploaded: the image is drawn on a canvas and saved by the browser.
 */

export type ExportKind = "story" | "poster"

export const EXPORT_SIZES: Record<ExportKind, { width: number; height: number }> = {
  story: { width: 1080, height: 1920 },
  poster: { width: 1080, height: 1350 },
}

export interface ExportPlan {
  kind: ExportKind
  width: number
  height: number
  year: number
  /** Null unless the person switched the name on. */
  playerName: string | null
  isEmpty: boolean
  headline: { value: string; label: string }
  subline: string | null
  topGame: { name: string; hoursLabel: string | null } | null
  topFive: { name: string; hoursLabel: string | null; hours: number }[]
  platforms: { platform: WrapUpPlatform; label: string; count: number }[]
  completion: string | null
  calendar: string | null
  playerType: string | null
  /** How the headline is counted, from the card it stands on; null when the card has no such line. */
  howCounted: string | null
}

const TOP_ROWS: Record<ExportKind, number> = { story: 5, poster: 4 }

/** A card may be exported only when it has real numbers behind it. */
function usable<I extends WrapUpCard["id"]>(read: WrapUpRead, id: I) {
  const card = read.cards.find((c) => c.id === id)
  if (!card || card.status === "needs_data" || card.status === "no_data") return null
  return card as Extract<WrapUpCard, { id: I }>
}

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

export function buildExportPlan(read: WrapUpRead, kind: ExportKind, name: string | null): ExportPlan {
  const { width, height } = EXPORT_SIZES[kind]
  const playerName = name?.trim() ? name.trim() : null
  const games = usable(read, "games_played")?.data
  const hours = usable(read, "total_hours")?.data
  const top = usable(read, "top_game")?.data
  const topTen = usable(read, "top_ten")?.data
  const done = usable(read, "completion")?.data
  const calendar = usable(read, "calendar")?.data
  const type = usable(read, "player_type")?.data

  // Year hours lead only when the snapshots really produced them; otherwise the games count does.
  const headline =
    hours && hours.hours !== null
      ? {
          value: formatHours(hours.hours),
          label: hours.at_least ? `hours at least, counted in ${read.year}` : `hours counted in ${read.year}`,
        }
      : { value: String(games?.count ?? 0), label: "games played" }

  const platforms = games
    ? (Object.entries(games.by_platform) as [WrapUpPlatform, number][])
        .filter(([, count]) => count > 0)
        .sort((a, b) => b[1] - a[1])
        .map(([platform, count]) => ({ platform, label: PLATFORM_LABEL[platform], count }))
    : []

  // The per-platform parts may overlap (one game can be finished on two platforms),
  // so the total is the backend's distinct count, like the page card.
  const finished = done
    ? [
        [done.platinum.length, "platinum"],
        [done.steam_100.length, "Steam 100%"],
        [done.xbox_100.length, "Xbox 100%"],
      ].filter(([n]) => (n as number) > 0)
    : []
  const finishedTotal = done?.total_games ?? 0

  return {
    kind,
    width,
    height,
    year: read.year,
    playerName,
    isEmpty: !read.has_activity,
    headline,
    subline: games
      ? `${plural(games.count, "game")} · ${plural(platforms.length, "platform")}`
      : null,
    topGame: top
      ? { name: top.name, hoursLabel: rankedHours(top).hours > 0 ? rankedHoursText(top) : null }
      : null,
    topFive: (topTen?.entries ?? []).slice(0, TOP_ROWS[kind]).map((g) => ({
      name: g.name,
      hours: rankedHours(g).hours,
      hoursLabel: rankedHours(g).hours > 0 ? rankedHoursShort(g) : null,
    })),
    platforms,
    completion:
      finishedTotal > 0 && finished.length > 0
        ? `${plural(finishedTotal, "game")} finished: ${finished.map(([n, label]) => `${n} ${label}`).join(" · ")}`
        : null,
    calendar:
      calendar && calendar.play_days > 0
        ? `${plural(calendar.play_days, "day")} with a sign of play · longest streak ${plural(calendar.longest_streak, "day")}`
        : null,
    // "No clear type yet" is an honest card line but not something to put on an image.
    playerType: type && type.type.key !== "no_clear_type" ? type.type.name : null,
    howCounted: (hours && hours.hours !== null ? read.cards.find((c) => c.id === "total_hours") : read.cards.find((c) => c.id === "games_played"))?.how_counted ?? null,
  }
}

export function exportFileName(year: number, kind: ExportKind): string {
  return `next-game-wrap-up-${year}-${kind}.png`
}

// ── Drawing ──────────────────────────────────────────────────────────────────

const FALLBACK = {
  purpleDark: "#2e1065", base: "#0b0b12", surface: "#14141f", border: "#2a2a3c",
  purple: "#a78bfa", purpleLight: "#ddd6fe", text: "#f4f4f8", secondary: "#a1a1b5", muted: "#7c7c92",
  green: "#4ade80", warning: "#fde047",
}
const PLATFORM_COLOURS: Record<WrapUpPlatform, string> = {
  steam: "#60b8f8", xbox: "#4ade80", playstation: "#a78bfa", nintendo: "#f472b6",
}

/** Theme colours come from the page's CSS variables so the image matches the app. */
function theme() {
  if (typeof document === "undefined") return { ...FALLBACK, sans: "sans-serif", display: "sans-serif" }
  const css = getComputedStyle(document.documentElement)
  const pick = (name: string, fallback: string) => css.getPropertyValue(name).trim() || fallback
  return {
    purpleDark: pick("--color-purple-900", FALLBACK.purpleDark),
    base: pick("--color-bg-base", FALLBACK.base),
    surface: pick("--color-bg-surface", FALLBACK.surface),
    border: pick("--color-bg-border", FALLBACK.border),
    purple: pick("--color-purple-300", FALLBACK.purple),
    purpleLight: pick("--color-purple-200", FALLBACK.purpleLight),
    text: pick("--color-text-primary", FALLBACK.text),
    secondary: pick("--color-text-secondary", FALLBACK.secondary),
    muted: pick("--color-text-muted", FALLBACK.muted),
    green: pick("--color-green-400", FALLBACK.green),
    warning: pick("--color-warning-300", FALLBACK.warning),
    sans: pick("--font-inter", "") || "Inter, sans-serif",
    display: pick("--font-orbitron", "") || "Orbitron, sans-serif",
  }
}

/** Splits text into lines no wider than maxWidth at the given size. */
function wrapLines(ctx: CanvasRenderingContext2D, s: string, maxWidth: number, size: number, font: string): string[] {
  ctx.font = `500 ${size}px ${font}`
  const lines: string[] = []
  let line = ""
  for (const word of s.split(" ")) {
    const next = line ? `${line} ${word}` : word
    if (line && ctx.measureText(next).width > maxWidth) {
      lines.push(line)
      line = word
    } else {
      line = next
    }
  }
  if (line) lines.push(line)
  return lines
}

export function drawExport(ctx: CanvasRenderingContext2D, plan: ExportPlan): void {
  const t = theme()
  const { width: W, height: H } = plan
  const poster = plan.kind === "poster"
  const left = 80

  const grad = ctx.createLinearGradient(0, 0, W, H)
  grad.addColorStop(0, t.purpleDark)
  grad.addColorStop(0.55, t.base)
  grad.addColorStop(1, t.surface)
  ctx.fillStyle = grad
  ctx.fillRect(0, 0, W, H)

  const text = (s: string, x: number, y: number, size: number, color: string, font = t.sans, weight = 700, align: CanvasTextAlign = "left") => {
    ctx.font = `${weight} ${size}px ${font}`
    ctx.fillStyle = color
    ctx.textAlign = align
    ctx.fillText(s, x, y)
  }
  /** Shrinks a long game name until it fits the row instead of running off the image. */
  const fit = (s: string, size: number, maxWidth: number, font: string, weight: number) => {
    let px = size
    ctx.font = `${weight} ${px}px ${font}`
    while (px > 24 && ctx.measureText(s).width > maxWidth) {
      px -= 2
      ctx.font = `${weight} ${px}px ${font}`
    }
    return px
  }

  text(`${plan.year} WRAP-UP`, left, 140, 34, t.purple, t.display, 800)
  if (plan.playerName) {
    const px = fit(plan.playerName, 40, W - left * 2, t.sans, 700)
    text(plan.playerName, left, 195, px, t.text)
  }

  if (plan.isEmpty) {
    text("Nothing played yet", left, 420, 80, t.text, t.display, 800)
    text("Your wrap-up builds as you play.", left, 500, 40, t.secondary)
  } else {
    text(plan.headline.value, left, poster ? 380 : 420, poster ? 170 : 200, t.green, t.display, 900)
    text(plan.headline.label, left, poster ? 440 : 490, 50, t.text)
    if (plan.subline) text(plan.subline, left, poster ? 500 : 560, 38, t.secondary)
    // On the poster the type sits under the subline: the bottom is taken by the legend and the how-counted lines.
    if (poster && plan.playerType) text(plan.playerType, left, 552, 34, t.purpleLight, t.display, 800)

    let y = poster ? 590 : 680
    if (plan.topGame) {
      text("TOP GAME", left, y, 26, t.muted, t.display, 700)
      const px = fit(plan.topGame.name, 66, W - left * 2, t.display, 800)
      text(plan.topGame.name, left, y + 70, px, t.text, t.display, 800)
      if (plan.topGame.hoursLabel) text(plan.topGame.hoursLabel, left, y + 125, 42, t.warning)
      y += poster ? 200 : 230
    }

    if (plan.topFive.length > 0) {
      text(`TOP ${plan.topFive.length}`, left, y, 26, t.muted, t.display, 700)
      const most = Math.max(1, ...plan.topFive.map((g) => g.hours))
      const step = poster ? 58 : 80
      plan.topFive.forEach((g, i) => {
        y += step
        text(String(i + 1), left, y, 38, t.purple, t.display, 800)
        const px = fit(g.name, 36, 500, t.sans, 700)
        text(g.name, 140, y, px, t.text)
        if (g.hoursLabel) {
          const lp = fit(g.hoursLabel, 30, 300, t.sans, 700)
          text(g.hoursLabel, W - left, y, lp, t.secondary, t.sans, 700, "right")
        }
        ctx.fillStyle = t.border
        ctx.fillRect(140, y + 12, 820, 12)
        ctx.fillStyle = t.purple
        ctx.fillRect(140, y + 12, (820 * g.hours) / most, 12)
      })
      y += poster ? 70 : 100
    }

    if (plan.platforms.length > 0) {
      const total = plan.platforms.reduce((sum, p) => sum + p.count, 0)
      let x = left
      for (const p of plan.platforms) {
        const w = (920 * p.count) / total
        ctx.fillStyle = PLATFORM_COLOURS[p.platform]
        ctx.fillRect(x, y, Math.max(2, w - 4), 24)
        x += w
      }
      y += 52
      // Labels wrap to a new line instead of running past the right margin.
      let lx = left
      for (const p of plan.platforms) {
        const label = `${p.label}: ${plural(p.count, "game")}`
        ctx.font = `700 26px ${t.sans}`
        const w = ctx.measureText(label).width
        if (lx > left && lx + w > W - left) {
          lx = left
          y += 40
        }
        text(label, lx, y, 26, PLATFORM_COLOURS[p.platform])
        lx += w + 36
      }
    }

    if (!poster) {
      y += 110
      for (const line of [plan.completion, plan.calendar]) {
        if (!line) continue
        text(line, left, y, 32, t.warning)
        y += 56
      }
      // Placed from the running y so a wrapped legend pushes it down instead of colliding with it.
      if (plan.playerType) text(plan.playerType, left, Math.max(H - 220, y + 30), 62, t.purpleLight, t.display, 800)
    }
  }

  if (plan.howCounted && !plan.isEmpty) {
    // Wrapped to the margins; the last line sits just above the footer.
    const lines = wrapLines(ctx, plan.howCounted, W - left * 2, 24, t.sans)
    const footer = H - (poster ? 30 : 70)
    lines.forEach((line, i) => text(line, left, footer - 36 - (lines.length - 1 - i) * 30, 24, t.muted, t.sans, 500))
  }
  text("Made with Next Game", left, H - (poster ? 30 : 70), 24, t.muted)
}

/** Draws the plan on an off-screen canvas and returns a PNG. */
export function renderExport(plan: ExportPlan): Promise<Blob> {
  const canvas = document.createElement("canvas")
  canvas.width = plan.width
  canvas.height = plan.height
  const ctx = canvas.getContext("2d")
  if (!ctx) return Promise.reject(new Error("Canvas is not available"))
  drawExport(ctx, plan)
  return new Promise((resolve, reject) =>
    canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("Could not create the image"))), "image/png")
  )
}

/** Saves the image through the browser's own download. Nothing leaves the device. */
export async function saveExport(plan: ExportPlan): Promise<void> {
  // Draw only after the app fonts are ready, or the first export would use fallbacks.
  await document.fonts?.ready
  const blob = await renderExport(plan)
  const url = URL.createObjectURL(blob)
  const link = document.createElement("a")
  link.href = url
  link.download = exportFileName(plan.year, plan.kind)
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
