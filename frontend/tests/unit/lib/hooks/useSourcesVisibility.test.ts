import { describe, it, expect, beforeEach } from "vitest"
import { act, renderHook } from "@testing-library/react"
import { useSourcesVisibility } from "@/lib/hooks/useSourcesVisibility"
import type { SyncSource, SyncStatus } from "@/lib/api"

function source(overrides: Partial<SyncSource> = {}): SyncSource {
  return {
    platform: "steam", label: "Steam", linked: true, status: "synced", game_count: 10,
    last_sync_at: "2026-12-12T10:00:00Z", error_code: null, error_detail: null, action: null, ...overrides,
  }
}
const status = (s: SyncSource[]): SyncStatus => ({
  status: "complete", sources: s,
  details: { total_games: 10, details_done: 10, hltb_done: 10, state: "done", blocked_reason: null, last_progress_at: null },
})
const NOW = Date.parse("2026-12-12T12:00:00Z")
const OK = status([source()])
const FAILING = status([source({ status: "needs_attention", error_code: "sync_failed" })])

describe("useSourcesVisibility", () => {
  beforeEach(() => localStorage.clear())

  it("is hidden by default when everything is quiet", () => {
    const { result } = renderHook(() => useSourcesVisibility(OK, NOW))
    expect(result.current.visible).toBe(false)
  })

  it("is shown by default while a source fails, with a danger dot", () => {
    const { result } = renderHook(() => useSourcesVisibility(FAILING, NOW))
    expect(result.current.visible).toBe(true)
    expect(result.current.dot?.level).toBe("danger")
  })

  it("is shown by default with an amber dot when a source is outdated", () => {
    const old = status([source({ last_sync_at: "2026-12-01T10:00:00Z" })])
    const { result } = renderHook(() => useSourcesVisibility(old, NOW))
    expect(result.current.visible).toBe(true)
    expect(result.current.dot).toEqual({ level: "warning", reason: "1 source outdated" })
  })

  it("toggles and remembers the choice for the next visit", () => {
    const first = renderHook(() => useSourcesVisibility(OK, NOW))
    act(() => first.result.current.toggle())
    expect(first.result.current.visible).toBe(true)
    expect(localStorage.getItem("ng_sources_hidden")).toBe("0")
    first.unmount()

    const second = renderHook(() => useSourcesVisibility(OK, NOW))
    expect(second.result.current.visible).toBe(true)
  })

  it("opens by itself for an error although hidden was remembered, storing nothing", () => {
    localStorage.setItem("ng_sources_hidden", "1")
    const { result } = renderHook(() => useSourcesVisibility(FAILING, NOW))
    expect(result.current.visible).toBe(true)
    expect(localStorage.getItem("ng_sources_hidden")).toBe("1")
  })

  it("lets the owner hide the card during an error, until the failing set changes", () => {
    const { result, rerender } = renderHook(({ s }) => useSourcesVisibility(s, NOW), { initialProps: { s: FAILING } })
    act(() => result.current.toggle())
    expect(result.current.visible).toBe(false)

    const other = status([source({ status: "needs_attention", error_code: "steam_profile_private" })])
    rerender({ s: other })
    expect(result.current.visible).toBe(true)
  })

  it("applies the remembered choice again once the problem clears", () => {
    localStorage.setItem("ng_sources_hidden", "1")
    const { result, rerender } = renderHook(({ s }) => useSourcesVisibility(s, NOW), { initialProps: { s: FAILING } })
    expect(result.current.visible).toBe(true)
    rerender({ s: OK })
    expect(result.current.visible).toBe(false)
  })

  it("stays shown while the ready notice is up, then hides once it is dismissed", () => {
    const { result, rerender } = renderHook(({ pending }) => useSourcesVisibility(OK, NOW, pending), {
      initialProps: { pending: true },
    })
    expect(result.current.visible).toBe(true)
    rerender({ pending: false })
    expect(result.current.visible).toBe(false)
  })
})
