/**
 * Unit tests for lib/secret.ts
 *
 * Covers:
 * - getAuthSecret: Uint8Array from AUTH_SECRET, validation errors
 * - getApiSecretKey: string from API_SECRET_KEY, validation errors
 */
import { describe, it, expect, afterEach } from "vitest"
import { getAuthSecret, getApiSecretKey } from "@/lib/secret"

const validAuth =
  "0123456789abcdef0123456789abcdef" // 32 chars
const validApi =
  "fedcba9876543210fedcba9876543210" // 32 chars

describe("getAuthSecret", () => {
  const original = process.env.AUTH_SECRET

  afterEach(() => {
    if (original === undefined) {
      delete process.env.AUTH_SECRET
    } else {
      process.env.AUTH_SECRET = original
    }
  })

  it("returns a Uint8Array encoded from AUTH_SECRET env var", () => {
    process.env.AUTH_SECRET = validAuth
    const result = getAuthSecret()
    expect(result.constructor.name).toBe("Uint8Array")
    expect(new TextDecoder().decode(result)).toBe(validAuth)
  })

  it("trims whitespace before length check", () => {
    process.env.AUTH_SECRET = `  ${validAuth}  `
    const result = getAuthSecret()
    expect(new TextDecoder().decode(result)).toBe(validAuth)
  })

  it("throws when AUTH_SECRET is unset", () => {
    delete process.env.AUTH_SECRET
    expect(() => getAuthSecret()).toThrow(/AUTH_SECRET must be set/)
  })

  it("throws when AUTH_SECRET is too short", () => {
    process.env.AUTH_SECRET = "short"
    expect(() => getAuthSecret()).toThrow(/AUTH_SECRET must be set/)
  })
})

describe("getApiSecretKey", () => {
  const original = process.env.API_SECRET_KEY

  afterEach(() => {
    if (original === undefined) {
      delete process.env.API_SECRET_KEY
    } else {
      process.env.API_SECRET_KEY = original
    }
  })

  it("returns the API secret string", () => {
    process.env.API_SECRET_KEY = validApi
    expect(getApiSecretKey()).toBe(validApi)
  })

  it("trims whitespace before length check", () => {
    process.env.API_SECRET_KEY = `  ${validApi}  `
    expect(getApiSecretKey()).toBe(validApi)
  })

  it("throws when API_SECRET_KEY is unset", () => {
    delete process.env.API_SECRET_KEY
    expect(() => getApiSecretKey()).toThrow(/API_SECRET_KEY must be set/)
  })

  it("throws when API_SECRET_KEY is too short", () => {
    process.env.API_SECRET_KEY = "tooshort"
    expect(() => getApiSecretKey()).toThrow(/API_SECRET_KEY must be set/)
  })
})
