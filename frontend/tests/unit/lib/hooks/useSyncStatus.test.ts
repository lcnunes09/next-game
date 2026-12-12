import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { act, renderHook } from "@testing-library/react"
import { useSyncStatus } from "@/lib/hooks/useSyncStatus"
import * as api from "@/lib/api"
import type { SyncStatus } from "@/lib/api"

vi.mock("@/lib/api")

const BUSY: SyncStatus = {
  status: "syncing",
  sources: [{
    platform: "steam", label: "Steam", linked: true, status: "syncing", game_count: 10,
    last_sync_at: null, error_code: null, error_detail: null, action: null,
  }],
  details: { total_games: 10, details_done: 0, hltb_done: 0, state: "running", blocked_reason: null, last_progress_at: null },
}
const IDLE: SyncStatus = {
  status: "complete",
  sources: [{ ...BUSY.sources![0], status: "synced" }],
  details: { ...BUSY.details!, details_done: 10, state: "done" },
}

describe("useSyncStatus", () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.clearAllMocks()
  })
  afterEach(() => vi.useRealTimers())

  it("polls every few seconds while busy and stops once idle", async () => {
    vi.mocked(api.getSyncStatus)
      .mockResolvedValueOnce(BUSY)
      .mockResolvedValueOnce(BUSY)
      .mockResolvedValue(IDLE)
    const { result } = renderHook(() => useSyncStatus(5000))
    await act(async () => {})
    expect(api.getSyncStatus).toHaveBeenCalledTimes(1)
    expect(result.current.status).toEqual(BUSY)

    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    expect(api.getSyncStatus).toHaveBeenCalledTimes(2)

    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    expect(api.getSyncStatus).toHaveBeenCalledTimes(3)
    expect(result.current.status).toEqual(IDLE)

    await act(async () => { await vi.advanceTimersByTimeAsync(30000) })
    expect(api.getSyncStatus).toHaveBeenCalledTimes(3)
  })

  it("does not poll when the first status is idle", async () => {
    vi.mocked(api.getSyncStatus).mockResolvedValue(IDLE)
    renderHook(() => useSyncStatus(5000))
    await act(async () => { await vi.advanceTimersByTimeAsync(20000) })
    expect(api.getSyncStatus).toHaveBeenCalledTimes(1)
  })

  it("starts polling again after refresh finds new work", async () => {
    vi.mocked(api.getSyncStatus).mockResolvedValueOnce(IDLE).mockResolvedValue(BUSY)
    const { result } = renderHook(() => useSyncStatus(5000))
    await act(async () => {})
    await act(async () => { await result.current.refresh() })
    expect(api.getSyncStatus).toHaveBeenCalledTimes(2)
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    expect(api.getSyncStatus).toHaveBeenCalledTimes(3)
  })

  it("keeps the last status when a poll fails", async () => {
    vi.mocked(api.getSyncStatus).mockResolvedValueOnce(BUSY).mockRejectedValue(new Error("offline"))
    const { result } = renderHook(() => useSyncStatus(5000))
    await act(async () => {})
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    expect(result.current.status).toEqual(BUSY)
  })

  it("stops polling on unmount", async () => {
    vi.mocked(api.getSyncStatus).mockResolvedValue(BUSY)
    const { unmount } = renderHook(() => useSyncStatus(5000))
    await act(async () => {})
    unmount()
    await act(async () => { await vi.advanceTimersByTimeAsync(20000) })
    expect(api.getSyncStatus).toHaveBeenCalledTimes(1)
  })

  it("skips a tick while the previous request is still pending", async () => {
    let resolveSlow: (s: SyncStatus) => void = () => {}
    vi.mocked(api.getSyncStatus)
      .mockResolvedValueOnce(BUSY)
      .mockImplementationOnce(() => new Promise<SyncStatus>((r) => { resolveSlow = r }))
      .mockResolvedValue(BUSY)
    renderHook(() => useSyncStatus(5000))
    await act(async () => {})
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    expect(api.getSyncStatus).toHaveBeenCalledTimes(2)

    await act(async () => { await vi.advanceTimersByTimeAsync(15000) })
    expect(api.getSyncStatus).toHaveBeenCalledTimes(2)

    await act(async () => { resolveSlow(BUSY) })
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    expect(api.getSyncStatus).toHaveBeenCalledTimes(3)
  })

  it("ignores a response that arrives after unmount", async () => {
    let resolveLate: (s: SyncStatus) => void = () => {}
    vi.mocked(api.getSyncStatus)
      .mockResolvedValueOnce(BUSY)
      .mockImplementationOnce(() => new Promise<SyncStatus>((r) => { resolveLate = r }))
    const { result, unmount } = renderHook(() => useSyncStatus(5000))
    await act(async () => {})
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    unmount()
    await act(async () => { resolveLate(IDLE) })
    expect(result.current.status).toEqual(BUSY)
  })

  it("an explicit refresh waits for a pending request and then fetches again", async () => {
    let resolveSlow: (s: SyncStatus) => void = () => {}
    vi.mocked(api.getSyncStatus)
      .mockImplementationOnce(() => new Promise<SyncStatus>((r) => { resolveSlow = r }))
      .mockResolvedValue(IDLE)
    const { result } = renderHook(() => useSyncStatus(5000))
    let done = false
    act(() => { void result.current.refresh().then(() => { done = true }) })
    expect(api.getSyncStatus).toHaveBeenCalledTimes(1)
    await act(async () => { resolveSlow(BUSY) })
    await act(async () => {})
    expect(api.getSyncStatus).toHaveBeenCalledTimes(2)
    expect(done).toBe(true)
    expect(result.current.status).toEqual(IDLE)
  })

  it("keeps polling while the caller says a sync is running, even if the status looks idle", async () => {
    vi.mocked(api.getSyncStatus).mockResolvedValue(IDLE)
    const { rerender } = renderHook(({ active }) => useSyncStatus(5000, { active }), {
      initialProps: { active: false },
    })
    await act(async () => {})
    await act(async () => { await vi.advanceTimersByTimeAsync(15000) })
    expect(api.getSyncStatus).toHaveBeenCalledTimes(1)

    rerender({ active: true })
    await act(async () => { await vi.advanceTimersByTimeAsync(10000) })
    expect(api.getSyncStatus).toHaveBeenCalledTimes(3)
  })

  it("calls onSourceSettled once when a syncing source stops syncing", async () => {
    vi.mocked(api.getSyncStatus)
      .mockResolvedValueOnce(BUSY)
      .mockResolvedValue(IDLE)
    const onSourceSettled = vi.fn()
    renderHook(() => useSyncStatus(5000, { onSourceSettled }))
    await act(async () => {})
    expect(onSourceSettled).not.toHaveBeenCalled()

    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    expect(onSourceSettled).toHaveBeenCalledTimes(1)

    await act(async () => { await vi.advanceTimersByTimeAsync(20000) })
    expect(onSourceSettled).toHaveBeenCalledTimes(1)
  })

  it("does not call onSourceSettled when the first status is already idle", async () => {
    vi.mocked(api.getSyncStatus).mockResolvedValue(IDLE)
    const onSourceSettled = vi.fn()
    renderHook(() => useSyncStatus(5000, { onSourceSettled }))
    await act(async () => {})
    expect(onSourceSettled).not.toHaveBeenCalled()
  })
})
