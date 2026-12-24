import { describe, it, expect, vi } from "vitest"
import { wrapUpFixture } from "../../fixtures/wrapUp"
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

  it("falls back to the games count while year hours are not known", () => {
    const plan = buildExportPlan(wrapUpFixture(), "story", null)
    expect(plan.headline).toEqual({ value: "5", label: "games played" })
  })

  it("headlines hours in the year only when the hours card has them", () => {
    const read = withCard(wrapUpFixture(), {
      id: "total_hours", status: "partial",
      data: { hours: 42.5, lifetime_hours: 900, by_month: [], tracked_since: "2026-01-05" },
    } as never)
    expect(buildExportPlan(read, "poster", null).headline).toEqual({ value: "42.5", label: "hours played in 2026" })
  })

  it("never shows lifetime hours as hours in the year", () => {
    const plan = buildExportPlan(wrapUpFixture(), "story", null)
    expect(plan.topGame).toMatchObject({ name: "Hades", hoursLabel: "80 lifetime hours" })
    expect(plan.topFive[0].hoursLabel).toBe("80h lifetime")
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

  it("keeps Mythic out of the completion line", () => {
    const plan = buildExportPlan(wrapUpFixture(), "story", null)
    expect(plan.completion).toBe("2 games finished: 1 platinum · 1 Steam 100%")
    expect(plan.completion).not.toMatch(/mythic/i)
  })

  it("describes the calendar by play days and streak", () => {
    expect(buildExportPlan(wrapUpFixture(), "story", null).calendar).toBe("2 play days · longest streak 2 days")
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

function fakeContext() {
  const texts: string[] = []
  const ctx = {
    fillText: vi.fn((t: string) => texts.push(t)),
    measureText: vi.fn(() => ({ width: 10 })),
    createLinearGradient: vi.fn(() => ({ addColorStop: vi.fn() })),
    fillRect: vi.fn(),
    beginPath: vi.fn(),
    arc: vi.fn(),
    fill: vi.fn(),
    fillStyle: "", font: "", textAlign: "left",
  }
  return { ctx: ctx as unknown as CanvasRenderingContext2D, texts }
}

describe("drawExport", () => {
  it("draws the year, headline and footer, and the name only when planned", () => {
    const a = fakeContext()
    drawExport(a.ctx, buildExportPlan(wrapUpFixture(), "story", null))
    expect(a.texts).toContain("2026 WRAP-UP")
    expect(a.texts).toContain("5")
    expect(a.texts).toContain("Made with Next Game · private, drawn on this device")
    expect(a.texts).not.toContain("Sam")

    const b = fakeContext()
    drawExport(b.ctx, buildExportPlan(wrapUpFixture(), "story", "Sam"))
    expect(b.texts).toContain("Sam")
  })

  it("draws a plain note for a quiet year", () => {
    const { ctx, texts } = fakeContext()
    drawExport(ctx, buildExportPlan(wrapUpFixture({ has_activity: false }), "poster", null))
    expect(texts).toContain("Nothing played yet")
  })
})
