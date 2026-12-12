/**
 * The E2E gate compiles every route once before any test runs: Next's dev
 * server hot-reloads open pages while it compiles a route for the first time,
 * which destroys axe's page context mid-audit.
 */
import { describe, it, expect, vi } from "vitest"
import { WARMUP_ROUTES, warmUpRoutes } from "../../helpers/e2e-warmup"

describe("warmUpRoutes", () => {
  it("requests every route, one at a time, with the session cookie", async () => {
    const order: string[] = []
    let inFlight = 0
    let maxInFlight = 0
    const fetchFn = vi.fn(async (...args: [url: string, init?: RequestInit]) => {
      const [url] = args
      inFlight += 1
      maxInFlight = Math.max(maxInFlight, inFlight)
      order.push(url)
      await Promise.resolve()
      inFlight -= 1
      return { status: 200 } as Response
    })

    await warmUpRoutes("http://localhost:3100", "token-123", fetchFn as unknown as typeof fetch)

    expect(order).toEqual(WARMUP_ROUTES.map((r) => `http://localhost:3100${r}`))
    expect(maxInFlight).toBe(1)
    for (const call of fetchFn.mock.calls) {
      const init = call[1] as RequestInit
      expect(new Headers(init.headers).get("cookie")).toBe("ng_session=token-123")
      expect(init.signal).toBeInstanceOf(AbortSignal)
    }
  })

  it("covers the pages the accessibility and layout specs visit", () => {
    for (const route of ["/login", "/library", "/recommendations", "/stats", "/chat", "/settings", "/catalog", "/wishlist", "/insights"]) {
      expect(WARMUP_ROUTES).toContain(route)
    }
  })

  it("keeps going when a route fails, so a warm-up error never fails the run", async () => {
    const fetchFn = vi.fn()
      .mockRejectedValueOnce(new Error("boom"))
      .mockResolvedValue({ status: 200 } as Response)

    await expect(
      warmUpRoutes("http://localhost:3100", "t", fetchFn as unknown as typeof fetch)
    ).resolves.toBeUndefined()
    expect(fetchFn).toHaveBeenCalledTimes(WARMUP_ROUTES.length)
  })
})
