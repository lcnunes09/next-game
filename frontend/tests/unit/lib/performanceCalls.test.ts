import { describe, it, expect } from "vitest"
import { isExpectedMiss, describeFailure, failureAdvice } from "@/lib/performanceCalls"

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
    expect(describeFailure("stats/x", 404)).toContain("404")
    expect(describeFailure("stats/x", 401)).toContain("API key")
    expect(describeFailure("stats/x", undefined)).toContain("timed out")
    expect(describeFailure("stats/x", 0)).toContain("timed out")
    expect(describeFailure("stats/x", 418)).toBe("stats/x (HTTP 418)")
  })
})

describe("failureAdvice", () => {
  it("only suggests backend logs when the server did not answer well", () => {
    expect(failureAdvice([500])).toContain("backend logs")
    expect(failureAdvice([undefined])).toContain("backend logs")
    expect(failureAdvice([404])).not.toContain("backend logs")
    expect(failureAdvice([401])).toContain("API key")
    expect(failureAdvice([401])).not.toContain("backend logs")
  })
})
