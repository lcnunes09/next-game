/** Unit tests for useIgdbSearch: a failed lookup must not look like "no results". */
import { describe, it, expect, vi, beforeEach } from "vitest"
import { renderHook, waitFor } from "@testing-library/react"

vi.mock("@/lib/api", () => ({ searchIgdb: vi.fn() }))

import { searchIgdb } from "@/lib/api"
import { useIgdbSearch } from "@/lib/hooks/useIgdbSearch"

const mockSearch = vi.mocked(searchIgdb)
const hit = { igdb_id: 1, name: "Phantasy Star", cover_image: null, release_year: 1987 }

describe("useIgdbSearch", () => {
  beforeEach(() => {
    mockSearch.mockReset()
  })

  it("does not search for a query under two characters", () => {
    const { result } = renderHook(() => useIgdbSearch("p"))
    expect(mockSearch).not.toHaveBeenCalled()
    expect(result.current).toEqual({ results: [], searching: false, error: false })
  })

  it("returns the results of a successful search", async () => {
    mockSearch.mockResolvedValue([hit])
    const { result } = renderHook(() => useIgdbSearch("phantasy star"))
    await waitFor(() => expect(result.current.results).toEqual([hit]))
    expect(result.current.error).toBe(false)
    expect(result.current.searching).toBe(false)
  })

  it("reports an empty list as no results, not as an error", async () => {
    mockSearch.mockResolvedValue([])
    const { result } = renderHook(() => useIgdbSearch("zzzz"))
    await waitFor(() => expect(result.current.searching).toBe(false))
    expect(result.current.results).toEqual([])
    expect(result.current.error).toBe(false)
  })

  it("reports a failed request as an error", async () => {
    mockSearch.mockRejectedValue(new Error("API error 502"))
    const { result } = renderHook(() => useIgdbSearch("phantasy star"))
    await waitFor(() => expect(result.current.error).toBe(true))
    expect(result.current.results).toEqual([])
    expect(result.current.searching).toBe(false)
  })

  it("clears an earlier error when the next search succeeds", async () => {
    mockSearch.mockRejectedValueOnce(new Error("502")).mockResolvedValueOnce([hit])
    const { result, rerender } = renderHook(({ q }) => useIgdbSearch(q), {
      initialProps: { q: "phantasy" },
    })
    await waitFor(() => expect(result.current.error).toBe(true))
    rerender({ q: "phantasy star" })
    await waitFor(() => expect(result.current.results).toEqual([hit]))
    expect(result.current.error).toBe(false)
  })
})
