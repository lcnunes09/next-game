/**
 * Unit tests for components/PerformancePanel.tsx.
 *
 * The Catalog page stores its metrics in sessionStorage while the total
 * catalog size may still be unknown (null) or the stored value may be
 * incomplete/corrupt. The panel must render anyway, and must show a clear
 * message instead of throwing when it cannot collect metrics at all.
 */
import { describe, it, expect, beforeEach, afterEach, vi } from "vitest"
import { render, screen, act } from "@testing-library/react"
import { PerformancePanel } from "@/components/PerformancePanel"

async function renderPanel() {
  // Only fake the timers: faking `performance` too would replace the object the panel reads.
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] })
  render(<PerformancePanel />)
  await act(async () => {
    vi.advanceTimersByTime(400)
  })
}

describe("PerformancePanel", () => {
  beforeEach(() => {
    window.sessionStorage.clear()
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it("renders when catalog metrics were stored before the catalog total was known", async () => {
    window.sessionStorage.setItem(
      "catalog_metrics",
      JSON.stringify({
        totalCatalogGames: null,
        catalogGamesLoaded: 50,
        catalogSearchActive: false,
        catalogSearchTerm: "",
        catalogLoadTime: 120,
        catalogSearchTime: null,
      })
    )
    await renderPanel()
    expect(screen.getByText("Core Web Vitals")).toBeInTheDocument()
    expect(screen.getByText("Catalog Performance")).toBeInTheDocument()
  })

  it("renders when stored catalog metrics are missing fields", async () => {
    window.sessionStorage.setItem("catalog_metrics", JSON.stringify({ catalogGamesLoaded: 10 }))
    await renderPanel()
    expect(screen.getByText("Core Web Vitals")).toBeInTheDocument()
  })

  it("ignores stored catalog metrics that are not valid JSON", async () => {
    window.sessionStorage.setItem("catalog_metrics", "{not json")
    await renderPanel()
    expect(screen.getByText("Core Web Vitals")).toBeInTheDocument()
    expect(screen.queryByText("Catalog Performance")).not.toBeInTheDocument()
  })

  it("shows a clear error message when metrics cannot be collected", async () => {
    vi.spyOn(performance, "getEntriesByType").mockImplementation(() => {
      throw new Error("Performance API unavailable")
    })
    await renderPanel()
    expect(screen.getByRole("alert")).toHaveTextContent(/couldn.t collect performance metrics/i)
    expect(screen.getByRole("button", { name: /refresh/i })).toBeInTheDocument()
  })

  function mockApiCalls(calls: { name: string; status: number }[]) {
    const real = performance.getEntriesByType.bind(performance)
    vi.spyOn(performance, "getEntriesByType").mockImplementation((type: string) =>
      type === "resource"
        ? (calls.map((c) => ({
            name: `http://localhost/api/proxy/${c.name}`,
            duration: 40,
            transferSize: 500,
            responseStatus: c.status,
          })) as unknown as PerformanceEntryList)
        : real(type)
    )
  }

  it("does not flag a 404 on a game's review lookup, but flags a 404 elsewhere", async () => {
    mockApiCalls([
      { name: "reviews/game/2156", status: 404 },
      { name: "stats/summary", status: 404 },
    ])
    await renderPanel()
    const text = document.body.textContent ?? ""
    expect(text).toContain("1 API call(s) failed or timed out: stats/summary (404")
    expect(text).not.toContain("failed or timed out: reviews/game/2156")
    expect(text).not.toMatch(/failed or timed out:[^.]*reviews\/game\/2156/)
  })
})
