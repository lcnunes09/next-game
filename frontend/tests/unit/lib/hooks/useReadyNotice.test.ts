import { describe, it, expect, beforeEach } from "vitest"
import { act, renderHook } from "@testing-library/react"
import { useReadyNotice } from "@/lib/hooks/useReadyNotice"
import type { SyncSource, SyncStatus } from "@/lib/api"

function source(overrides: Partial<SyncSource> = {}): SyncSource {
  return {
    platform: "steam", label: "Steam", linked: true, status: "synced", game_count: 940,
    last_sync_at: "2026-12-12T10:00:00Z", error_code: null, error_detail: null, action: null, ...overrides,
  }
}
const READY: SyncStatus = {
  status: "complete", sources: [source()],
  details: { total_games: 940, details_done: 940, hltb_done: 940, state: "done", blocked_reason: null, last_progress_at: null },
}
const SYNCING: SyncStatus = { ...READY, sources: [source({ status: "syncing" })] }

describe("useReadyNotice", () => {
  beforeEach(() => localStorage.clear())

  it("shows the notice once the library is ready", () => {
    const { result, rerender } = renderHook(({ s }) => useReadyNotice(s, () => null), { initialProps: { s: SYNCING } })
    expect(result.current.notice).toBeNull()
    rerender({ s: READY })
    expect(result.current.notice?.title).toBe("Your library is ready.")
  })

  it("never shows again after Dismiss, even after a reload", () => {
    const first = renderHook(() => useReadyNotice(READY, () => null))
    act(() => first.result.current.dismiss())
    expect(first.result.current.notice).toBeNull()
    first.unmount()
    const second = renderHook(() => useReadyNotice(READY, () => null))
    expect(second.result.current.notice).toBeNull()
  })

  it("moves focus to the target after Dismiss", () => {
    const target = document.createElement("div")
    target.tabIndex = -1
    document.body.appendChild(target)
    const { result } = renderHook(() => useReadyNotice(READY, () => target))
    act(() => result.current.dismiss())
    expect(document.activeElement).toBe(target)
    target.remove()
  })
})
