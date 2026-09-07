/**
 * IGDB's own platform-availability vocabulary, normalized into a small
 * canonical set distinct from lib/platforms.ts's ownership-evidence badges.
 */
import { describe, it, expect } from "vitest"
import { availabilityFamilies, isPlatformExclusive, platformFamily } from "@/lib/igdbPlatforms"

describe("platformFamily", () => {
  it("maps real IGDB platform-name variants to a canonical family", () => {
    expect(platformFamily("PC (Microsoft Windows)")).toBe("pc")
    expect(platformFamily("Mac")).toBe("pc")
    expect(platformFamily("Linux")).toBe("pc")
    expect(platformFamily("PlayStation 5")).toBe("playstation")
    expect(platformFamily("PlayStation 4")).toBe("playstation")
    expect(platformFamily("Xbox Series X|S")).toBe("xbox")
    expect(platformFamily("Xbox One")).toBe("xbox")
    expect(platformFamily("Nintendo Switch")).toBe("switch")
  })

  it("falls back to other for a name it doesn't recognize", () => {
    expect(platformFamily("Wii")).toBe("other")
    expect(platformFamily("iOS")).toBe("other")
  })
})

describe("availabilityFamilies", () => {
  it("dedupes multiple entries in the same family", () => {
    expect(availabilityFamilies(["PlayStation 4", "PlayStation 5"])).toEqual(["playstation"])
  })

  it("returns families in a stable display order regardless of input order", () => {
    expect(availabilityFamilies(["Xbox One", "PC (Microsoft Windows)", "PlayStation 5"])).toEqual([
      "pc",
      "playstation",
      "xbox",
    ])
  })

  it("returns an empty list for null, undefined, or empty input", () => {
    expect(availabilityFamilies(null)).toEqual([])
    expect(availabilityFamilies(undefined)).toEqual([])
    expect(availabilityFamilies([])).toEqual([])
  })
})

describe("isPlatformExclusive", () => {
  it("is true when every entry falls into one family", () => {
    expect(isPlatformExclusive(["PlayStation 4", "PlayStation 5"])).toBe(true)
  })

  it("is false when more than one family is present", () => {
    expect(isPlatformExclusive(["PC (Microsoft Windows)", "PlayStation 5"])).toBe(false)
  })

  it("is false for null, undefined, or empty input — never claimed without real data", () => {
    expect(isPlatformExclusive(null)).toBe(false)
    expect(isPlatformExclusive(undefined)).toBe(false)
    expect(isPlatformExclusive([])).toBe(false)
  })
})
