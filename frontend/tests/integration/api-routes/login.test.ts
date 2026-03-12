/**
 * Integration tests for app/api/auth/steam/login/route.ts
 *
 * Tests:
 * - Redirects to the Steam OpenID endpoint
 * - Redirect URL contains all required openid params
 * - return_to uses NEXTAUTH_URL from env
 * - Falls back to localhost:3000 when NEXTAUTH_URL is not set
 */
import { describe, it, expect, beforeEach, afterEach } from "vitest"
import { NextRequest } from "next/server"

describe("Steam login route", () => {
  const originalUrl = process.env.NEXTAUTH_URL

  afterEach(() => {
    process.env.NEXTAUTH_URL = originalUrl
  })

  async function callLogin() {
    // Dynamic import so env var changes take effect per test
    const { GET } = await import("../../../app/api/auth/steam/login/route")
    const req = new NextRequest("http://localhost:3000/api/auth/steam/login")
    return GET()
  }

  it("redirects to the Steam OpenID login endpoint", async () => {
    process.env.NEXTAUTH_URL = "http://localhost:3000"
    const res = await callLogin()
    expect(res.status).toBe(307)
    const location = res.headers.get("location") ?? ""
    expect(location).toContain("steamcommunity.com/openid/login")
  })

  it("includes openid.mode=checkid_setup in the redirect URL", async () => {
    process.env.NEXTAUTH_URL = "http://localhost:3000"
    const res = await callLogin()
    const location = res.headers.get("location") ?? ""
    expect(location).toContain("openid.mode=checkid_setup")
  })

  it("sets return_to to the callback URL derived from NEXTAUTH_URL", async () => {
    process.env.NEXTAUTH_URL = "http://myapp.example.com"
    const res = await callLogin()
    const location = decodeURIComponent(res.headers.get("location") ?? "")
    expect(location).toContain("myapp.example.com/api/auth/steam/callback")
  })

  it("falls back to localhost:3000 when NEXTAUTH_URL is unset", async () => {
    delete process.env.NEXTAUTH_URL
    const res = await callLogin()
    const location = decodeURIComponent(res.headers.get("location") ?? "")
    expect(location).toContain("localhost:3000")
  })
})
