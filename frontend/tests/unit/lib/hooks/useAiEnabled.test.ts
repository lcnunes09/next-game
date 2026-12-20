/**
 * specs/model-lifecycle.md Phase 3: the AI can be turned off with
 * `next-game ai off`. The UI reads the backend's status once and hides the AI
 * features when it says "disabled". Anything unclear counts as on, so a
 * failed status call never hides a working feature.
 */
import { describe, it, expect, beforeEach } from "vitest"
import { renderHook, waitFor } from "@testing-library/react"
import { HttpResponse } from "msw"
import { server } from "../../../mocks/server"
import { mswGet } from "../../../mocks/msw-handlers"
import { useAiEnabled, resetAiEnabledCache } from "@/lib/hooks/useAiEnabled"

describe("useAiEnabled", () => {
  beforeEach(() => resetAiEnabledCache())

  it("is unknown (null) until the status arrives", () => {
    server.use(mswGet(`llm/status`, () => HttpResponse.json({ state: "unloaded", model: "m", expires_at: null })))
    const { result } = renderHook(() => useAiEnabled())
    expect(result.current).toBeNull()
  })

  it("is false when the backend reports the AI as disabled", async () => {
    server.use(mswGet(`llm/status`, () => HttpResponse.json({ state: "disabled", model: "m", expires_at: null })))
    const { result } = renderHook(() => useAiEnabled())
    await waitFor(() => expect(result.current).toBe(false))
  })

  it.each(["loaded", "unloaded", "unavailable"])("is true when the state is %s", async (state) => {
    server.use(mswGet(`llm/status`, () => HttpResponse.json({ state, model: "m", expires_at: null })))
    const { result } = renderHook(() => useAiEnabled())
    await waitFor(() => expect(result.current).toBe(true))
  })

  it("counts as on when the status call fails", async () => {
    server.use(mswGet(`llm/status`, () => new HttpResponse(null, { status: 500 })))
    const { result } = renderHook(() => useAiEnabled())
    await waitFor(() => expect(result.current).toBe(true))
  })
})
