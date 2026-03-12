/**
 * Integration tests for app/api/session/route.ts
 *
 * Tests:
 * - Returns 401 when no session
 * - Returns session data when authenticated
 */
import { describe, it, expect, vi, beforeEach } from "vitest"

vi.mock("@/lib/auth", () => ({
  getSession: vi.fn(),
}))

describe("Session route", () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  it("returns 401 when no session cookie", async () => {
    const { getSession } = await import("@/lib/auth")
    ;(getSession as ReturnType<typeof vi.fn>).mockResolvedValue(null)

    const { GET } = await import("../../../app/api/session/route")
    const res = await GET()
    expect(res.status).toBe(401)
    const body = await res.json()
    expect(body).toBeNull()
  })

  it("returns session data when authenticated", async () => {
    const { getSession } = await import("@/lib/auth")
    const mockSession = { steamId: "76561198000000001", name: "TestPlayer", avatar: "" }
    ;(getSession as ReturnType<typeof vi.fn>).mockResolvedValue(mockSession)

    const { GET } = await import("../../../app/api/session/route")
    const res = await GET()
    expect(res.status).toBe(200)
    const body = await res.json()
    expect(body.steamId).toBe("76561198000000001")
    expect(body.name).toBe("TestPlayer")
  })
})
