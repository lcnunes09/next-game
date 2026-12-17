/**
 * specs/model-lifecycle.md Phase 2: the chat model unloads when idle, so the
 * UI asks it to get ready when the user is about to use it. These tests pin
 * the throttle: one request per window, never an error for the caller.
 */
import { describe, it, expect, vi } from "vitest"
import { HttpResponse } from "msw"
import { server } from "../../mocks/server"
import { mswPost } from "../../mocks/msw-handlers"
import { createWarmupThrottle } from "@/lib/assistantWarmup"
import { warmAssistant } from "@/lib/api"

describe("warmAssistant", () => {
  it("POSTs to the warm endpoint", async () => {
    const hit = vi.fn()
    server.use(
      mswPost(`llm/warm`, () => {
        hit()
        return HttpResponse.json({ status: "warming" }, { status: 202 })
      })
    )
    await warmAssistant()
    expect(hit).toHaveBeenCalledOnce()
  })
})

describe("createWarmupThrottle", () => {
  it("sends on the first call", () => {
    const send = vi.fn().mockResolvedValue(undefined)
    const warm = createWarmupThrottle(send, 60_000, () => 0)
    warm()
    expect(send).toHaveBeenCalledOnce()
  })

  it("skips calls inside the window", () => {
    const send = vi.fn().mockResolvedValue(undefined)
    let now = 0
    const warm = createWarmupThrottle(send, 60_000, () => now)
    warm()
    now = 59_999
    warm()
    expect(send).toHaveBeenCalledOnce()
  })

  it("sends again once the window has passed", () => {
    const send = vi.fn().mockResolvedValue(undefined)
    let now = 0
    const warm = createWarmupThrottle(send, 60_000, () => now)
    warm()
    now = 60_000
    warm()
    expect(send).toHaveBeenCalledTimes(2)
  })

  it("swallows a failed request so a page never breaks over a warm-up", async () => {
    const send = vi.fn().mockRejectedValue(new Error("backend down"))
    const warm = createWarmupThrottle(send, 60_000, () => 0)
    expect(() => warm()).not.toThrow()
    // Let the rejected promise settle; an unhandled rejection would fail the run.
    await Promise.resolve()
  })

  it("ignores event arguments, so it can be passed straight to onFocus", () => {
    const send = vi.fn().mockResolvedValue(undefined)
    const warm = createWarmupThrottle(send, 60_000, () => 0)
    ;(warm as (e: unknown) => void)({ type: "focus" })
    expect(send).toHaveBeenCalledWith()
  })
})
