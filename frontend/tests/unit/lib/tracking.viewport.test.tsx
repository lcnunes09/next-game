/**
 * useViewportTracking — IntersectionObserver + 500ms debounce (lib/tracking.ts)
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { render, act } from "@testing-library/react"
import React from "react"
import { useViewportTracking } from "@/lib/tracking"

const mockApiFetch = vi.fn()

vi.mock("@/lib/api", () => ({
  apiFetch: (...args: unknown[]) => mockApiFetch(...args),
}))

let ioCallback: IntersectionObserverCallback | undefined

function TestTracked({
  steamId,
  deliveredId,
  onViewed,
}: {
  steamId: string
  deliveredId: number | null
  onViewed?: () => void
}) {
  const { elementRef } = useViewportTracking(steamId, deliveredId, onViewed)
  return (
    <div ref={elementRef} data-testid="tracked">
      card
    </div>
  )
}

describe("useViewportTracking", () => {
  beforeEach(() => {
    vi.useFakeTimers()
    mockApiFetch.mockResolvedValue({})
    ioCallback = undefined
    vi.stubGlobal(
      "IntersectionObserver",
      vi.fn(function MockIO(
        this: unknown,
        cb: IntersectionObserverCallback
      ) {
        ioCallback = cb
        return {
          observe: vi.fn(),
          disconnect: vi.fn(),
          unobserve: vi.fn(),
          takeRecords: () => [],
          root: null,
          rootMargin: "",
          thresholds: [],
        }
      }) as unknown as typeof IntersectionObserver
    )
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.clearAllMocks()
  })

  it("posts viewed after 500ms intersecting", async () => {
    render(<TestTracked steamId="76561198000000001" deliveredId={42} />)

    const el = document.querySelector("[data-testid=\"tracked\"]")
    expect(el).toBeTruthy()
    expect(ioCallback).toBeDefined()

    await act(async () => {
      ioCallback!(
        [{ isIntersecting: true, target: el! } as IntersectionObserverEntry],
        {} as IntersectionObserver
      )
    })

    await act(async () => {
      vi.advanceTimersByTime(500)
    })

    expect(mockApiFetch).toHaveBeenCalledWith(
      "/recommendations/76561198000000001/tracking/viewed",
      expect.objectContaining({ method: "POST" })
    )
  })

  it("does not post viewed if element leaves viewport before 500ms", async () => {
    render(<TestTracked steamId="76561198000000001" deliveredId={99} />)
    const el = document.querySelector("[data-testid=\"tracked\"]")!

    await act(async () => {
      ioCallback!(
        [{ isIntersecting: true, target: el } as IntersectionObserverEntry],
        {} as IntersectionObserver
      )
    })

    await act(async () => {
      ioCallback!(
        [{ isIntersecting: false, target: el } as IntersectionObserverEntry],
        {} as IntersectionObserver
      )
    })

    await act(async () => {
      vi.advanceTimersByTime(500)
    })

    expect(mockApiFetch).not.toHaveBeenCalled()
  })

  it("calls onViewed after logging", async () => {
    const onViewed = vi.fn()
    render(
      <TestTracked
        steamId="76561198000000001"
        deliveredId={7}
        onViewed={onViewed}
      />
    )
    const el = document.querySelector("[data-testid=\"tracked\"]")!

    await act(async () => {
      ioCallback!(
        [{ isIntersecting: true, target: el } as IntersectionObserverEntry],
        {} as IntersectionObserver
      )
    })

    await act(async () => {
      vi.advanceTimersByTime(500)
    })

    expect(onViewed).toHaveBeenCalledOnce()
  })

  it("no-ops when deliveredId is null", async () => {
    render(<TestTracked steamId="76561198000000001" deliveredId={null} />)
    expect(ioCallback).toBeUndefined()
    vi.advanceTimersByTime(1000)
    expect(mockApiFetch).not.toHaveBeenCalled()
  })
})
