import { describe, it, expect } from "vitest"
import { chatErrorMessage, isRetryableChatError, MAX_CHAT_MESSAGE_CHARS } from "@/lib/chatErrors"

/** The shape ApiError carries: "API error <status>: <response body>". */
function apiError(status: number, detail: unknown) {
  const err = new Error(`API error ${status}: ${JSON.stringify({ detail })}`) as Error & { status: number }
  err.status = status
  return err
}
const coded = (status: number, code: string) => apiError(status, { code, message: "ignored wording" })

describe("chatErrorMessage", () => {
  it("picks the wording from the error code, not from the message text", () => {
    expect(chatErrorMessage(coded(503, "ai_off"))).toMatch(/turned off/i)
    expect(chatErrorMessage(coded(503, "busy"))).toMatch(/busy/i)
    expect(chatErrorMessage(coded(503, "unreachable"))).toMatch(/can't reach/i)
    expect(chatErrorMessage(coded(504, "timeout"))).toMatch(/too long/i)
  })

  it("ignores words in the message when the code says otherwise", () => {
    const err = apiError(503, { code: "unreachable", message: "AI is turned off and busy" })
    expect(chatErrorMessage(err)).toMatch(/can't reach/i)
  })

  it("tells every cause apart", () => {
    const texts = [coded(503, "ai_off"), coded(503, "busy"), coded(503, "unreachable"), coded(504, "timeout")].map(chatErrorMessage)
    expect(new Set(texts).size).toBe(4)
  })

  it("falls back on the status when there is no code", () => {
    expect(chatErrorMessage({ status: 504 })).toMatch(/too long/i)
    expect(chatErrorMessage(apiError(503, "plain text"))).toMatch(/can't reach/i)
  })

  it("explains an over-long message, with the limit, only for the length error", () => {
    const tooLong = apiError(422, [{ type: "string_too_long", loc: ["body", "message"], msg: "too long" }])
    expect(chatErrorMessage(tooLong)).toContain(String(MAX_CHAT_MESSAGE_CHARS))
    const other = apiError(422, [{ type: "missing", loc: ["body", "message"], msg: "required" }])
    expect(chatErrorMessage(other)).not.toContain(String(MAX_CHAT_MESSAGE_CHARS))
  })

  it("falls back to a neutral message and never repeats raw error text", () => {
    const text = chatErrorMessage(new Error("TypeError: failed to fetch http://internal-host:11434"))
    expect(text).not.toContain("internal-host")
    expect(text.length).toBeGreaterThan(10)
  })
})


describe("isRetryableChatError", () => {
  it("offers Try again when waiting or retrying can help", () => {
    expect(isRetryableChatError(coded(503, "busy"))).toBe(true)
    expect(isRetryableChatError(coded(503, "unreachable"))).toBe(true)
    expect(isRetryableChatError(coded(504, "timeout"))).toBe(true)
    expect(isRetryableChatError(new Error("network down"))).toBe(true)
  })

  it("does not offer it when sending the same message again cannot work", () => {
    expect(isRetryableChatError(coded(503, "ai_off"))).toBe(false)
    expect(isRetryableChatError(apiError(422, [{ type: "string_too_long", loc: ["body", "message"] }]))).toBe(false)
    expect(isRetryableChatError(apiError(422, "bad"))).toBe(false)
  })
})
