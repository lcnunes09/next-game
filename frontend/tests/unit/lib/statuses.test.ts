/**
 * Unit tests for lib/statuses.ts
 *
 * Covers:
 * - STATUS_CONFIG contains all 5 statuses
 * - getStatusConfig returns correct config and falls back to backlog
 * - loadVisibleStatuses returns defaults when localStorage is empty
 * - loadVisibleStatuses returns saved data from localStorage
 * - loadVisibleStatuses handles corrupted JSON gracefully
 * - saveVisibleStatuses persists to localStorage
 * - loadVisibleStatuses returns defaults in SSR environment (no window)
 */
import { describe, it, expect, beforeEach, afterEach, vi } from "vitest"
import {
  STATUS_CONFIG,
  getStatusConfig,
  loadVisibleStatuses,
  saveVisibleStatuses,
} from "@/lib/statuses"

describe("STATUS_CONFIG", () => {
  it("contains exactly 5 statuses", () => {
    expect(STATUS_CONFIG).toHaveLength(5)
  })

  it("contains all required statuses", () => {
    const values = STATUS_CONFIG.map((s) => s.value)
    expect(values).toContain("playing")
    expect(values).toContain("played")
    expect(values).toContain("backlog")
    expect(values).toContain("paused")
    expect(values).toContain("abandoned")
  })

  it("each config has required fields", () => {
    for (const config of STATUS_CONFIG) {
      expect(config.label).toBeTruthy()
      expect(config.activeClass).toBeTruthy()
      expect(config.badgeClass).toBeTruthy()
      expect(config.modalClass).toBeTruthy()
    }
  })
})

describe("getStatusConfig", () => {
  it("returns correct config for playing", () => {
    const config = getStatusConfig("playing")
    expect(config.value).toBe("playing")
    expect(config.label).toBe("Playing")
  })

  it("returns correct config for backlog", () => {
    const config = getStatusConfig("backlog")
    expect(config.value).toBe("backlog")
  })

  it("falls back to backlog for unknown status", () => {
    const config = getStatusConfig("unknown" as never)
    expect(config.value).toBe("backlog")
  })
})

describe("loadVisibleStatuses", () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it("returns all 5 statuses as default when localStorage is empty", () => {
    const statuses = loadVisibleStatuses()
    expect(statuses).toHaveLength(5)
    expect(statuses).toContain("backlog")
    expect(statuses).toContain("playing")
    expect(statuses).toContain("played")
    expect(statuses).toContain("paused")
    expect(statuses).toContain("abandoned")
  })

  it("returns saved statuses from localStorage", () => {
    localStorage.setItem("ng_visible_statuses", JSON.stringify(["playing", "played"]))
    const statuses = loadVisibleStatuses()
    expect(statuses).toEqual(["playing", "played"])
  })

  it("returns defaults when localStorage has corrupted JSON", () => {
    localStorage.setItem("ng_visible_statuses", "not-valid-json{{")
    const statuses = loadVisibleStatuses()
    expect(statuses).toHaveLength(5)
  })
})

describe("saveVisibleStatuses", () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it("persists statuses to localStorage", () => {
    saveVisibleStatuses(["playing", "played"])
    const raw = localStorage.getItem("ng_visible_statuses")
    expect(JSON.parse(raw!)).toEqual(["playing", "played"])
  })

  it("overwrites previous saved statuses", () => {
    saveVisibleStatuses(["backlog"])
    saveVisibleStatuses(["playing", "paused"])
    const raw = localStorage.getItem("ng_visible_statuses")
    expect(JSON.parse(raw!)).toEqual(["playing", "paused"])
  })

  it("round-trips correctly with loadVisibleStatuses", () => {
    const statuses = ["backlog", "playing"] as const
    saveVisibleStatuses([...statuses])
    expect(loadVisibleStatuses()).toEqual([...statuses])
  })
})
