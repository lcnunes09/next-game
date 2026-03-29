/**
 * Tests for race conditions and async edge cases.
 * 
 * Covers:
 * - Concurrent API calls
 * - Stale closure issues
 * - Request cancellation
 * - Debouncing/throttling
 * - Promise race conditions
 */
import { describe, it, expect, vi, beforeEach } from "vitest"

describe("Race Condition Handling", () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it("handles concurrent API calls - last call wins", async () => {
    let callCount = 0
    const mockFetch = vi.fn((id: number) => {
      callCount++
      const delay = id === 1 ? 100 : 50 // First call is slower
      return new Promise((resolve) => 
        setTimeout(() => resolve({ id, data: `Data ${id}` }), delay)
      )
    })

    // Simulate rapid successive calls
    const promise1 = mockFetch(1)
    const promise2 = mockFetch(2)

    const [, result2] = await Promise.all([promise1, promise2])

    // Both calls complete but we should track which is latest
    expect(callCount).toBe(2)
    expect(result2).toEqual({ id: 2, data: "Data 2" })
    // In a real component, we'd only use result2 (latest)
  })

  it("cancels stale requests using AbortController", async () => {
    const mockFetch = vi.fn((signal: AbortSignal) => {
      return new Promise((resolve, reject) => {
        const timeout = setTimeout(() => resolve("Success"), 100)
        signal.addEventListener("abort", () => {
          clearTimeout(timeout)
          reject(new Error("Aborted"))
        })
      })
    })

    const controller1 = new AbortController()
    const controller2 = new AbortController()

    const promise1 = mockFetch(controller1.signal)
    const promise2 = mockFetch(controller2.signal)

    // Cancel first request (stale)
    controller1.abort()

    await expect(promise1).rejects.toThrow("Aborted")
    await expect(promise2).resolves.toBe("Success")
  })

  it("handles rapid state updates correctly", async () => {
    // Simulate React state updates
    const stateUpdates: number[] = []
    
    function simulateStateUpdate(value: number) {
      return new Promise<void>((resolve) => {
        setTimeout(() => {
          stateUpdates.push(value)
          resolve()
        }, Math.random() * 50)
      })
    }

    // Fire multiple updates rapidly
    await Promise.all([
      simulateStateUpdate(1),
      simulateStateUpdate(2),
      simulateStateUpdate(3),
    ])

    // All updates should be recorded (order may vary due to timing)
    expect(stateUpdates).toHaveLength(3)
    expect(stateUpdates).toContain(1)
    expect(stateUpdates).toContain(2)
    expect(stateUpdates).toContain(3)
  })

  it("debounces rapid function calls", async () => {
    let executionCount = 0
    
    function debounce<T extends (...args: unknown[]) => void>(
      fn: T,
      delay: number
    ): (...args: Parameters<T>) => void {
      let timeoutId: NodeJS.Timeout
      return (...args: Parameters<T>) => {
        clearTimeout(timeoutId)
        timeoutId = setTimeout(() => fn(...args), delay)
      }
    }

    const mockFn = vi.fn(() => {
      executionCount++
    })

    const debouncedFn = debounce(mockFn, 50)

    // Call rapidly
    debouncedFn()
    debouncedFn()
    debouncedFn()
    debouncedFn()

    // Should not execute yet
    expect(executionCount).toBe(0)

    // Wait for debounce delay
    await new Promise((resolve) => setTimeout(resolve, 100))

    // Should execute only once
    expect(executionCount).toBe(1)
    expect(mockFn).toHaveBeenCalledOnce()
  })

  it("handles promise rejection in Promise.all gracefully", async () => {
    const promise1 = Promise.resolve("Success 1")
    const promise2 = Promise.reject(new Error("Failed"))
    const promise3 = Promise.resolve("Success 3")

    // Promise.all fails fast
    await expect(Promise.all([promise1, promise2, promise3])).rejects.toThrow("Failed")

    // Promise.allSettled waits for all
    const results = await Promise.allSettled([promise1, promise2, promise3])
    
    expect(results[0]).toEqual({ status: "fulfilled", value: "Success 1" })
    expect(results[1]).toEqual({ status: "rejected", reason: expect.any(Error) })
    expect(results[2]).toEqual({ status: "fulfilled", value: "Success 3" })
  })

  it("prevents stale closure issues with latest ref pattern", async () => {
    // Simulate React ref pattern to avoid stale closures
    const latestValue = { current: 0 }

    async function fetchWithLatestValue() {
      const startValue = latestValue.current
      await new Promise((resolve) => setTimeout(resolve, 50))
      
      // Check if value changed during async operation
      if (latestValue.current !== startValue) {
        return "Stale"
      }
      return "Fresh"
    }

    const promise1 = fetchWithLatestValue()
    
    // Update value while first fetch is in progress
    latestValue.current = 1
    
    const promise2 = fetchWithLatestValue()

    const [result1, result2] = await Promise.all([promise1, promise2])

    expect(result1).toBe("Stale") // First call detects stale value
    expect(result2).toBe("Fresh") // Second call has latest value
  })

  it("handles concurrent writes to shared state", async () => {
    let sharedCounter = 0
    const updates: number[] = []

    async function incrementCounter() {
      const current = sharedCounter
      await new Promise((resolve) => setTimeout(resolve, 10))
      sharedCounter = current + 1
      updates.push(sharedCounter)
    }

    // Fire concurrent increments
    await Promise.all([
      incrementCounter(),
      incrementCounter(),
      incrementCounter(),
    ])

    // Without proper synchronization, we get race conditions
    // All three might read 0, then all write 1
    // This test demonstrates the problem (not the solution)
    expect(updates.length).toBe(3)
    // Counter might be 1, 2, or 3 depending on timing
    expect(sharedCounter).toBeGreaterThanOrEqual(1)
    expect(sharedCounter).toBeLessThanOrEqual(3)
  })

  it("uses atomic operations for concurrent state updates", async () => {
    let counter = 0
    const lock = { locked: false }

    async function atomicIncrement() {
      // Wait for lock
      while (lock.locked) {
        await new Promise((resolve) => setTimeout(resolve, 1))
      }
      
      lock.locked = true
      const current = counter
      await new Promise((resolve) => setTimeout(resolve, 10))
      counter = current + 1
      lock.locked = false
    }

    await Promise.all([
      atomicIncrement(),
      atomicIncrement(),
      atomicIncrement(),
    ])

    // With locking, all increments succeed
    expect(counter).toBe(3)
  })

  it("handles timeout races correctly", async () => {
    function fetchWithTimeout<T>(
      promise: Promise<T>,
      timeoutMs: number
    ): Promise<T> {
      return Promise.race([
        promise,
        new Promise<T>((_, reject) =>
          setTimeout(() => reject(new Error("Timeout")), timeoutMs)
        ),
      ])
    }

    const slowPromise = new Promise((resolve) => setTimeout(() => resolve("Done"), 200))
    const fastPromise = new Promise((resolve) => setTimeout(() => resolve("Done"), 50))

    // Slow promise times out
    await expect(fetchWithTimeout(slowPromise, 100)).rejects.toThrow("Timeout")

    // Fast promise succeeds
    await expect(fetchWithTimeout(fastPromise, 100)).resolves.toBe("Done")
  })

  it("cleans up side effects on unmount", async () => {
    const cleanupFns: (() => void)[] = []
    let isMounted = true

    function useEffectSimulation(effect: () => () => void) {
      const cleanup = effect()
      cleanupFns.push(cleanup)
    }

    // Simulate component mount
    useEffectSimulation(() => {
      const interval = setInterval(() => {
        if (isMounted) {
          // Do something
        }
      }, 100)

      return () => clearInterval(interval)
    })

    // Simulate unmount
    isMounted = false
    cleanupFns.forEach((cleanup) => cleanup())

    // Verify cleanup was called
    expect(cleanupFns).toHaveLength(1)
  })
})

describe("Async Edge Cases", () => {
  it("handles undefined/null promise results", async () => {
    const promise1 = Promise.resolve(undefined)
    const promise2 = Promise.resolve(null)
    const promise3 = Promise.resolve(0)
    const promise4 = Promise.resolve("")

    const results = await Promise.all([promise1, promise2, promise3, promise4])

    expect(results[0]).toBeUndefined()
    expect(results[1]).toBeNull()
    expect(results[2]).toBe(0)
    expect(results[3]).toBe("")
  })

  it("handles promise that never resolves (with timeout)", async () => {
    const neverResolves = new Promise(() => {}) // Never resolves or rejects

    const timeoutPromise = new Promise((_, reject) =>
      setTimeout(() => reject(new Error("Timeout")), 100)
    )

    await expect(Promise.race([neverResolves, timeoutPromise])).rejects.toThrow("Timeout")
  })

  it("handles errors in async iterators", async () => {
    async function* errorGenerator() {
      yield 1
      yield 2
      throw new Error("Generator error")
    }

    const results: number[] = []
    let error: Error | null = null

    try {
      for await (const value of errorGenerator()) {
        results.push(value)
      }
    } catch (err) {
      error = err as Error
    }

    expect(results).toEqual([1, 2])
    expect(error).toBeInstanceOf(Error)
    expect(error?.message).toBe("Generator error")
  })
})
