import { describe, it, expect } from "vitest"
import { isExpectedMiss, describeFailure } from "@/lib/performanceCalls"

describe("isExpectedMiss", () => {
  it("treats a 404 on a game's review lookup as normal (no review written yet)", () => {
    expect(isExpectedMiss("reviews/game/2156", 404)).toBe(true)
    expect(isExpectedMiss("reviews/game/2156?x=1", 404)).toBe(true)
  })
  it("does not hide server errors on that endpoint", () => {
    expect(isExpectedMiss("reviews/game/2156", 500)).toBe(false)
    expect(isExpectedMiss("reviews/game/2156", undefined)).toBe(false)
  })
  it("does not hide 404s elsewhere", () => {
    expect(isExpectedMiss("stats/summary", 404)).toBe(false)
    expect(isExpectedMiss("reviews/game/abc", 404)).toBe(false)
    expect(isExpectedMiss("reviews", 404)).toBe(false)
  })
})

describe("describeFailure", () => {
  it("names the call and the likely cause", () => {
    expect(describeFailure("stats/x", 500)).toBe("stats/x (server error 500)")
    expect(describeFailure("stats/x", 404)).toBe("stats/x (404 not found)")
    expect(describeFailure("stats/x", 401)).toContain("sign in again")
    expect(describeFailure("stats/x", undefined)).toContain("timed out")
    expect(describeFailure("stats/x", 0)).toContain("timed out")
    expect(describeFailure("stats/x", 418)).toBe("stats/x (HTTP 418)")
  })
})
