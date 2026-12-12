/**
 * Integration tests for app/api/auth/steam/callback/route.ts
 *
 * Tests:
 * - Redirects to /login?error=verification_failed when Steam verification fails
 * - Redirects to /login?error=invalid_id when claimed_id format is wrong
 * - Sets ng_session cookie on successful auth
 * - Redirects to /library on success
 * - Extracts SteamID correctly from OpenID claimed_id
 * - Refuses to sign in (with a specific reason) when the Steam profile cannot
 *   be resolved — no fabricated fallback identity
 * - Only ALLOWED_STEAM_ID can sign in; unset means nobody can (fail closed)
 * - Starts the library sync through the real backend route with identity headers
 * - Bounds Steam calls with a timeout and logs outcomes, not personal data
 */
import { describe, it, expect, vi, beforeEach, beforeAll, afterAll } from "vitest"
import { NextRequest } from "next/server"
import { getBaseUrl } from "../../helpers/base-url"

vi.mock("@/lib/auth", () => ({
  createSessionToken: vi.fn().mockResolvedValue("mock-jwt-token"),
  sessionCookieOptions: vi.fn().mockReturnValue({
    name: "ng_session",
    httpOnly: true,
    secure: false,
    sameSite: "lax",
    path: "/",
    maxAge: 604800,
  }),
}))

const mockFetch = vi.fn()

function makeCallbackUrl(claimed_id: string, mode = "id_res") {
  const params = new URLSearchParams({
    "openid.mode": mode,
    "openid.claimed_id": claimed_id,
    "openid.ns": "http://specs.openid.net/auth/2.0",
    "openid.op_endpoint": "https://steamcommunity.com/openid/login",
  })
  return `${getBaseUrl()}/api/auth/steam/callback?${params.toString()}`
}

describe("Steam auth callback", () => {
  // The route logs failures (console.error); silenced so a local `npm test`
  // run is not buried in expected error output from the failure cases.
  let logSpy: ReturnType<typeof vi.spyOn>
  let errorSpy: ReturnType<typeof vi.spyOn>
  beforeAll(() => {
    logSpy = vi.spyOn(console, "log").mockImplementation(() => {})
    errorSpy = vi.spyOn(console, "error").mockImplementation(() => {})
  })
  afterAll(() => {
    logSpy.mockRestore()
    errorSpy.mockRestore()
  })

  beforeEach(() => {
    // clearAllMocks resets call history without wiping mock return values —
    // resetAllMocks would clear the sessionCookieOptions return value, causing it to
    // return undefined and crashing the route handler on every test after the first.
    vi.clearAllMocks()
    vi.stubGlobal("fetch", mockFetch)
    process.env.STEAM_API_KEY = "test-steam-key"
    process.env.BACKEND_URL = "http://test-backend:8000"
    process.env.API_SECRET_KEY = "test-steam-callback-api-secret-32chars!!"
    process.env.ALLOWED_STEAM_ID = "76561198000000001"
  })

  it("redirects to login with verification_failed when Steam check returns invalid", async () => {
    // Steam verification returns is_valid:false
    mockFetch.mockResolvedValueOnce({
      text: vi.fn().mockResolvedValue("is_valid:false\nns:http://specs.openid.net/auth/2.0"),
      ok: true,
    })

    const { GET } = await import("../../../app/api/auth/steam/callback/route")
    const req = new NextRequest(
      makeCallbackUrl("https://steamcommunity.com/openid/id/76561198000000001")
    )
    const res = await GET(req)
    expect(res.status).toBe(307)
    expect(res.headers.get("location")).toContain("error=verification_failed")
  })

  it("redirects to login with invalid_id when claimed_id has wrong format", async () => {
    mockFetch.mockResolvedValueOnce({
      text: vi.fn().mockResolvedValue("is_valid:true"),
      ok: true,
    })

    const { GET } = await import("../../../app/api/auth/steam/callback/route")
    const req = new NextRequest(
      makeCallbackUrl("https://not-steam.com/openid/id/12345")
    )
    const res = await GET(req)
    expect(res.status).toBe(307)
    expect(res.headers.get("location")).toContain("error=invalid_id")
  })

  it("sets ng_session cookie on successful auth", async () => {
    // Steam verification succeeds
    mockFetch
      .mockResolvedValueOnce({
        text: vi.fn().mockResolvedValue("is_valid:true"),
        ok: true,
      })
      // Steam profile fetch
      .mockResolvedValueOnce({
        json: vi.fn().mockResolvedValue({
          response: {
            players: [{
              steamid: "76561198000000001",
              personaname: "TestPlayer",
              avatarfull: "https://steamcdn.com/avatar.jpg",
            }],
          },
        }),
        ok: true,
      })
      // Background sync (fire and forget)
      .mockResolvedValueOnce({ ok: true })

    const { GET } = await import("../../../app/api/auth/steam/callback/route")
    const req = new NextRequest(
      makeCallbackUrl("https://steamcommunity.com/openid/id/76561198000000001")
    )
    const res = await GET(req)

    // Should return HTML page that redirects to /library
    expect(res.status).toBe(200)
    expect(res.headers.get("content-type")).toContain("text/html")
    const html = await res.text()
    expect(html).toContain("window.location.href = '/library'")

    // Should set session cookie
    const setCookie = res.headers.get("set-cookie")
    expect(setCookie).toContain("ng_session")
    expect(setCookie).toContain("mock-jwt-token")
  })

  it("extracts steam_id from claimed_id URL correctly", async () => {
    const { createSessionToken } = await import("@/lib/auth")
    mockFetch
      .mockResolvedValueOnce({ text: vi.fn().mockResolvedValue("is_valid:true"), ok: true })
      .mockResolvedValueOnce({
        json: vi.fn().mockResolvedValue({
          response: { players: [{ personaname: "TestPlayer", avatarfull: "" }] },
        }),
        ok: true,
      })
      .mockResolvedValueOnce({ ok: true })

    const { GET } = await import("../../../app/api/auth/steam/callback/route")
    const steamId = "76561198123456789"
    process.env.ALLOWED_STEAM_ID = steamId
    const req = new NextRequest(makeCallbackUrl(`https://steamcommunity.com/openid/id/${steamId}`))
    await GET(req)

    expect(createSessionToken).toHaveBeenCalledWith(
      expect.objectContaining({ steamId })
    )
  })

  it("redirects with steam_key_missing when STEAM_API_KEY is not set", async () => {
    delete process.env.STEAM_API_KEY
    const { createSessionToken } = await import("@/lib/auth")
    mockFetch.mockResolvedValueOnce({ text: vi.fn().mockResolvedValue("is_valid:true"), ok: true })

    const { GET } = await import("../../../app/api/auth/steam/callback/route")
    const req = new NextRequest(
      makeCallbackUrl("https://steamcommunity.com/openid/id/76561198000000001")
    )
    const res = await GET(req)

    expect(res.headers.get("location")).toContain("/login?error=steam_key_missing")
    // No fabricated identity: sign-in must not complete
    expect(createSessionToken).not.toHaveBeenCalled()
  })

  it("treats a .env.example placeholder key as unset", async () => {
    process.env.STEAM_API_KEY = "your_steam_api_key_here"
    const { createSessionToken } = await import("@/lib/auth")
    mockFetch.mockResolvedValueOnce({ text: vi.fn().mockResolvedValue("is_valid:true"), ok: true })

    const { GET } = await import("../../../app/api/auth/steam/callback/route")
    const req = new NextRequest(
      makeCallbackUrl("https://steamcommunity.com/openid/id/76561198000000001")
    )
    const res = await GET(req)

    expect(res.headers.get("location")).toContain("/login?error=steam_key_missing")
    expect(createSessionToken).not.toHaveBeenCalled()
  })

  it("redirects with steam_key_invalid when Steam rejects the key", async () => {
    const { createSessionToken } = await import("@/lib/auth")
    mockFetch
      .mockResolvedValueOnce({ text: vi.fn().mockResolvedValue("is_valid:true"), ok: true })
      // A bad key answers 403 with an HTML body — .json() would throw here
      .mockResolvedValueOnce({ ok: false, status: 403 })

    const { GET } = await import("../../../app/api/auth/steam/callback/route")
    const req = new NextRequest(
      makeCallbackUrl("https://steamcommunity.com/openid/id/76561198000000001")
    )
    const res = await GET(req)

    expect(res.headers.get("location")).toContain("/login?error=steam_key_invalid")
    expect(createSessionToken).not.toHaveBeenCalled()
  })

  it("redirects with steam_unavailable when the Steam API request throws", async () => {
    const { createSessionToken } = await import("@/lib/auth")
    mockFetch
      .mockResolvedValueOnce({ text: vi.fn().mockResolvedValue("is_valid:true"), ok: true })
      .mockRejectedValueOnce(new Error("ECONNREFUSED"))

    const { GET } = await import("../../../app/api/auth/steam/callback/route")
    const req = new NextRequest(
      makeCallbackUrl("https://steamcommunity.com/openid/id/76561198000000001")
    )
    const res = await GET(req)

    expect(res.headers.get("location")).toContain("/login?error=steam_unavailable")
    expect(createSessionToken).not.toHaveBeenCalled()
  })

  it("redirects with steam_profile_unavailable when Steam returns no players", async () => {
    const { createSessionToken } = await import("@/lib/auth")
    mockFetch
      .mockResolvedValueOnce({ text: vi.fn().mockResolvedValue("is_valid:true"), ok: true })
      .mockResolvedValueOnce({
        json: vi.fn().mockResolvedValue({ response: { players: [] } }),
        ok: true,
      })

    const { GET } = await import("../../../app/api/auth/steam/callback/route")
    const req = new NextRequest(
      makeCallbackUrl("https://steamcommunity.com/openid/id/76561198000000001")
    )
    const res = await GET(req)

    expect(res.headers.get("location")).toContain("/login?error=steam_profile_unavailable")
    expect(createSessionToken).not.toHaveBeenCalled()
  })

  describe("allowlist", () => {
    const OWNER = "76561198000000001"
    const STRANGER = "76561198999999999"

    it("rejects a valid Steam sign-in for any other account before calling Steam again", async () => {
      const { createSessionToken } = await import("@/lib/auth")
      mockFetch.mockResolvedValueOnce({ text: vi.fn().mockResolvedValue("is_valid:true"), ok: true })

      const { GET } = await import("../../../app/api/auth/steam/callback/route")
      const res = await GET(new NextRequest(makeCallbackUrl(`https://steamcommunity.com/openid/id/${STRANGER}`)))

      expect(res.headers.get("location")).toContain("/login?error=not_allowed")
      expect(createSessionToken).not.toHaveBeenCalled()
      // Only the OpenID verification call: no profile lookup, no backend sync.
      expect(mockFetch).toHaveBeenCalledTimes(1)
    })

    it("refuses every sign-in when ALLOWED_STEAM_ID is unset", async () => {
      delete process.env.ALLOWED_STEAM_ID
      const { createSessionToken } = await import("@/lib/auth")
      mockFetch.mockResolvedValueOnce({ text: vi.fn().mockResolvedValue("is_valid:true"), ok: true })

      const { GET } = await import("../../../app/api/auth/steam/callback/route")
      const res = await GET(new NextRequest(makeCallbackUrl(`https://steamcommunity.com/openid/id/${OWNER}`)))

      expect(res.headers.get("location")).toContain("/login?error=allowlist_missing")
      expect(createSessionToken).not.toHaveBeenCalled()
    })

    it("treats the .env.example placeholder as unset", async () => {
      process.env.ALLOWED_STEAM_ID = "your_steam_id_here"
      mockFetch.mockResolvedValueOnce({ text: vi.fn().mockResolvedValue("is_valid:true"), ok: true })

      const { GET } = await import("../../../app/api/auth/steam/callback/route")
      const res = await GET(new NextRequest(makeCallbackUrl(`https://steamcommunity.com/openid/id/${OWNER}`)))

      expect(res.headers.get("location")).toContain("/login?error=allowlist_missing")
    })
  })

  describe("post-login library sync", () => {
    const OWNER = "76561198000000001"

    function mockSuccessfulSignIn(syncResponse: unknown) {
      mockFetch
        .mockResolvedValueOnce({ text: vi.fn().mockResolvedValue("is_valid:true"), ok: true })
        .mockResolvedValueOnce({
          json: vi.fn().mockResolvedValue({
            response: { players: [{ personaname: "TestPlayer", avatarfull: "" }] },
          }),
          ok: true,
        })
        .mockResolvedValueOnce(syncResponse)
    }

    it("posts to the real sync route with the bearer token and identity headers", async () => {
      mockSuccessfulSignIn({ ok: true, status: 202 })

      const { GET } = await import("../../../app/api/auth/steam/callback/route")
      await GET(new NextRequest(makeCallbackUrl(`https://steamcommunity.com/openid/id/${OWNER}`)))

      const [url, init] = mockFetch.mock.calls[2]
      expect(url).toBe("http://test-backend:8000/api/library/sync")
      expect(init.method).toBe("POST")
      const headers = new Headers(init.headers)
      expect(headers.get("authorization")).toBe("Bearer test-steam-callback-api-secret-32chars!!")
      expect(headers.get("x-nextgame-platform")).toBe("steam")
      expect(headers.get("x-nextgame-platform-user-id")).toBe(OWNER)
    })

    it("logs a non-2xx sync response instead of swallowing it, and still signs in", async () => {
      mockSuccessfulSignIn({ ok: false, status: 404 })

      const { GET } = await import("../../../app/api/auth/steam/callback/route")
      const res = await GET(new NextRequest(makeCallbackUrl(`https://steamcommunity.com/openid/id/${OWNER}`)))
      await new Promise((r) => setTimeout(r, 0))

      expect(res.status).toBe(200)
      expect(errorSpy).toHaveBeenCalledWith(expect.stringContaining("sync"), expect.anything())
    })

    it("logs a sync network failure and still signs in", async () => {
      mockFetch
        .mockResolvedValueOnce({ text: vi.fn().mockResolvedValue("is_valid:true"), ok: true })
        .mockResolvedValueOnce({
          json: vi.fn().mockResolvedValue({
            response: { players: [{ personaname: "TestPlayer", avatarfull: "" }] },
          }),
          ok: true,
        })
        .mockRejectedValueOnce(new Error("ECONNREFUSED"))

      const { GET } = await import("../../../app/api/auth/steam/callback/route")
      const res = await GET(new NextRequest(makeCallbackUrl(`https://steamcommunity.com/openid/id/${OWNER}`)))
      await new Promise((r) => setTimeout(r, 0))

      expect(res.status).toBe(200)
      expect(errorSpy).toHaveBeenCalledWith(expect.stringContaining("sync"), expect.anything())
    })
  })

  describe("Steam call hygiene", () => {
    const OWNER = "76561198000000001"

    it("gives every Steam call an abort signal", async () => {
      mockFetch
        .mockResolvedValueOnce({ text: vi.fn().mockResolvedValue("is_valid:true"), ok: true })
        .mockResolvedValueOnce({
          json: vi.fn().mockResolvedValue({ response: { players: [{ personaname: "P", avatarfull: "" }] } }),
          ok: true,
        })
        .mockResolvedValueOnce({ ok: true })

      const { GET } = await import("../../../app/api/auth/steam/callback/route")
      await GET(new NextRequest(makeCallbackUrl(`https://steamcommunity.com/openid/id/${OWNER}`)))

      expect(mockFetch.mock.calls[0][1].signal).toBeInstanceOf(AbortSignal)
      expect(mockFetch.mock.calls[1][1].signal).toBeInstanceOf(AbortSignal)
    })

    it("redirects with steam_unavailable when the OpenID verification call fails", async () => {
      const { createSessionToken } = await import("@/lib/auth")
      mockFetch.mockRejectedValueOnce(new DOMException("timed out", "TimeoutError"))

      const { GET } = await import("../../../app/api/auth/steam/callback/route")
      const res = await GET(new NextRequest(makeCallbackUrl(`https://steamcommunity.com/openid/id/${OWNER}`)))

      expect(res.headers.get("location")).toContain("/login?error=steam_unavailable")
      expect(createSessionToken).not.toHaveBeenCalled()
    })

    it("does not log the player's name or Steam ID", async () => {
      mockFetch
        .mockResolvedValueOnce({ text: vi.fn().mockResolvedValue("is_valid:true"), ok: true })
        .mockResolvedValueOnce({
          json: vi.fn().mockResolvedValue({
            response: { players: [{ personaname: "SecretPersona", avatarfull: "" }] },
          }),
          ok: true,
        })
        .mockResolvedValueOnce({ ok: true })

      const { GET } = await import("../../../app/api/auth/steam/callback/route")
      await GET(new NextRequest(makeCallbackUrl(`https://steamcommunity.com/openid/id/${OWNER}`)))

      const logged = [...logSpy.mock.calls, ...errorSpy.mock.calls].flat().map(String).join(" ")
      expect(logged).not.toContain("SecretPersona")
      expect(logged).not.toContain(OWNER)
    })
  })
})
