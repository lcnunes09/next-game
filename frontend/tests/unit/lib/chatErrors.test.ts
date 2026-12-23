import { describe, it, expect } from "vitest"
import { chatErrorMessage, MAX_CHAT_MESSAGE_CHARS } from "@/lib/chatErrors"

function apiError(status: number, detail: string) {
  const err = new Error(`API error ${status}: ${JSON.stringify({ detail })}`) as Error & { status: number }
  err.status = status
  return err
}

describe("chatErrorMessage", () => {
  it("says the AI is turned off when the backend says so", () => {
    expect(chatErrorMessage(apiError(503, "AI is turned off."))).toMatch(/turned off/i)
  })

  it("tells a busy assistant apart from an unreachable one", () => {
    const busy = chatErrorMessage(apiError(503, "The AI assistant is busy right now — try again in a moment."))
    const down = chatErrorMessage(apiError(503, "The assistant can't be reached right now. Make sure it is running, then try again."))
    expect(busy).toMatch(/busy/i)
    expect(down).toMatch(/can't reach/i)
    expect(busy).not.toEqual(down)
  })

  it("explains a timeout", () => {
    expect(chatErrorMessage(apiError(504, "The assistant took too long to answer."))).toMatch(/too long/i)
  })

  it("explains an over-long message with the limit", () => {
    expect(chatErrorMessage(apiError(422, "x"))).toContain(String(MAX_CHAT_MESSAGE_CHARS))
  })

  it("falls back to a neutral message and never repeats raw error text", () => {
    const text = chatErrorMessage(new Error("TypeError: failed to fetch http://internal-host:11434"))
    expect(text).not.toContain("internal-host")
    expect(text.length).toBeGreaterThan(10)
  })
})
