/**
 * Unit tests for lib/session.ts
 *
 * Covers:
 * - getSession fetches /api/session and returns parsed session data
 * - getSession returns null when the response is not OK
 * - getSession returns null when the response has no steamId
 * - getSession returns null when fetch rejects
 * - getSession reuses the cached promise on repeated calls (no double fetch)
 * - clearSessionCache allows the next call to fetch fresh data
 */
import { describe, it, expect, vi, beforeEach, afterEach, beforeAll, afterAll } from "vitest"
import { getSession, clearSessionCache } from "@/lib/session"
import { server } from "../../../vitest.setup"

const mockFetch = vi.fn()
const originalFetch = global.fetch

beforeAll(() => {
  // Stop MSW server for this test file
  server.close()
  global.fetch = mockFetch as typeof fetch
})

afterAll(() => {
  // Restore original fetch and restart MSW
  global.fetch = originalFetch
  server.listen()
})

beforeEach(() => {
  clearSessionCache()
  vi.clearAllMocks()
})

afterEach(() => {
  clearSessionCache()
  vi.resetAllMocks()
})

describe("getSession", () => {
  it("returns parsed session when fetch succeeds with valid steamId", async () => {
    mockFetch.mockResolvedValue({
      ok: true,
      json: () => Promise.resolve({ steamId: "76561198000000001", name: "TestUser", avatar: "" }),
    })
    const session = await getSession()
    expect(session).toEqual({ steamId: "76561198000000001", name: "TestUser", avatar: "" })
  })

  it("returns null when response is not OK", async () => {
    mockFetch.mockResolvedValue({ ok: false })
    expect(await getSession()).toBeNull()
  })

  it("returns null when response JSON has no steamId", async () => {
    mockFetch.mockResolvedValue({
      ok: true,
      json: () => Promise.resolve({ name: "NoId" }),
    })
    expect(await getSession()).toBeNull()
  })

  it("returns null when fetch rejects (network error)", async () => {
    mockFetch.mockRejectedValue(new Error("Network error"))
    expect(await getSession()).toBeNull()
  })

  it("reuses the cached promise — fetch is called only once on repeated calls", async () => {
    mockFetch.mockResolvedValue({
      ok: true,
      json: () => Promise.resolve({ steamId: "123", name: "User", avatar: "" }),
    })
    await getSession()
    await getSession()
    expect(mockFetch).toHaveBeenCalledTimes(1)
  })
})

describe("clearSessionCache", () => {
  it("causes the next getSession call to make a fresh fetch", async () => {
    mockFetch.mockResolvedValue({
      ok: true,
      json: () => Promise.resolve({ steamId: "123", name: "User", avatar: "" }),
    })
    await getSession()
    clearSessionCache()
    await getSession()
    expect(mockFetch).toHaveBeenCalledTimes(2)
  })
})
