/**
 * Integration tests for app/api/proxy/[...path]/route.ts
 *
 * Tests the Next.js server-side proxy that:
 * - Injects Bearer API_SECRET_KEY
 * - Requires a valid session (returns 401 otherwise)
 * - Forwards requests to FastAPI backend
 * - Handles backend unreachable (503)
 *
 * Uses vi.mock to isolate from actual auth and backend.
 */
import { describe, it, expect, vi, beforeEach } from "vitest"
import { NextRequest } from "next/server"
import { getBaseUrl } from "../../helpers/base-url"

// Mock the auth module before importing the route
vi.mock("@/lib/auth", () => ({
  getSession: vi.fn(),
}))

describe("Proxy route", () => {
  const mockFetch = vi.fn()

  beforeEach(() => {
    vi.resetAllMocks()
    global.fetch = mockFetch
    process.env.BACKEND_URL = "http://test-backend:8000"
    process.env.API_SECRET_KEY = "test-secret-key"
  })

  async function importProxy() {
    // Dynamic import so vi.mock("@/lib/auth") takes effect
    const mod = await import("../../../app/api/proxy/[...path]/route")
    return mod
  }

  it("returns 401 when session is missing", async () => {
    const { getSession } = await import("@/lib/auth")
      ; (getSession as ReturnType<typeof vi.fn>).mockResolvedValue(null)

    const { GET } = await importProxy()
    const req = new NextRequest(`${getBaseUrl()}/api/proxy/library/123`)
    const params = Promise.resolve({ path: ["library", "123"] })

    const res = await GET(req, { params })
    expect(res.status).toBe(401)
    const body = await res.json()
    expect(body.detail).toBe("Unauthorized")
  })

  it("injects Authorization header with API_SECRET_KEY", async () => {
    const { getSession } = await import("@/lib/auth")
      ; (getSession as ReturnType<typeof vi.fn>).mockResolvedValue({
        steamId: "123",
        name: "Test",
        avatar: "",
      })

    mockFetch.mockResolvedValue(
      new Response(JSON.stringify([]), { status: 200, headers: { "Content-Type": "application/json" } })
    )

    const { GET } = await importProxy()
    const req = new NextRequest(`${getBaseUrl()}/api/proxy/library/123`)
    const params = Promise.resolve({ path: ["library", "123"] })

    await GET(req, { params })

    expect(mockFetch).toHaveBeenCalledWith(
      "http://test-backend:8000/api/library/123",
      expect.objectContaining({
        headers: expect.any(Headers),
      })
    )

    const callArgs = mockFetch.mock.calls[0]
    const headers: Headers = callArgs[1].headers
    expect(headers.get("Authorization")).toBe("Bearer test-secret-key")
  })

  it("returns 503 when backend is unreachable", async () => {
    const { getSession } = await import("@/lib/auth")
      ; (getSession as ReturnType<typeof vi.fn>).mockResolvedValue({
        steamId: "123",
        name: "Test",
        avatar: "",
      })

    mockFetch.mockRejectedValue(new Error("ECONNREFUSED"))

    const { GET } = await importProxy()
    const req = new NextRequest(`${getBaseUrl()}/api/proxy/library/123`)
    const params = Promise.resolve({ path: ["library", "123"] })

    const res = await GET(req, { params })
    expect(res.status).toBe(503)
  })

  it("reads and forwards the request body for non-GET methods (POST)", async () => {
    const { getSession } = await import("@/lib/auth")
      ; (getSession as ReturnType<typeof vi.fn>).mockResolvedValue({
        steamId: "123",
        name: "Test",
        avatar: "",
      })

    mockFetch.mockResolvedValue(
      new Response(JSON.stringify({ status: "syncing" }), { status: 200 })
    )

    const { POST } = await importProxy()
    const req = new NextRequest(`${getBaseUrl()}/api/proxy/library/123/sync`, {
      method: "POST",
      body: JSON.stringify({ force: true }),
    })
    const params = Promise.resolve({ path: ["library", "123", "sync"] })

    await POST(req, { params })

    const callArgs = mockFetch.mock.calls[0]
    expect(callArgs[1].body).toBe(JSON.stringify({ force: true }))
    expect(callArgs[1].method).toBe("POST")
  })

  it("sends no body for GET requests", async () => {
    const { getSession } = await import("@/lib/auth")
      ; (getSession as ReturnType<typeof vi.fn>).mockResolvedValue({
        steamId: "123",
        name: "Test",
        avatar: "",
      })

    mockFetch.mockResolvedValue(new Response("[]", { status: 200 }))

    const { GET } = await importProxy()
    const req = new NextRequest(`${getBaseUrl()}/api/proxy/library/123`)
    const params = Promise.resolve({ path: ["library", "123"] })

    await GET(req, { params })

    const callArgs = mockFetch.mock.calls[0]
    expect(callArgs[1].body).toBeUndefined()
  })

  it("forwards query string to backend", async () => {
    const { getSession } = await import("@/lib/auth")
      ; (getSession as ReturnType<typeof vi.fn>).mockResolvedValue({
        steamId: "123",
        name: "Test",
        avatar: "",
      })

    mockFetch.mockResolvedValue(
      new Response("[]", { status: 200 })
    )

    const { GET } = await importProxy()
    const req = new NextRequest(`${getBaseUrl()}/api/proxy/library/123?include_hidden=true`)
    const params = Promise.resolve({ path: ["library", "123"] })

    await GET(req, { params })

    const upstreamUrl = mockFetch.mock.calls[0][0] as string
    expect(upstreamUrl).toContain("include_hidden=true")
  })
})
