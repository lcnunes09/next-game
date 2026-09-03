/**
 * Unit tests for lib/utils.ts
 *
 * Covers: formatPlaytime, formatHltb, formatRating, getStatusLabel, scoreToPercent, formatDaysAgo, steamLibraryCoverUrl
 */
import { describe, it, expect } from "vitest"
import { formatPlaytime, formatHltb, formatRating, getStatusLabel, scoreToPercent, formatDaysAgo, steamLibraryCoverUrl, daysSince } from "@/lib/utils"

describe("steamLibraryCoverUrl", () => {
  it("builds the deterministic portrait cover URL from a Steam appid, at the smaller (non-_2x) size", () => {
    // Confirmed live: library_600x900.jpg is a real 300x450px asset (46KB),
    // vs. library_600x900_2x.jpg's real 600x900px (126KB) — 4x the pixels
    // for a card rendered at ~150-260px wide.
    expect(steamLibraryCoverUrl(570)).toBe(
      "https://cdn.cloudflare.steamstatic.com/steam/apps/570/library_600x900.jpg"
    )
  })

  it("returns null for a non-Steam game", () => {
    expect(steamLibraryCoverUrl(null)).toBeNull()
    expect(steamLibraryCoverUrl(undefined)).toBeNull()
  })
})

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

describe("formatDaysAgo", () => {
  it("uses singular day for exactly 1", () => {
    expect(formatDaysAgo(1)).toBe("1 day ago")
  })

  it("uses plural days under a month", () => {
    expect(formatDaysAgo(14)).toBe("14 days ago")
  })

  it("switches to months at 30 days", () => {
    expect(formatDaysAgo(30)).toBe("1 month ago")
  })

  it("uses plural months under a year", () => {
    expect(formatDaysAgo(90)).toBe("3 months ago")
  })

  it("switches to years at 365 days", () => {
    expect(formatDaysAgo(365)).toBe("1 year ago")
  })

  it("uses plural years for multi-year gaps", () => {
    expect(formatDaysAgo(800)).toBe("2 years ago")
  })
})

describe("daysSince", () => {
  it("computes whole days elapsed for a naive UTC timestamp (no Z suffix)", () => {
    const tenDaysAgo = new Date(Date.now() - 10 * 86400000).toISOString().replace("Z", "")
    expect(daysSince(tenDaysAgo)).toBe(10)
  })

  it("computes whole days elapsed for an already-tz-qualified timestamp", () => {
    const fiveDaysAgo = new Date(Date.now() - 5 * 86400000).toISOString()
    expect(daysSince(fiveDaysAgo)).toBe(5)
  })

  it("never returns a negative number for a timestamp in the future", () => {
    const tomorrow = new Date(Date.now() + 86400000).toISOString()
    expect(daysSince(tomorrow)).toBe(0)
  })
})
