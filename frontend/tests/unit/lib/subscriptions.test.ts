/**
 * Subscription filter matching for the Library page.
 *
 * A game owned outright can also happen to be in a subscription catalog
 * right now — ownership already stands on its own, this is purely an extra
 * "you could also get this via Game Pass/PS Plus" signal.
 */
import { describe, it, expect } from "vitest"
import {
  SUBSCRIPTION_FILTER_CONFIG,
  gameMatchesSubscriptionFilter,
  availableSubscriptionFilters,
  isSubscriptionFilterValue,
} from "@/lib/subscriptions"

describe("gameMatchesSubscriptionFilter", () => {
  it("matches gamepass_console under the gamepass filter", () => {
    expect(gameMatchesSubscriptionFilter(["gamepass_console"], "gamepass")).toBe(true)
  })

  it("matches gamepass_pc under the gamepass filter", () => {
    expect(gameMatchesSubscriptionFilter(["gamepass_pc"], "gamepass")).toBe(true)
  })

  it("does not match gamepass_ea_play under the gamepass filter", () => {
    // EA Play stays its own distinct badge/filter concept, not folded in.
    expect(gameMatchesSubscriptionFilter(["gamepass_ea_play"], "gamepass")).toBe(false)
  })

  it("matches ps_plus under the ps_plus filter", () => {
    expect(gameMatchesSubscriptionFilter(["ps_plus"], "ps_plus")).toBe(true)
  })

  it("does not cross-match ps_plus under the gamepass filter", () => {
    expect(gameMatchesSubscriptionFilter(["ps_plus"], "gamepass")).toBe(false)
  })

  it("returns false for null/undefined sources", () => {
    expect(gameMatchesSubscriptionFilter(null, "gamepass")).toBe(false)
    expect(gameMatchesSubscriptionFilter(undefined, "ps_plus")).toBe(false)
  })

  it("returns false for an unrecognized filter value", () => {
    expect(gameMatchesSubscriptionFilter(["gamepass_console"], "steam")).toBe(false)
  })
})

describe("availableSubscriptionFilters", () => {
  it("offers nothing when no game is in any subscription catalog", () => {
    const result = availableSubscriptionFilters([{ subscription_sources: null }, { subscription_sources: [] }])
    expect(result).toEqual([])
  })

  it("offers only Game Pass when only Game Pass games are present", () => {
    const result = availableSubscriptionFilters([{ subscription_sources: ["gamepass_console"] }])
    expect(result.map((s) => s.value)).toEqual(["gamepass"])
  })

  it("offers both chips when both subscriptions are present", () => {
    const result = availableSubscriptionFilters([
      { subscription_sources: ["gamepass_pc"] },
      { subscription_sources: ["ps_plus"] },
    ])
    expect(result.map((s) => s.value)).toEqual(["gamepass", "ps_plus"])
  })

  it("never invents a chip that is not present", () => {
    const result = availableSubscriptionFilters([{ subscription_sources: ["ps_plus"] }])
    expect(result).toHaveLength(1)
    expect(SUBSCRIPTION_FILTER_CONFIG.length).toBeGreaterThan(1)
  })
})

describe("isSubscriptionFilterValue", () => {
  it("recognizes gamepass and ps_plus", () => {
    expect(isSubscriptionFilterValue("gamepass")).toBe(true)
    expect(isSubscriptionFilterValue("ps_plus")).toBe(true)
  })

  it("does not treat a real platform as a subscription", () => {
    expect(isSubscriptionFilterValue("steam")).toBe(false)
    expect(isSubscriptionFilterValue("xbox")).toBe(false)
  })

  it("does not treat an empty selection (All) as a subscription", () => {
    expect(isSubscriptionFilterValue("")).toBe(false)
  })
})
