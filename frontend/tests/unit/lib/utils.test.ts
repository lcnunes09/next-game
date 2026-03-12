/**
 * Unit tests for lib/utils.ts
 *
 * Covers: formatPlaytime, formatHltb, formatRating, getStatusLabel, scoreToPercent
 */
import { describe, it, expect } from "vitest"
import { formatPlaytime, formatHltb, formatRating, getStatusLabel, scoreToPercent } from "@/lib/utils"

describe("formatPlaytime", () => {
  it("shows minutes only when under 60", () => {
    expect(formatPlaytime(45)).toBe("45m")
  })

  it("shows whole hours when no remainder", () => {
    expect(formatPlaytime(120)).toBe("2h")
  })

  it("shows hours and minutes when both present", () => {
    expect(formatPlaytime(90)).toBe("1h 30m")
  })

  it("shows 0m for zero playtime", () => {
    expect(formatPlaytime(0)).toBe("0m")
  })
})

describe("formatHltb", () => {
  it("returns em dash for null", () => {
    expect(formatHltb(null)).toBe("—")
  })

  it("returns em dash for undefined", () => {
    expect(formatHltb(undefined)).toBe("—")
  })

  it("converts sub-hour to minutes", () => {
    expect(formatHltb(0.5)).toBe("30m")
  })

  it("formats hours with one decimal", () => {
    expect(formatHltb(25.5)).toBe("25.5h")
  })
})

describe("formatRating", () => {
  it("returns em dash for null", () => {
    expect(formatRating(null)).toBe("—")
  })

  it("formats rating as rounded /100", () => {
    expect(formatRating(87.6)).toBe("88/100")
  })
})

describe("getStatusLabel", () => {
  it.each([
    ["played",    "Played"],
    ["playing",   "Playing"],
    ["backlog",   "Backlog"],
    ["paused",    "Paused"],
    ["abandoned", "Abandoned"],
  ])('returns "%s" for status "%s"', (status, expected) => {
    expect(getStatusLabel(status)).toBe(expected)
  })

  it("returns the raw value for unknown status", () => {
    expect(getStatusLabel("custom")).toBe("custom")
  })
})

describe("scoreToPercent", () => {
  it("converts 0.87 to 87", () => {
    expect(scoreToPercent(0.87)).toBe(87)
  })

  it("converts 1.0 to 100", () => {
    expect(scoreToPercent(1.0)).toBe(100)
  })

  it("rounds correctly", () => {
    expect(scoreToPercent(0.876)).toBe(88)
  })
})
