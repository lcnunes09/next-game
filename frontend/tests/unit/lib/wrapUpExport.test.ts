import { describe, it, expect, vi } from "vitest"
import { game, wrapUpFixture } from "../../fixtures/wrapUp"
import { buildExportPlan, drawExport, exportFileName, EXPORT_SIZES } from "@/lib/wrapUpExport"
import type { WrapUpCard, WrapUpRead } from "@/types"

function withCard(read: WrapUpRead, patch: Partial<WrapUpCard> & { id: WrapUpCard["id"] }): WrapUpRead {
  return { ...read, cards: read.cards.map((c) => (c.id === patch.id ? ({ ...c, ...patch } as WrapUpCard) : c)) }
}

describe("buildExportPlan", () => {
  it("uses the story and poster sizes", () => {
    expect(EXPORT_SIZES.story).toEqual({ width: 1080, height: 1920 })
    expect(EXPORT_SIZES.poster).toEqual({ width: 1080, height: 1350 })
    expect(buildExportPlan(wrapUpFixture(), "story", null).height).toBe(1920)
  })

  it("leaves the player name out unless one is passed", () => {
    expect(buildExportPlan(wrapUpFixture(), "story", null).playerName).toBeNull()
    expect(buildExportPlan(wrapUpFixture(), "story", "  ").playerName).toBeNull()
    expect(buildExportPlan(wrapUpFixture(), "story", "Sam").playerName).toBe("Sam")
  })

  it("carries how the headline is counted, from the card it stands on", () => {
    expect(buildExportPlan(wrapUpFixture(), "story", null).howCounted).toBe("How games_played is counted.")
    const read = withCard(wrapUpFixture(), {
      id: "total_hours", status: "partial",
      data: { hours: 12, lifetime_hours: 100, at_least: true, tracked_since: "2026-01-05" },
    })
    expect(buildExportPlan(read, "poster", null).howCounted).toBe("How total_hours is counted.")
  })

  it("leaves the how-counted line out when the card has none", () => {
    const read = withCard(wrapUpFixture(), { id: "games_played", how_counted: undefined })
    expect(buildExportPlan(read, "story", null).howCounted).toBeNull()
  })

  it("draws the how-counted line on the image", () => {
    const { ctx, texts } = fakeContext()
    drawExport(ctx, buildExportPlan(wrapUpFixture(), "story", null))
    expect(texts).toContain("How games_played is counted.")
  })

  it("wraps a long how-counted line inside the margins", () => {
    const long = "Games with a dated unlock, a last-played date or a Switch play day in the year; a game on several platforms counts once."
    const read = withCard(wrapUpFixture(), { id: "games_played", how_counted: long })
    const { ctx, draws } = fakeContext()
    drawExport(ctx, buildExportPlan(read, "story", null))
    const lines = draws.filter((d) => long.includes(d.text) && d.text.length > 10)
    expect(lines.length).toBeGreaterThan(1)
    expect(lines.map((d) => d.text).join(" ")).toBe(long)
    for (const line of lines) expect(line.x + line.width).toBeLessThanOrEqual(1080 - 80)
  })

  it.each(["story", "poster"] as const)("keeps the player type clear of every other line on the %s", (kind) => {
    const long = "Games with a dated unlock, a last-played date or a Switch play day in the year; a game on several platforms counts once."
    const read = withCard(wrapUpFixture(), { id: "games_played", how_counted: long })
    const plan = buildExportPlan(read, kind, "Sam")
    expect(plan.playerType).toBeTruthy()
    const { ctx, draws } = fakeContext()
    drawExport(ctx, plan)
    // Each line occupies from about 0.8 of its size above the baseline to 0.25 below it.
    const box = (d: { y: number; size: number }) => [d.y - d.size * 0.8, d.y + d.size * 0.25]
    const type = draws.find((d) => d.text === plan.playerType)!
    const [top, bottom] = box(type)
    for (const other of draws) {
      if (other === type || other.text === "") continue
      const [otherTop, otherBottom] = box(other)
      const overlaps = otherTop < bottom && top < otherBottom && other.x < type.x + type.width && type.x < other.x + other.width
      expect(overlaps, `${other.text} overlaps ${type.text}`).toBe(false)
    }
  })

  it("keeps the how-counted lines below every other line", () => {
    const long = "Games with a dated unlock, a last-played date or a Switch play day in the year; a game on several platforms counts once."
    for (const kind of ["story", "poster"] as const) {
      const read = withCard(wrapUpFixture(), { id: "games_played", how_counted: long })
      const { ctx, draws } = fakeContext()
      drawExport(ctx, buildExportPlan(read, kind, null))
      const counted = draws.filter((d) => long.includes(d.text) && d.text.length > 10)
      const firstTop = Math.min(...counted.map((d) => d.y - d.size * 0.8))
      for (const d of draws.filter((x) => !counted.includes(x) && !x.text.startsWith("Made with"))) {
        expect(d.y + d.size * 0.25, `${d.text} reaches the how-counted lines`).toBeLessThanOrEqual(firstTop)
      }
    }
  })

  it("falls back to the games count while year hours are not known", () => {
    const plan = buildExportPlan(wrapUpFixture(), "story", null)
    expect(plan.headline).toEqual({ value: "5", label: "games played" })
  })

  it("headlines hours in the year only when the hours card has them", () => {
    const read = withCard(wrapUpFixture(), {
      id: "total_hours", status: "partial",
      data: { hours: 42.5, lifetime_hours: 900, by_month: [], tracked_since: "2026-01-05" },
    } as never)
    expect(buildExportPlan(read, "poster", null).headline).toEqual({ value: "42.5", label: "hours counted in 2026" })
  })

  it("labels counted year hours as a floor when the card says they are at least", () => {
    const read = withCard(wrapUpFixture(), {
      id: "total_hours", status: "partial",
      data: { hours: 42.5, at_least: true, lifetime_hours: 900, by_month: [], tracked_since: "2026-01-05" },
    } as never)
    expect(buildExportPlan(read, "poster", null).headline).toEqual({ value: "42.5", label: "hours at least, counted in 2026" })
  })

  it("never shows lifetime hours as hours in the year", () => {
    const plan = buildExportPlan(wrapUpFixture(), "story", null)
    expect(plan.topGame).toMatchObject({ name: "Hades", hoursLabel: "80 all-time hours" })
    expect(plan.topFive[0].hoursLabel).toBe("80h all-time")
    expect(JSON.stringify(plan)).not.toContain("120")
  })

  it("skips cards that are missing data instead of exporting them as real", () => {
    let read = withCard(wrapUpFixture(), { id: "top_game", status: "needs_data" })
    read = withCard(read, { id: "top_ten", status: "no_data" })
    read = withCard(read, { id: "calendar", status: "needs_data" })
    read = withCard(read, { id: "player_type", status: "no_data" })
    const plan = buildExportPlan(read, "story", null)
    expect(plan.topGame).toBeNull()
    expect(plan.topFive).toEqual([])
    expect(plan.calendar).toBeNull()
    expect(plan.playerType).toBeNull()
  })

  it("labels ranked hours as this year only when they are counted for the year", () => {
    const read = withCard(wrapUpFixture(), {
      id: "top_game",
      data: { ...game(1, "Hades", 80), hours: 12, hours_basis: "year", genres: [], share_of_hours: 0.5, achievements: null },
    } as never)
    expect(buildExportPlan(read, "story", null).topGame).toMatchObject({ hoursLabel: "12 hours counted this year" })
  })

  it("keeps Mythic out of the completion line", () => {
    const plan = buildExportPlan(wrapUpFixture(), "story", null)
    expect(plan.completion).toBe("2 games finished: 1 platinum · 1 Steam 100%")
    expect(plan.completion).not.toMatch(/mythic/i)
  })

  it("counts a game finished on two platforms once", () => {
    const g = { game_id: 9, name: "Twice", steam_appid: null, igdb_cover_url: null, platforms: ["steam" as const, "xbox" as const], lifetime_hours: 5 }
    const read = withCard(wrapUpFixture(), {
      id: "completion",
      data: { platinum: [g], steam_100: [g], xbox_100: [g], total_games: 1, lifetime_unlocked: 3, lifetime_possible: 3 },
    } as never)
    expect(buildExportPlan(read, "story", null).completion).toBe("1 game finished: 1 platinum · 1 Steam 100% · 1 Xbox 100%")
  })

  it("describes the calendar by days with a sign of play and the streak", () => {
    expect(buildExportPlan(wrapUpFixture(), "story", null).calendar).toBe("22 days with a sign of play · longest streak 2 days")
  })

  it("leaves the calendar line out when the calendar is below its floor", () => {
    const read = wrapUpFixture()
    read.cards = read.cards.map((c) => (c.id === "calendar" ? { id: "calendar", status: "no_data", note: "Not enough data yet.", data: {} } : c)) as typeof read.cards
    expect(buildExportPlan(read, "story", null).calendar).toBeNull()
  })

  it("does not put the fallback type on an image", () => {
    const read = wrapUpFixture()
    read.cards = read.cards.map((c) =>
      c.id === "player_type"
        ? { ...c, data: { type: { key: "no_clear_type", name: "No clear type yet", description: "d", why: "w" }, also: [] } }
        : c
    ) as typeof read.cards
    expect(buildExportPlan(read, "story", null).playerType).toBeNull()
    expect(buildExportPlan(read, "poster", null).playerType).toBeNull()
  })

  it("splits the platform bar by games, not hours", () => {
    const plan = buildExportPlan(wrapUpFixture(), "story", null)
    expect(plan.platforms).toEqual([
      { platform: "steam", label: "Steam", count: 4 },
      { platform: "nintendo", label: "Nintendo", count: 2 },
    ])
  })

  it("has no content to export for a quiet year", () => {
    const plan = buildExportPlan(wrapUpFixture({ has_activity: false }), "story", null)
    expect(plan.isEmpty).toBe(true)
  })

  it("exports five rows on the story and four on the poster", () => {
    const entries = Array.from({ length: 10 }, (_, i) => ({
      game_id: i, name: `G${i}`, steam_appid: null, igdb_cover_url: null, platforms: ["steam" as const], lifetime_hours: 10 - i,
    }))
    const read = withCard(wrapUpFixture(), { id: "top_ten", data: { entries } } as never)
    expect(buildExportPlan(read, "story", null).topFive).toHaveLength(5)
    expect(buildExportPlan(read, "poster", null).topFive).toHaveLength(4)
  })
})

describe("exportFileName", () => {
  it("names the file by year and size, with no player name", () => {
    expect(exportFileName(2026, "story")).toBe("next-game-wrap-up-2026-story.png")
  })
})

const kindHeight = (k: "story" | "poster") => (k === "story" ? 1920 : 1350)
const FOUR_PLATFORMS = { steam: 12, xbox: 9, playstation: 7, nintendo: 4 }

function fakeContext() {
  const texts: string[] = []
  const draws: { text: string; x: number; y: number; width: number; align: string; size: number }[] = []
  const ctx = {
    fillText: vi.fn((t: string, x: number, y: number) => {
      texts.push(t)
      draws.push({ text: t, x, y, width: ctx.measureText(t).width, align: ctx.textAlign, size: Number(/(\d+)px/.exec(ctx.font)?.[1] ?? 0) })
    }),
    // Roughly 0.55 of the font size per character, like a real sans font.
    measureText: vi.fn((t: string) => ({ width: t.length * 0.55 * Number(/(\d+)px/.exec(ctx.font)?.[1] ?? 10) })),
    createLinearGradient: vi.fn(() => ({ addColorStop: vi.fn() })),
    fillRect: vi.fn(),
    beginPath: vi.fn(),
    arc: vi.fn(),
    fill: vi.fn(),
    fillStyle: "", font: "", textAlign: "left",
  }
  return { ctx: ctx as unknown as CanvasRenderingContext2D, texts, draws }
}

describe("drawExport", () => {
  it("draws the year, headline and footer, and the name only when planned", () => {
    const a = fakeContext()
    drawExport(a.ctx, buildExportPlan(wrapUpFixture(), "story", null))
    expect(a.texts).toContain("2026 WRAP-UP")
    expect(a.texts).toContain("5")
    expect(a.texts).toContain("Made with Next Game")
    expect(a.texts).not.toContain("Sam")

    const b = fakeContext()
    drawExport(b.ctx, buildExportPlan(wrapUpFixture(), "story", "Sam"))
    expect(b.texts).toContain("Sam")
  })

  const right = (d: { x: number; width: number; align: string }) => (d.align === "right" ? d.x : d.x + d.width)
  const left = (d: { x: number; width: number; align: string }) => (d.align === "right" ? d.x - d.width : d.x)

  it.each(["story", "poster"] as const)("keeps every %s line inside the image with four platforms", (kind) => {
    const read = withCard(wrapUpFixture(), { id: "games_played", data: { count: 20, by_platform: FOUR_PLATFORMS, multi_platform: 0, nintendo_games: 4, nintendo_games_with_hours: 0 } } as never)
    const { ctx, draws } = fakeContext()
    const plan = buildExportPlan(read, kind, "A very long display name that would otherwise run off the right edge")
    drawExport(ctx, plan)
    for (const d of draws) {
      expect(left(d), d.text).toBeGreaterThanOrEqual(0)
      expect(right(d), d.text).toBeLessThanOrEqual(plan.width - 40)
    }
    expect(draws.filter((d) => /^(Steam|Xbox|PlayStation|Nintendo): /.test(d.text)).length).toBe(4)
  })

  it.each(["story", "poster"] as const)("never draws one %s block on top of another with every block and four platforms", (kind) => {
    const entries = Array.from({ length: 6 }, (_, i) => ({
      game_id: i, name: `Game number ${i}`, steam_appid: null, igdb_cover_url: null, platforms: ["steam" as const], lifetime_hours: 100 - i,
    }))
    let read = withCard(wrapUpFixture(), { id: "top_ten", data: { entries } } as never)
    read = withCard(read, { id: "games_played", data: { count: 32, by_platform: FOUR_PLATFORMS, multi_platform: 0, nintendo_games: 4, nintendo_games_with_hours: 0 } } as never)
    const { ctx, draws } = fakeContext()
    drawExport(ctx, buildExportPlan(read, kind, "Sam"))
    const rows = [...new Set(draws.map((d) => d.y))].sort((a, b) => a - b)
    for (let i = 1; i < rows.length; i++) {
      const above = Math.max(...draws.filter((d) => d.y === rows[i - 1]).map((d) => d.size))
      const below = Math.max(...draws.filter((d) => d.y === rows[i]).map((d) => d.size))
      // The next line's capital letters (about 0.7 of its size) must start below the previous baseline.
      expect(rows[i] - 0.7 * below, `line at y ${rows[i]} (size ${below}) after y ${rows[i - 1]} (size ${above})`).toBeGreaterThanOrEqual(rows[i - 1])
    }
    expect(Math.max(...rows)).toBeLessThanOrEqual(draws[0] ? kindHeight(kind) : 0)
  })

  it("keeps a row name and its hours label apart", () => {
    const entries = [{ game_id: 1, name: "A really quite long game title that goes on", steam_appid: null, igdb_cover_url: null, platforms: ["steam" as const], lifetime_hours: 1234.5 }]
    const read = withCard(wrapUpFixture(), { id: "top_ten", data: { entries } } as never)
    const { ctx, draws } = fakeContext()
    drawExport(ctx, buildExportPlan(read, "story", null))
    const name = draws.find((d) => d.text.startsWith("A really"))!
    const label = draws.find((d) => d.text.endsWith("h all-time"))!
    expect(right(name)).toBeLessThan(left(label))
  })

  it("draws a plain note for a quiet year", () => {
    const { ctx, texts } = fakeContext()
    drawExport(ctx, buildExportPlan(wrapUpFixture({ has_activity: false }), "poster", null))
    expect(texts).toContain("Nothing played yet")
  })
})
