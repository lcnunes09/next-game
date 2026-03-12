/**
 * Unit tests for lib/secret.ts
 *
 * Covers:
 * - Returns Uint8Array encoded from AUTH_SECRET env var
 * - Falls back to the default dev string when AUTH_SECRET is unset
 */
import { describe, it, expect, afterEach } from "vitest"
import { getAuthSecret } from "@/lib/secret"

describe("getAuthSecret", () => {
  const original = process.env.AUTH_SECRET

  afterEach(() => {
    process.env.AUTH_SECRET = original
  })

  it("returns a Uint8Array encoded from AUTH_SECRET env var", () => {
    process.env.AUTH_SECRET = "my-super-secret-key"
    const result = getAuthSecret()
    // Check by constructor name to avoid cross-realm instanceof issues
    expect(result.constructor.name).toBe("Uint8Array")
    expect(new TextDecoder().decode(result)).toBe("my-super-secret-key")
  })

  it("falls back to the hardcoded dev string when AUTH_SECRET is unset", () => {
    delete process.env.AUTH_SECRET
    const result = getAuthSecret()
    expect(result.constructor.name).toBe("Uint8Array")
    expect(result.length).toBeGreaterThan(0)
  })
})
