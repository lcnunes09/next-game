import { describe, it, expect } from "vitest"
import {
  calendarWeeks,
  cloudSizes,
  formatHours,
  badgeLabel,
  STATUS_LABEL,
  CARD_TITLES,
  WRAP_UP_PLATFORMS,
} from "@/lib/wrapUp"

describe("formatHours", () => {
  it("drops a trailing .0 and groups thousands", () => {
    expect(formatHours(12)).toBe("12")
    expect(formatHours(12.5)).toBe("12.5")
    expect(formatHours(1234.4)).toBe("1,234.4")
  })
})

describe("labels", () => {
  it("names every status and every card, and the four platforms", () => {
    expect(Object.keys(STATUS_LABEL).sort()).toEqual(["available", "needs_data", "no_data", "partial"])
    expect(Object.keys(CARD_TITLES)).toHaveLength(12)
    expect(WRAP_UP_PLATFORMS.map((p) => p.value)).toEqual(["playstation", "xbox", "steam", "nintendo"])
  })
})

describe("badgeLabel", () => {
  const base = { id: "ratings", note: "n", data: {} } as never
  it("shows what the card covers instead of a fixed word", () => {
    const covered = { unit: "games", covered: 12, total: 14, text: "12 of 14 games rated" }
    expect(badgeLabel({ ...(base as object), status: "partial", coverage: covered } as never)).toBe("12 of 14 games rated")
  })
  it("never prints Complete without the numbers behind it", () => {
    expect(badgeLabel({ ...(base as object), status: "available" } as never)).toBe("Partial")
  })
  it("says Complete only for an available card, with its coverage", () => {
    expect(badgeLabel({ ...(base as object), status: "available", coverage: { unit: "games", covered: 9, total: 10, text: "9 of 10 games rated" } } as never)).toBe("Complete · 9 of 10 games rated")
  })
  it("falls back to the status word without coverage", () => {
    expect(badgeLabel({ ...(base as object), status: "partial" } as never)).toBe("Partial")
    expect(badgeLabel({ ...(base as object), status: "no_data" } as never)).toBe("No data yet")
  })
})

describe("calendarWeeks", () => {
  it("lays the year out in Monday-first weeks with padding", () => {
    // 2026-01-01 is a Thursday: the first week has three empty cells before it.
    const weeks = calendarWeeks(2026, {})
    expect(weeks[0].slice(0, 3)).toEqual([null, null, null])
    expect(weeks[0][3]?.date).toBe("2026-01-01")
    const days = weeks.flat().filter(Boolean)
    expect(days).toHaveLength(365)
    expect(days.at(-1)?.date).toBe("2026-12-31")
  })

  it("scales the level from the busiest day, with zero staying empty", () => {
    const weeks = calendarWeeks(2026, { "2026-01-05": 1, "2026-01-06": 10 })
    const cells = Object.fromEntries(weeks.flat().filter(Boolean).map((c) => [c!.date, c!]))
    expect(cells["2026-01-02"].level).toBe(0)
    expect(cells["2026-01-05"].level).toBe(1)
    expect(cells["2026-01-06"].level).toBe(4)
  })

  it("handles a leap year", () => {
    expect(calendarWeeks(2024, {}).flat().filter(Boolean)).toHaveLength(366)
  })
})

describe("cloudSizes", () => {
  it("sizes the heaviest word largest and keeps every size in range", () => {
    const sizes = cloudSizes([{ word: "a", weight: 10 }, { word: "b", weight: 1 }])
    expect(sizes[0]).toBeGreaterThan(sizes[1])
    expect(Math.min(...sizes)).toBeGreaterThanOrEqual(0.9)
    expect(Math.max(...sizes)).toBeLessThanOrEqual(2.6)
  })

  it("does not divide by zero for one word", () => {
    expect(cloudSizes([{ word: "a", weight: 0 }])).toEqual([0.9])
  })
})
