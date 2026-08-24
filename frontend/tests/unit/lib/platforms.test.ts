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
  })

  it("returns nothing for a platform it has no config for", () => {
    // A new backend platform must render no badge rather than crash the card.
    expect(platformConfig("nintendo")).toBeUndefined()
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
})
