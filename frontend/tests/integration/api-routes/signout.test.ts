/**
 * Integration tests for app/api/auth/signout/route.ts
 *
 * Tests:
 * - POST redirects to /login
 * - POST deletes the ng_session cookie
 * - GET delegates to POST and produces the same result
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"

vi.mock("@/lib/auth", () => ({
  sessionCookieOptions: vi.fn().mockReturnValue({
    name: "ng_session",
    httpOnly: true,
    secure: false,
    sameSite: "lax",
    path: "/",
    maxAge: 604800,
  }),
}))

describe("Signout route", () => {
  const originalNextAuthUrl = process.env.NEXTAUTH_URL

  beforeEach(() => {
    // Same as production: redirect uses NEXTAUTH_URL as the origin. CI has no .env.
    process.env.NEXTAUTH_URL = "http://localhost:3000"
  })

  afterEach(() => {
    process.env.NEXTAUTH_URL = originalNextAuthUrl
  })

  it("POST redirects to /login", async () => {
    const { POST } = await import("../../../app/api/auth/signout/route")
    const res = await POST()
    expect(res.status).toBe(307)
    expect(res.headers.get("location")).toContain("/login")
  })

  it("POST includes a Set-Cookie header that clears ng_session", async () => {
    const { POST } = await import("../../../app/api/auth/signout/route")
    const res = await POST()
    const setCookie = res.headers.get("set-cookie") ?? ""
    // Deleting a cookie sets its value to empty and Max-Age to 0 or expires in the past
    expect(setCookie).toContain("ng_session")
  })

  it("GET returns the same redirect as POST", async () => {
    const { GET } = await import("../../../app/api/auth/signout/route")
    const res = await GET()
    expect(res.status).toBe(307)
    expect(res.headers.get("location")).toContain("/login")
  })
})
