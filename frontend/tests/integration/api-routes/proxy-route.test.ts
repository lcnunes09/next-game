/**
 * Integration tests for app/api/proxy/[...path]/route.ts
 *
 * Not to be confused with proxy.test.ts, which covers the root-level
 * proxy.ts auth-gate middleware — a different file that happens to share
 * the name. This one is the server-side handler that forwards an already-
 * authenticated request on to FastAPI.
 *
 * Tests:
 * - Returns 401 with no session, before ever touching the backend
 * - Forwards to the correct upstream URL: BACKEND_URL + /api/<path> + query string
 * - Sets the Authorization, Content-Type, and identity headers correctly
 * - Identity headers come from the session, never from client-supplied data
 * - GET/HEAD are forwarded without a body; POST/PATCH/PUT/DELETE forward the request body
 * - Relays the upstream status and body back untouched
 * - Compresses large responses for a browser that accepts gzip, and leaves small ones alone
 * - Returns 503 when the backend is unreachable, without leaking the raw error to the response
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { NextRequest } from "next/server"
import { gunzipSync } from "node:zlib"

vi.mock("@/lib/auth", () => ({
  getSession: vi.fn(),
}))

vi.mock("@/lib/secret", () => ({
  getApiSecretKey: vi.fn().mockReturnValue("test-api-secret-key-32-chars-min!!"),
}))

const mockFetch = vi.fn()

function makeRequest(
  path: string[],
  { method = "GET", search = "", body }: { method?: string; search?: string; body?: string } = {}
) {
  const url = `http://localhost:3000/api/proxy/${path.join("/")}${search}`
  const request = new NextRequest(url, { method, body })
  return { request, params: Promise.resolve({ path }) }
}

describe("Proxy route (app/api/proxy/[...path]/route.ts)", () => {
  // The route itself logs unreachable-backend failures
  // ("[proxy] upstream fetch failed:") — real, intentional logging for a
  // genuine infra problem, left untouched. Silenced here only, so the one
  // test that deliberately triggers it doesn't print in a clean run.
  let errorSpy: ReturnType<typeof vi.spyOn>
  beforeEach(() => {
    // clearAllMocks resets call history without wiping mock return values —
    // resetAllMocks would clear getApiSecretKey's mockReturnValue set up in
    // the vi.mock factory above, and every request after the first would
    // send "Bearer undefined".
    vi.clearAllMocks()
    vi.stubGlobal("fetch", mockFetch)
    errorSpy = vi.spyOn(console, "error").mockImplementation(() => {})
  })
  afterEach(() => {
    errorSpy.mockRestore()
  })

  async function withSession(steamId = "76561198000000001") {
    const { getSession } = await import("@/lib/auth")
    ;(getSession as ReturnType<typeof vi.fn>).mockResolvedValue({
      steamId,
      name: "TestPlayer",
      avatar: "",
    })
  }

  it("passes the browser's abort on to the backend, so Stop reaches the model", async () => {
    await withSession()
    const browser = new AbortController()
    const request = new NextRequest("http://localhost:3000/api/proxy/llm/chat", {
      method: "POST", body: "{}", signal: browser.signal,
    })
    let upstreamSignal: AbortSignal | undefined
    mockFetch.mockImplementation((_url: string, init: RequestInit) => {
      upstreamSignal = init.signal as AbortSignal
      return new Promise((_resolve, reject) => {
        upstreamSignal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")))
      })
    })
    const { POST } = await import("@/app/api/proxy/[...path]/route")

    const pending = POST(request, { params: Promise.resolve({ path: ["llm", "chat"] }) })
    await vi.waitFor(() => expect(upstreamSignal).toBeDefined())
    expect(upstreamSignal?.aborted).toBe(false)
    browser.abort()
    const response = await pending

    expect(upstreamSignal?.aborted).toBe(true)
    expect(response.status).toBe(499)
    expect(errorSpy).not.toHaveBeenCalled() // a stop is not a backend failure
  })

  it("returns 401 and never calls fetch when there is no session", async () => {
    const { getSession } = await import("@/lib/auth")
    ;(getSession as ReturnType<typeof vi.fn>).mockResolvedValue(null)

    const { GET } = await import("../../../app/api/proxy/[...path]/route")
    const { request, params } = makeRequest(["library"])
    const res = await GET(request, { params })

    expect(res.status).toBe(401)
    expect(await res.json()).toEqual({ detail: "Unauthorized" })
    expect(mockFetch).not.toHaveBeenCalled()
  })

  it("forwards to BACKEND_URL + /api/<path>, joining multi-segment paths", async () => {
    await withSession()
    mockFetch.mockResolvedValue(new Response("{}", { status: 200 }))

    const { GET } = await import("../../../app/api/proxy/[...path]/route")
    const { request, params } = makeRequest(["library", "sync"])
    await GET(request, { params })

    expect(mockFetch).toHaveBeenCalledWith(
      "http://localhost:8000/api/library/sync",
      expect.anything()
    )
  })

  it("appends the query string to the upstream URL", async () => {
    await withSession()
    mockFetch.mockResolvedValue(new Response("{}", { status: 200 }))

    const { GET } = await import("../../../app/api/proxy/[...path]/route")
    const { request, params } = makeRequest(["catalog"], { search: "?search=Elden+Ring&limit=8" })
    await GET(request, { params })

    const [calledUrl] = mockFetch.mock.calls[0]
    expect(calledUrl).toBe("http://localhost:8000/api/catalog?search=Elden+Ring&limit=8")
  })

  it("sets the Authorization header from getApiSecretKey", async () => {
    await withSession()
    mockFetch.mockResolvedValue(new Response("{}", { status: 200 }))

    const { GET } = await import("../../../app/api/proxy/[...path]/route")
    const { request, params } = makeRequest(["library"])
    await GET(request, { params })

    const [, init] = mockFetch.mock.calls[0]
    const headers = init.headers as Headers
    expect(headers.get("Authorization")).toBe("Bearer test-api-secret-key-32-chars-min!!")
  })

  it("sets identity headers from the session, not from anything client-supplied", async () => {
    // The route's own comment on this is explicit: identity must come from
    // the signed session, never from the request — otherwise any client
    // could ask for someone else's library and this proxy would attach
    // the real API secret to that request on their behalf.
    await withSession("76561198999999999")
    mockFetch.mockResolvedValue(new Response("{}", { status: 200 }))

    const { GET } = await import("../../../app/api/proxy/[...path]/route")
    const { request, params } = makeRequest(["library"])
    await GET(request, { params })

    const [, init] = mockFetch.mock.calls[0]
    const headers = init.headers as Headers
    expect(headers.get("X-NextGame-Platform")).toBe("steam")
    expect(headers.get("X-NextGame-Platform-User-Id")).toBe("76561198999999999")
  })

  it("does not send a body for a GET request", async () => {
    await withSession()
    mockFetch.mockResolvedValue(new Response("{}", { status: 200 }))

    const { GET } = await import("../../../app/api/proxy/[...path]/route")
    const { request, params } = makeRequest(["library"])
    await GET(request, { params })

    const [, init] = mockFetch.mock.calls[0]
    expect(init.body).toBeUndefined()
  })

  it("forwards the request body for a POST request", async () => {
    await withSession()
    mockFetch.mockResolvedValue(new Response("{}", { status: 200 }))

    const { POST } = await import("../../../app/api/proxy/[...path]/route")
    const { request, params } = makeRequest(["catalog", "games"], {
      method: "POST",
      body: JSON.stringify({ steam_url: "1245620" }),
    })
    await POST(request, { params })

    const [, init] = mockFetch.mock.calls[0]
    expect(init.body).toBe(JSON.stringify({ steam_url: "1245620" }))
  })

  it("relays the upstream status and body back unchanged", async () => {
    await withSession()
    mockFetch.mockResolvedValue(new Response(JSON.stringify({ name: "Elden Ring" }), { status: 201 }))

    const { GET } = await import("../../../app/api/proxy/[...path]/route")
    const { request, params } = makeRequest(["catalog", "games", "1"])
    const res = await GET(request, { params })

    expect(res.status).toBe(201)
    expect(await res.json()).toEqual({ name: "Elden Ring" })
    expect(res.headers.get("Content-Type")).toBe("application/json")
  })

  it("relays a non-2xx upstream status (e.g. a 404 from FastAPI) unchanged", async () => {
    await withSession()
    mockFetch.mockResolvedValue(new Response(JSON.stringify({ detail: "Game not found" }), { status: 404 }))

    const { GET } = await import("../../../app/api/proxy/[...path]/route")
    const { request, params } = makeRequest(["catalog", "games", "999999"])
    const res = await GET(request, { params })

    expect(res.status).toBe(404)
    expect(await res.json()).toEqual({ detail: "Game not found" })
  })

  describe("compression", () => {
    const bigBody = JSON.stringify(
      Array.from({ length: 400 }, (_, i) => ({ id: i, name: `Game number ${i}`, description: "x".repeat(40) }))
    )

    function requestAccepting(acceptEncoding: string | null) {
      const headers: Record<string, string> = acceptEncoding ? { "Accept-Encoding": acceptEncoding } : {}
      const request = new NextRequest("http://localhost:3000/api/proxy/library", { headers })
      return { request, params: Promise.resolve({ path: ["library"] }) }
    }

    it("gzips a large response when the browser accepts it, and the body round-trips", async () => {
      await withSession()
      mockFetch.mockResolvedValue(new Response(bigBody, { status: 200 }))

      const { GET } = await import("../../../app/api/proxy/[...path]/route")
      const { request, params } = requestAccepting("gzip, deflate, br")
      const res = await GET(request, { params })

      expect(res.headers.get("Content-Encoding")).toBe("gzip")
      expect(res.headers.get("Vary")).toContain("Accept-Encoding")
      const raw = Buffer.from(await res.arrayBuffer())
      expect(raw.length).toBeLessThan(bigBody.length / 4)
      expect(gunzipSync(raw).toString("utf8")).toBe(bigBody)
    })

    it("leaves a small response uncompressed", async () => {
      await withSession()
      mockFetch.mockResolvedValue(new Response(JSON.stringify({ ok: true }), { status: 200 }))

      const { GET } = await import("../../../app/api/proxy/[...path]/route")
      const { request, params } = requestAccepting("gzip")
      const res = await GET(request, { params })

      expect(res.headers.get("Content-Encoding")).toBeNull()
      expect(await res.json()).toEqual({ ok: true })
    })

    it("sends plain text to a client that does not accept gzip", async () => {
      await withSession()
      mockFetch.mockResolvedValue(new Response(bigBody, { status: 200 }))

      const { GET } = await import("../../../app/api/proxy/[...path]/route")
      const { request, params } = requestAccepting(null)
      const res = await GET(request, { params })

      expect(res.headers.get("Content-Encoding")).toBeNull()
      expect(await res.text()).toBe(bigBody)
    })
  })

  it("returns 503 without leaking the raw error when the backend is unreachable", async () => {
    await withSession()
    mockFetch.mockRejectedValue(new Error("ECONNREFUSED"))

    const { GET } = await import("../../../app/api/proxy/[...path]/route")
    const { request, params } = makeRequest(["library"])
    const res = await GET(request, { params })

    expect(res.status).toBe(503)
    expect(await res.json()).toEqual({ detail: "Backend unreachable" })
  })
})
