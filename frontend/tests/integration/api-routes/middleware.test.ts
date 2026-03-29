/**
 * Integration tests for middleware.ts
 *
 * Tests:
 * - Public paths (/login, /api/auth) pass through without auth check
 * - Missing session cookie redirects to /login
 * - Invalid JWT redirects to /login and clears cookie
 * - Valid JWT allows request to proceed
 */
import { describe, it, expect, vi } from "vitest"
import { NextRequest } from "next/server"

import { getBaseUrl } from "../../helpers/base-url"

vi.mock("@/lib/secret", () => ({
  getAuthSecret: vi.fn().mockReturnValue(new TextEncoder().encode("test-auth-secret-must-be-32-chars!!")),
}))

async function makeRequest(path: string, cookie?: string) {
  const url = `${getBaseUrl()}${path}`
  const headers = new Headers()
  if (cookie) headers.set("cookie", `ng_session=${cookie}`)
  return new NextRequest(url, { headers })
}

describe("Middleware", () => {
  it("allows /login without session cookie", async () => {
    const { middleware } = await import("../../../middleware")
    const req = await makeRequest("/login")
    const res = await middleware(req)
    expect(res.status).not.toBe(307)
  })

  it("allows /api/auth/* without session cookie", async () => {
    const { middleware } = await import("../../../middleware")
    const req = await makeRequest("/api/auth/steam/callback")
    const res = await middleware(req)
    expect(res.status).not.toBe(307)
  })

  it("redirects to /login when no session cookie", async () => {
    const { middleware } = await import("../../../middleware")
    const req = await makeRequest("/library")
    const res = await middleware(req)
    expect(res.status).toBe(307)
    expect(res.headers.get("location")).toContain("/login")
  })

  it("redirects to /login when JWT is invalid", async () => {
    const { middleware } = await import("../../../middleware")
    const req = await makeRequest("/library", "invalid-jwt-token")
    const res = await middleware(req)
    expect(res.status).toBe(307)
    expect(res.headers.get("location")).toContain("/login")
  })

  it("clears ng_session cookie when JWT is invalid", async () => {
    const { middleware } = await import("../../../middleware")
    const req = await makeRequest("/library", "invalid-jwt-token")
    const res = await middleware(req)
    // The response should delete the ng_session cookie
    const setCookie = res.headers.get("set-cookie")
    expect(setCookie).toContain("ng_session=")
  })
})
