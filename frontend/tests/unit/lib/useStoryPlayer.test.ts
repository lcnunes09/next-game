import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { renderHook, act } from "@testing-library/react"
import { useStoryPlayer } from "@/lib/hooks/useStoryPlayer"

describe("useStoryPlayer", () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it("starts at the first card and moves with next, previous and go", () => {
    const { result } = renderHook(() => useStoryPlayer({ count: 3, durationMs: 1000, autoplay: false }))
    expect(result.current.index).toBe(0)
    act(() => result.current.next())
    expect(result.current.index).toBe(1)
    act(() => result.current.previous())
    expect(result.current.index).toBe(0)
    act(() => result.current.previous())
    expect(result.current.index).toBe(0)
    act(() => result.current.go(99))
    expect(result.current.index).toBe(2)
    act(() => result.current.next())
    expect(result.current.index).toBe(2)
  })

  it("advances on its own and stops on the last card", () => {
    const { result } = renderHook(() => useStoryPlayer({ count: 2, durationMs: 1000, autoplay: true }))
    act(() => { vi.advanceTimersByTime(1100) })
    expect(result.current.index).toBe(1)
    act(() => { vi.advanceTimersByTime(5000) })
    expect(result.current.index).toBe(1)
  })

  it("does not advance while paused and resumes from where it was", () => {
    const { result } = renderHook(() => useStoryPlayer({ count: 3, durationMs: 1000, autoplay: true }))
    act(() => { vi.advanceTimersByTime(500) })
    act(() => result.current.togglePause())
    expect(result.current.paused).toBe(true)
    act(() => { vi.advanceTimersByTime(5000) })
    expect(result.current.index).toBe(0)
    act(() => result.current.togglePause())
    act(() => { vi.advanceTimersByTime(600) })
    expect(result.current.index).toBe(1)
  })

  it("starts paused when autoplay is off", () => {
    const { result } = renderHook(() => useStoryPlayer({ count: 3, durationMs: 1000, autoplay: false }))
    expect(result.current.paused).toBe(true)
    act(() => { vi.advanceTimersByTime(5000) })
    expect(result.current.index).toBe(0)
  })

  it("restarts the timer when the card changes by hand", () => {
    const { result } = renderHook(() => useStoryPlayer({ count: 3, durationMs: 1000, autoplay: true }))
    act(() => { vi.advanceTimersByTime(800) })
    act(() => result.current.next())
    expect(result.current.progress).toBe(0)
    act(() => { vi.advanceTimersByTime(500) })
    expect(result.current.index).toBe(1)
  })
})
