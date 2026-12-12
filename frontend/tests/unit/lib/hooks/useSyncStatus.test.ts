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
})
