/**
 * Unit tests for lib/utils.ts
 *
 * Covers: formatPlaytime, formatHltb, formatRating, getStatusLabel, scoreToPercent, formatDaysAgo, steamLibraryCoverUrl, runBounded
 */
import { describe, it, expect, vi } from "vitest"
import { formatPlaytime, formatHltb, formatRating, getStatusLabel, scoreToPercent, formatDaysAgo, steamLibraryCoverUrl, daysSince, daysUntil, formatDaysUntil, isFutureDate, runBounded, isUsableLandscapeArtwork, coverThumbSrcs, landscapeCoverSrcs, heroImageSrcs } from "@/lib/utils"
import { makeGame } from "../../fixtures/factories"

describe("runBounded", () => {
  it("runs fn for every item", async () => {
    const seen: number[] = []
    await runBounded([1, 2, 3, 4, 5], 2, async (n) => {
      seen.push(n)
    })
    expect(seen.sort()).toEqual([1, 2, 3, 4, 5])
  })

  it("never has more than `concurrency` calls in flight at once", async () => {
    let inFlight = 0
    let maxInFlight = 0
    await runBounded([1, 2, 3, 4, 5, 6], 2, async () => {
      inFlight++
      maxInFlight = Math.max(maxInFlight, inFlight)
      await new Promise((resolve) => setTimeout(resolve, 5))
      inFlight--
    })
    expect(maxInFlight).toBeLessThanOrEqual(2)
  })

  it("does not let one failure stop the rest of the batch", async () => {
    const seen: number[] = []
    await runBounded([1, 2, 3], 2, async (n) => {
      if (n === 2) throw new Error("boom")
      seen.push(n)
    })
    expect(seen.sort()).toEqual([1, 3])
  })

  it("resolves immediately for an empty list", async () => {
    const fn = vi.fn()
    await runBounded([], 3, fn)
    expect(fn).not.toHaveBeenCalled()
  })

  it("caps concurrency at the item count when there are fewer items than the limit", async () => {
    const fn = vi.fn().mockResolvedValue(undefined)
    await runBounded([1], 5, fn)
    expect(fn).toHaveBeenCalledTimes(1)
  })
})

describe("steamLibraryCoverUrl", () => {
  it("builds the deterministic portrait cover URL from a Steam appid, at the smaller (non-_2x) size", () => {
    // library_600x900.jpg is a real 300x450px asset (46KB), vs.
    // library_600x900_2x.jpg's real 600x900px (126KB) — 4x the pixels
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

describe("isUsableLandscapeArtwork", () => {
  it("accepts a real widescreen aspect ratio (1920x1080)", () => {
    expect(isUsableLandscapeArtwork(1920, 1080)).toBe(true)
  })

  it("accepts a moderately wide aspect ratio just at the threshold", () => {
    expect(isUsableLandscapeArtwork(1300, 1000)).toBe(true)
  })

  it("rejects a near-square aspect ratio just under the threshold", () => {
    // Ingest only guarantees width > height; a wide card box needs a
    // real landscape ratio.
    expect(isUsableLandscapeArtwork(1000, 900)).toBe(false)
  })

  it("rejects a portrait aspect ratio, if one ever slipped past the backend filter", () => {
    expect(isUsableLandscapeArtwork(800, 1200)).toBe(false)
  })

  it("defaults to usable when dimensions are missing — never invents suspicion from absent data", () => {
    // Most of the catalog predates igdb_artwork_width/height (not
    // backfilled) — this must not regress every legacy row to a placeholder.
    expect(isUsableLandscapeArtwork(null, null)).toBe(true)
    expect(isUsableLandscapeArtwork(undefined, undefined)).toBe(true)
    expect(isUsableLandscapeArtwork(1920, null)).toBe(true)
    expect(isUsableLandscapeArtwork(null, 1080)).toBe(true)
  })

  it("defaults to usable when a dimension is zero (never a real image)", () => {
    expect(isUsableLandscapeArtwork(0, 0)).toBe(true)
  })
})

describe("coverThumbSrcs", () => {
  it("prefers Steam's portrait cover over everything else when a steam_appid is present", () => {
    const game = makeGame({
      igdb_cover_url: "https://images.igdb.com/igdb/image/upload/t_cover_big/cover.jpg",
      igdb_artwork_url: "https://images.igdb.com/igdb/image/upload/t_1080p/art.jpg",
      igdb_artwork_width: 1920, igdb_artwork_height: 1080,
      header_image: "https://cdn.example.com/header.jpg",
    })
    const srcs = coverThumbSrcs(1245620, game)
    expect(srcs[0]).toBe("https://cdn.cloudflare.steamstatic.com/steam/apps/1245620/library_600x900.jpg")
  })

  it("falls to igdb_cover_url when there is no steam_appid", () => {
    const game = makeGame({
      steam_appid: null,
      igdb_cover_url: "https://images.igdb.com/igdb/image/upload/t_cover_big/cover.jpg",
      igdb_artwork_url: "https://images.igdb.com/igdb/image/upload/t_1080p/art.jpg",
    })
    const srcs = coverThumbSrcs(null, game).filter(Boolean)
    expect(srcs[0]).toBe("https://images.igdb.com/igdb/image/upload/t_cover_big/cover.jpg")
  })

  it("falls to a usable landscape igdb_artwork_url when there is no portrait cover of any kind", () => {
    const game = makeGame({
      steam_appid: null,
      igdb_cover_url: null,
      igdb_artwork_url: "https://images.igdb.com/igdb/image/upload/t_1080p/art.jpg",
      igdb_artwork_width: 1920, igdb_artwork_height: 1080,
    })
    const srcs = coverThumbSrcs(null, game).filter(Boolean)
    expect(srcs[0]).toBe("https://images.igdb.com/igdb/image/upload/t_1080p/art.jpg")
  })

  it("skips a landscape igdb_artwork_url with a bad aspect ratio", () => {
    const game = makeGame({
      steam_appid: null,
      igdb_cover_url: null,
      igdb_artwork_url: "https://images.igdb.com/igdb/image/upload/t_1080p/near-square.jpg",
      igdb_artwork_width: 1000, igdb_artwork_height: 900,
      header_image: "https://cdn.example.com/header.jpg",
    })
    const srcs = coverThumbSrcs(null, game).filter(Boolean)
    expect(srcs[0]).toBe("https://cdn.example.com/header.jpg")
  })

  it("prefers the caller's own item-level header image over the game's", () => {
    const game = makeGame({
      steam_appid: null, igdb_cover_url: null, igdb_artwork_url: null,
      header_image: "https://cdn.example.com/game-header.jpg",
    })
    const srcs = coverThumbSrcs(null, game, "https://cdn.example.com/item-header.jpg").filter(Boolean)
    expect(srcs[0]).toBe("https://cdn.example.com/item-header.jpg")
  })

  it("returns only nulls/undefined when the game has no image source at all", () => {
    const game = makeGame({ steam_appid: null, igdb_cover_url: null, igdb_artwork_url: null, header_image: null })
    const srcs = coverThumbSrcs(null, game)
    expect(srcs.filter(Boolean)).toEqual([])
  })

  it("handles a null/undefined game gracefully", () => {
    expect(coverThumbSrcs(null, null).filter(Boolean)).toEqual([])
    expect(coverThumbSrcs(570, undefined).filter(Boolean)).toEqual([
      "https://cdn.cloudflare.steamstatic.com/steam/apps/570/library_600x900.jpg",
    ])
  })
})

describe("landscapeCoverSrcs", () => {
  it("leads with header_image, then a usable IGDB artwork, then IGDB's cover", () => {
    const game = makeGame({
      header_image: "https://cdn.example.com/header.jpg",
      igdb_artwork_url: "https://images.igdb.com/art.jpg",
      igdb_artwork_width: 1920, igdb_artwork_height: 1080,
      igdb_cover_url: "https://images.igdb.com/cover.jpg",
    })
    expect(landscapeCoverSrcs(game)).toEqual([
      "https://cdn.example.com/header.jpg",
      "https://images.igdb.com/art.jpg",
      "https://images.igdb.com/cover.jpg",
    ])
  })

  it("skips an IGDB artwork with a bad aspect ratio", () => {
    const game = makeGame({
      header_image: null,
      igdb_artwork_url: "https://images.igdb.com/near-square.jpg",
      igdb_artwork_width: 1000, igdb_artwork_height: 900,
      igdb_cover_url: null,
    })
    expect(landscapeCoverSrcs(game).filter(Boolean)).toEqual([])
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

describe("daysUntil", () => {
  // +1 minute of buffer on top of the whole-days mark: daysUntil floors a
  // delta computed from a FRESH Date.now() call inside the function, which
  // is always some real (if tiny) elapsed ms after this snapshot — for a
  // future date that subtracts from the remaining delta, so an exact N-day
  // mark can floor down to N-1 depending on real test execution overhead.
  // daysSince's own sibling tests don't need this (elapsed time there only
  // adds to an already-past mark, which floor can't cross downward).
  it("computes whole days remaining for a naive UTC timestamp (no Z suffix)", () => {
    const tenDaysFromNow = new Date(Date.now() + 10 * 86400000 + 60000).toISOString().replace("Z", "")
    expect(daysUntil(tenDaysFromNow)).toBe(10)
  })

  it("computes whole days remaining for an already-tz-qualified timestamp", () => {
    const fiveDaysFromNow = new Date(Date.now() + 5 * 86400000 + 60000).toISOString()
    expect(daysUntil(fiveDaysFromNow)).toBe(5)
  })

  it("never returns a negative number for a timestamp in the past", () => {
    const yesterday = new Date(Date.now() - 86400000).toISOString()
    expect(daysUntil(yesterday)).toBe(0)
  })
})

describe("formatDaysUntil", () => {
  it("uses 'today' for 0 days", () => {
    expect(formatDaysUntil(0)).toBe("today")
  })

  it("uses 'tomorrow' for 1 day", () => {
    expect(formatDaysUntil(1)).toBe("tomorrow")
  })

  it("uses 'in N days' under two weeks", () => {
    expect(formatDaysUntil(10)).toBe("in 10 days")
  })

  it("switches to weeks under two months", () => {
    expect(formatDaysUntil(21)).toBe("in 3 weeks")
  })

  it("switches to months at two months", () => {
    expect(formatDaysUntil(90)).toBe("in 3 months")
  })
})

describe("isFutureDate", () => {
  it("is true for a timestamp in the future", () => {
    const tomorrow = new Date(Date.now() + 86400000).toISOString()
    expect(isFutureDate(tomorrow)).toBe(true)
  })

  it("is false for a timestamp in the past", () => {
    const yesterday = new Date(Date.now() - 86400000).toISOString()
    expect(isFutureDate(yesterday)).toBe(false)
  })

  it("works for a naive UTC timestamp with no Z suffix", () => {
    const tomorrow = new Date(Date.now() + 86400000).toISOString().replace("Z", "")
    expect(isFutureDate(tomorrow)).toBe(true)
  })
})

describe("heroImageSrcs", () => {
  it("leads with a usable IGDB artwork, then header_image, then IGDB's cover", () => {
    const game = makeGame({
      header_image: "https://cdn.example.com/header.jpg",
      igdb_artwork_url: "https://images.igdb.com/art.jpg",
      igdb_artwork_width: 1920, igdb_artwork_height: 1080,
      igdb_cover_url: "https://images.igdb.com/cover.jpg",
    })
    expect(heroImageSrcs(game)).toEqual([
      "https://images.igdb.com/art.jpg",
      "https://cdn.example.com/header.jpg",
      "https://images.igdb.com/cover.jpg",
    ])
  })

  it("skips an IGDB artwork with a bad aspect ratio", () => {
    const game = makeGame({
      header_image: null,
      igdb_artwork_url: "https://images.igdb.com/near-square.jpg",
      igdb_artwork_width: 1000, igdb_artwork_height: 900,
      igdb_cover_url: null,
    })
    expect(heroImageSrcs(game).filter(Boolean)).toEqual([])
  })
})
