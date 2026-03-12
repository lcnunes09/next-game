/**
 * Unit tests for lib/auth.ts
 *
 * Covers:
 * - sessionCookieOptions: returns the expected cookie shape
 * - createSessionToken: delegates to SignJWT with HS256 and returns a JWT string
 * - getSession: returns null when ng_session cookie is absent
 * - getSession: returns null when JWT verification fails
 * - getSession: returns the decoded Session payload when JWT is valid
 *
 * Note: jose uses TextEncoder internally for signing. In a jsdom environment
 * TextEncoder returns a Uint8Array from a different VM realm, which fails jose's
 * `instanceof Uint8Array` guard. We mock jose to keep these tests environment-
 * agnostic and focused on what lib/auth.ts actually does.
 */
import { describe, it, expect, vi, beforeEach } from "vitest"

vi.mock("@/lib/secret", () => ({
  getAuthSecret: vi.fn().mockReturnValue(Buffer.from("test-auth-secret-must-be-32-chars!!")),
}))

// Module-level spies referenced inside the vi.mock factory below
const mockSign = vi.fn().mockResolvedValue("mock.jwt.token")
const mockJwtVerify = vi.fn()

// SignJWT must be mocked as a constructor (regular function, not arrow function)
vi.mock("jose", () => ({
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  SignJWT: vi.fn().mockImplementation(function (this: any) {
    this.setProtectedHeader = vi.fn().mockReturnThis()
    this.setIssuedAt = vi.fn().mockReturnThis()
    this.setExpirationTime = vi.fn().mockReturnThis()
    this.sign = mockSign
    return this
  }),
  jwtVerify: mockJwtVerify,
}))

const mockGet = vi.fn()
vi.mock("next/headers", () => ({
  cookies: vi.fn().mockResolvedValue({ get: mockGet }),
}))

describe("sessionCookieOptions", () => {
  it("returns a cookie config with name ng_session", async () => {
    const { sessionCookieOptions } = await import("@/lib/auth")
    expect(sessionCookieOptions().name).toBe("ng_session")
  })

  it("sets httpOnly to true", async () => {
    const { sessionCookieOptions } = await import("@/lib/auth")
    expect(sessionCookieOptions().httpOnly).toBe(true)
  })

  it("sets maxAge to 7 days in seconds", async () => {
    const { sessionCookieOptions } = await import("@/lib/auth")
    expect(sessionCookieOptions().maxAge).toBe(7 * 24 * 60 * 60)
  })
})

describe("createSessionToken", () => {
  it("returns the JWT string produced by SignJWT", async () => {
    const { createSessionToken } = await import("@/lib/auth")
    const token = await createSessionToken({ steamId: "123", name: "User", avatar: "" })
    expect(token).toBe("mock.jwt.token")
  })

  it("signs with HS256 algorithm header", async () => {
    const { SignJWT } = await import("jose")
    const { createSessionToken } = await import("@/lib/auth")
    await createSessionToken({ steamId: "123", name: "User", avatar: "" })
    const instance = (SignJWT as ReturnType<typeof vi.fn>).mock.results.at(-1)?.value
    expect(instance.setProtectedHeader).toHaveBeenCalledWith({ alg: "HS256" })
  })
})

describe("getSession", () => {
  beforeEach(() => {
    mockGet.mockReset()
    mockJwtVerify.mockReset()
  })

  it("returns null when the ng_session cookie is absent", async () => {
    mockGet.mockReturnValue(undefined)
    const { getSession } = await import("@/lib/auth")
    expect(await getSession()).toBeNull()
  })

  it("returns null when JWT verification throws (invalid or expired token)", async () => {
    mockGet.mockReturnValue({ value: "bad-token" })
    mockJwtVerify.mockRejectedValue(new Error("JWTExpired"))
    const { getSession } = await import("@/lib/auth")
    expect(await getSession()).toBeNull()
  })

  it("returns the decoded session payload when the JWT is valid", async () => {
    mockGet.mockReturnValue({ value: "valid.jwt.token" })
    mockJwtVerify.mockResolvedValue({
      payload: { steamId: "76561198000000001", name: "TestUser", avatar: "https://cdn.example.com/a.jpg" },
    })
    const { getSession } = await import("@/lib/auth")
    const result = await getSession()
    expect(result?.steamId).toBe("76561198000000001")
    expect(result?.name).toBe("TestUser")
  })
})
