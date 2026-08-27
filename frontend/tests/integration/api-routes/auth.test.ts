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
global.fetch = mockFetch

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
  // The route handler itself logs each step of the OAuth flow ("[Steam
  // Callback] Verifying OpenID...", etc.) — real, intentional production
  // logging for debugging a security-sensitive flow, not something to
  // change. Silenced here only, so a clean local `npm test` run isn't
  // buried in expected step-by-step noise from every one of this file's
  // cases; left untouched everywhere else in the app.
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
    global.fetch = mockFetch
    process.env.STEAM_API_KEY = "test-steam-key"
    process.env.BACKEND_URL = "http://test-backend:8000"
    process.env.API_SECRET_KEY = "test-steam-callback-api-secret-32chars!!"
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
})
