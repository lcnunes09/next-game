/**
 * Integration tests for app/api/auth/steam/callback/route.ts
 *
 * Tests:
 * - Redirects to /login?error=verification_failed when Steam verification fails
 * - Redirects to /login?error=invalid_id when claimed_id format is wrong
 * - Sets ng_session cookie on successful auth
 * - Redirects to /library on success
 * - Extracts SteamID correctly from OpenID claimed_id
 */
import { describe, it, expect, vi, beforeEach } from "vitest"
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
        json: vi.fn().mockResolvedValue({ response: { players: [] } }),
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

  it("uses fallback name 'User {last6}' when STEAM_API_KEY is not set", async () => {
    delete process.env.STEAM_API_KEY
    const { createSessionToken } = await import("@/lib/auth")
    mockFetch
      .mockResolvedValueOnce({ text: vi.fn().mockResolvedValue("is_valid:true"), ok: true })
      // No profile fetch should happen when apiKey is empty
      .mockResolvedValueOnce({ ok: true }) // background sync

    const { GET } = await import("../../../app/api/auth/steam/callback/route")
    const req = new NextRequest(
      makeCallbackUrl("https://steamcommunity.com/openid/id/76561198000000001")
    )
    await GET(req)

    // createSessionToken should have been called with the fallback name
    expect(createSessionToken).toHaveBeenCalledWith(
      expect.objectContaining({ name: expect.stringContaining("000001") })
    )
  })

  it("uses fallback name when Steam profile fetch returns no players", async () => {
    const { createSessionToken } = await import("@/lib/auth")
    mockFetch
      .mockResolvedValueOnce({ text: vi.fn().mockResolvedValue("is_valid:true"), ok: true })
      // Profile fetch returns empty players array
      .mockResolvedValueOnce({
        json: vi.fn().mockResolvedValue({ response: { players: [] } }),
        ok: true,
      })
      .mockResolvedValueOnce({ ok: true })

    const { GET } = await import("../../../app/api/auth/steam/callback/route")
    const req = new NextRequest(
      makeCallbackUrl("https://steamcommunity.com/openid/id/76561198000000001")
    )
    await GET(req)

    expect(createSessionToken).toHaveBeenCalledWith(
      expect.objectContaining({ name: expect.stringMatching(/User/) })
    )
  })
})
