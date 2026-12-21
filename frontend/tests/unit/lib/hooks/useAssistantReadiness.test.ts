/**
 * specs/model-lifecycle.md, Phase 2 "waking up" note: the UI reads the
 * backend's model status until the chat model is loaded, and gives up with a
 * clear state instead of waiting forever.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { renderHook, act } from "@testing-library/react"

const mockGetLlmStatus = vi.fn()
vi.mock("@/lib/api", () => ({
  getLlmStatus: (...args: unknown[]) => mockGetLlmStatus(...args),
}))

import { useAssistantReadiness } from "@/lib/hooks/useAssistantReadiness"

const status = (state: string) => ({ state, model: "m", expires_at: null })
const opts = { pollMs: 1000, giveUpMs: 5000 }

async function tick(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms)
  })
}

describe("useAssistantReadiness", () => {
  beforeEach(() => {
    vi.useFakeTimers()
    mockGetLlmStatus.mockReset()
  })
  afterEach(() => vi.useRealTimers())

  it("is 'ready' straight away when the model is loaded, and stops polling", async () => {
    mockGetLlmStatus.mockResolvedValue(status("loaded"))
    const { result } = renderHook(() => useAssistantReadiness(opts))
    await tick(0)
    expect(result.current).toBe("ready")
    await tick(3000)
    expect(mockGetLlmStatus).toHaveBeenCalledTimes(1)
  })

  it("is 'waking' while unloaded, then 'ready' once it loads", async () => {
    mockGetLlmStatus.mockResolvedValueOnce(status("unloaded")).mockResolvedValue(status("loaded"))
    const { result } = renderHook(() => useAssistantReadiness(opts))
    await tick(0)
    expect(result.current).toBe("waking")
    await tick(1000)
    expect(result.current).toBe("ready")
  })

  it("is 'checking' before the first answer arrives", () => {
    mockGetLlmStatus.mockReturnValue(new Promise(() => {}))
    const { result } = renderHook(() => useAssistantReadiness(opts))
    expect(result.current).toBe("checking")
  })

  it("is 'slow' when the model is still not loaded after the give-up time", async () => {
    mockGetLlmStatus.mockResolvedValue(status("unloaded"))
    const { result } = renderHook(() => useAssistantReadiness(opts))
    await tick(5500)
    expect(result.current).toBe("slow")
    const calls = mockGetLlmStatus.mock.calls.length
    await tick(5000)
    expect(mockGetLlmStatus.mock.calls.length).toBe(calls) // stopped polling
  })

  it("is 'unavailable' when Ollama cannot be reached", async () => {
    mockGetLlmStatus.mockResolvedValue(status("unavailable"))
    const { result } = renderHook(() => useAssistantReadiness(opts))
    await tick(0)
    expect(result.current).toBe("unavailable")
  })

  it("treats a failed status call as 'ready' so the note never blocks the page", async () => {
    mockGetLlmStatus.mockRejectedValue(new Error("boom"))
    const { result } = renderHook(() => useAssistantReadiness(opts))
    await tick(0)
    expect(result.current).toBe("ready")
  })

  it("does not poll after unmount", async () => {
    mockGetLlmStatus.mockResolvedValue(status("unloaded"))
    const { unmount } = renderHook(() => useAssistantReadiness(opts))
    await tick(0)
    unmount()
    const calls = mockGetLlmStatus.mock.calls.length
    await tick(3000)
    expect(mockGetLlmStatus.mock.calls.length).toBe(calls)
  })
})
