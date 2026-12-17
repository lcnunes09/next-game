/**
 * Platform display and filter choices.
 *
 * The library is one entry per game with a source per platform, so "which
 * platforms" is a list, not a value — a game owned on Steam and Xbox has to
 * read as both.
 */
import { describe, it, expect } from "vitest"
import { PLATFORM_CONFIG, availablePlatforms, platformConfig, platformsOf } from "@/lib/platforms"
import type { UserGame } from "@/types"

const on = (...platforms: string[]) => ({ platforms }) as Pick<UserGame, "platforms">

describe("platformConfig", () => {
  it("knows the platforms the app supports", () => {
    expect(platformConfig("steam")?.label).toBe("Steam")
    expect(platformConfig("xbox")?.label).toBe("Xbox")
    expect(platformConfig("playstation")?.label).toBe("PlayStation")
    expect(platformConfig("switch")?.label).toBe("Nintendo Switch")
  })

  it("returns nothing for a platform it has no config for", () => {
    // A new backend platform must render no badge rather than crash the card.
    expect(platformConfig("nintendo")).toBeUndefined()
  })

  it("knows the specific PlayStation consoles PSN sync can report", () => {
    // See backend platforms.py's PS_CONSOLES — real per-title evidence from
    // PSNAWP's title_platform, distinct from the generic "playstation"
    // fallback above.
    expect(platformConfig("ps5")?.label).toBe("PS5")
    expect(platformConfig("ps4")?.label).toBe("PS4")
    expect(platformConfig("ps3")?.label).toBe("PS3")
    expect(platformConfig("ps_vita")?.label).toBe("PS Vita")
    expect(platformConfig("pspc")?.label).toBe("PS PC")
  })
})

describe("platform icons", () => {
  it("gives every platform a logo path", () => {
    for (const p of PLATFORM_CONFIG) {
      expect(p.icon, p.value).toMatch(/^M/)
    }
  })

  it("suffixes only the specific PlayStation consoles", () => {
    expect(platformConfig("ps5")?.suffix).toBe("5")
    expect(platformConfig("ps4")?.suffix).toBe("4")
    expect(platformConfig("ps_vita")?.suffix).toBe("Vita")
    expect(platformConfig("pspc")?.suffix).toBe("PC")
    expect(platformConfig("playstation")?.suffix).toBeUndefined()
    expect(platformConfig("steam")?.suffix).toBeUndefined()
    expect(platformConfig("xbox")?.suffix).toBeUndefined()
    expect(platformConfig("switch")?.suffix).toBeUndefined()
  })
})

describe("platformsOf", () => {
  it("reads the list off an entry", () => {
    expect(platformsOf(on("steam", "xbox"))).toEqual(["steam", "xbox"])
  })

  it("treats a missing field as none", () => {
    // Routes that do not load sources omit it; that is not an error.
    expect(platformsOf({} as Pick<UserGame, "platforms">)).toEqual([])
  })
})

describe("availablePlatforms", () => {
  it("offers only platforms the library actually contains", () => {
    // A filter for a platform you have not linked always returns nothing.
    const result = availablePlatforms([on("steam"), on("steam")])

    expect(result.map((p) => p.value)).toEqual(["steam"])
  })

  it("counts a platform that appears on any entry", () => {
    const result = availablePlatforms([on("steam"), on("xbox"), on("steam")])

    expect(result.map((p) => p.value)).toEqual(["steam", "xbox"])
  })

  it("counts both platforms of a cross-platform entry", () => {
    const result = availablePlatforms([on("steam", "xbox")])

    expect(result.map((p) => p.value)).toEqual(["steam", "xbox"])
  })

  it("shows PS4 and PS5 as distinct filters for a cross-gen game owned on both", () => {
    // A shared trophy list can report both console's activity for one
    // title — this must read as two distinct, filterable platforms, not
    // collapse into one generic "playstation" entry.
    const result = availablePlatforms([on("ps4", "ps5")])

    expect(result.map((p) => p.value)).toEqual(["ps5", "ps4"])
  })

  it("keeps a stable order regardless of what the library returns first", () => {
    const xboxFirst = availablePlatforms([on("xbox"), on("steam")])

    expect(xboxFirst.map((p) => p.value)).toEqual(["steam", "xbox"])
  })

  it("returns nothing for an empty library", () => {
    expect(availablePlatforms([])).toEqual([])
  })

  it("ignores a platform it has no config for", () => {
    expect(availablePlatforms([on("nintendo")])).toEqual([])
  })

  it("never invents a platform that is not present", () => {
    const result = availablePlatforms([on("steam")])

    expect(result).toHaveLength(1)
    expect(PLATFORM_CONFIG.length).toBeGreaterThan(1)
  })

  it("never offers the generic PlayStation bucket as a filter, even when a straggler row still carries it", () => {
    // PSN sync falls back to "playstation" when trophy data has no
    // console-specific evidence — picking a specific console always beats
    // it when available, but a straggler row can still exist. It must
    // never become a filter tab of its own; such a row stays visible under
    // "All" only.
    const result = availablePlatforms([on("playstation"), on("steam")])

    expect(result.map((p) => p.value)).toEqual(["steam"])
  })

  it("still offers ps5/ps4 filters alongside a straggler generic row", () => {
    const result = availablePlatforms([on("playstation"), on("ps5")])

    expect(result.map((p) => p.value)).toEqual(["ps5"])
  })
})
