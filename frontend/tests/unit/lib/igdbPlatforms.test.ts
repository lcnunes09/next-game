/**
 * IGDB's own platform-availability list, shown verbatim — no bucketing
 * into a smaller set of families.
 */
import { describe, it, expect } from "vitest"
import { isPlatformExclusive } from "@/lib/igdbPlatforms"

describe("isPlatformExclusive", () => {
  it("is true for a single-entry list", () => {
    expect(isPlatformExclusive(["PC (Microsoft Windows)"])).toBe(true)
  })

  it("is false for more than one entry, even within the same platform family", () => {
    expect(isPlatformExclusive(["PlayStation 4", "PlayStation 5"])).toBe(false)
  })

  it("is false for null, undefined, or empty input — never claimed without real data", () => {
    expect(isPlatformExclusive(null)).toBe(false)
    expect(isPlatformExclusive(undefined)).toBe(false)
    expect(isPlatformExclusive([])).toBe(false)
  })
})
