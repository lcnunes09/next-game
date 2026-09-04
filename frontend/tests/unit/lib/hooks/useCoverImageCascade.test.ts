import { describe, it, expect } from "vitest"
import { act, renderHook } from "@testing-library/react"
import { useCoverImageCascade } from "@/lib/hooks/useCoverImageCascade"

describe("useCoverImageCascade", () => {
  it("returns the first real candidate, skipping nulls/undefined", () => {
    const { result } = renderHook(() => useCoverImageCascade([null, undefined, "https://example.com/a.jpg"]))
    expect(result.current.src).toBe("https://example.com/a.jpg")
  })

  it("returns undefined when there are no real candidates", () => {
    const { result } = renderHook(() => useCoverImageCascade([null, undefined]))
    expect(result.current.src).toBeUndefined()
  })

  it("advances to the next candidate each time onError fires", () => {
    const { result } = renderHook(() =>
      useCoverImageCascade(["https://example.com/a.jpg", "https://example.com/b.jpg", "https://example.com/c.jpg"])
    )
    expect(result.current.src).toBe("https://example.com/a.jpg")

    act(() => result.current.onError())
    expect(result.current.src).toBe("https://example.com/b.jpg")

    act(() => result.current.onError())
    expect(result.current.src).toBe("https://example.com/c.jpg")
  })

  it("returns undefined once every candidate has failed", () => {
    const { result } = renderHook(() => useCoverImageCascade(["https://example.com/a.jpg", "https://example.com/b.jpg"]))
    act(() => result.current.onError())
    act(() => result.current.onError())
    expect(result.current.src).toBeUndefined()
  })

  it("further onError calls past the end stay undefined, not throw", () => {
    const { result } = renderHook(() => useCoverImageCascade(["https://example.com/a.jpg"]))
    act(() => result.current.onError())
    act(() => result.current.onError())
    expect(result.current.src).toBeUndefined()
  })
})
