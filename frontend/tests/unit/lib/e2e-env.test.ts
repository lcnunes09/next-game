/**
 * The E2E/a11y gate must run with no real secrets: Playwright generates a
 * throwaway AUTH_SECRET/API_SECRET_KEY, points the app at a dedicated port and
 * an unreachable backend, and never loads the root .env.
 */
import { describe, it, expect } from "vitest"
import { readFileSync } from "fs"
import path from "path"
import { E2E_PORT, prepareE2eEnv } from "../../helpers/e2e-env"

function freshEnv(extra: Record<string, string> = {}): NodeJS.ProcessEnv {
  return { ...extra } as NodeJS.ProcessEnv
}

describe("prepareE2eEnv", () => {
  it("generates distinct secrets that satisfy the 32-character minimum", () => {
    const env = freshEnv()
    prepareE2eEnv(env, { ci: false })
    expect(env.AUTH_SECRET).toMatch(/^[0-9a-f]{64}$/)
    expect(env.API_SECRET_KEY).toMatch(/^[0-9a-f]{64}$/)
    expect(env.AUTH_SECRET).not.toBe(env.API_SECRET_KEY)
  })

  it("replaces secrets inherited from the shell so a real value never reaches the gate", () => {
    const inherited = "inherited-from-shell-".repeat(2)
    const env = freshEnv({ AUTH_SECRET: inherited, API_SECRET_KEY: inherited })
    prepareE2eEnv(env, { ci: false })
    expect(env.AUTH_SECRET).not.toContain("inherited")
    expect(env.API_SECRET_KEY).not.toContain("inherited")
  })

  it("keeps the same secrets when called again in a worker", () => {
    const env = freshEnv()
    prepareE2eEnv(env, { ci: false })
    const { AUTH_SECRET, API_SECRET_KEY } = env
    prepareE2eEnv(env, { ci: false })
    expect(env.AUTH_SECRET).toBe(AUTH_SECRET)
    expect(env.API_SECRET_KEY).toBe(API_SECRET_KEY)
  })

  it("generates different secrets for different runs", () => {
    const a = freshEnv()
    const b = freshEnv()
    prepareE2eEnv(a, { ci: false })
    prepareE2eEnv(b, { ci: false })
    expect(a.AUTH_SECRET).not.toBe(b.AUTH_SECRET)
  })

  it("targets a dedicated port and an unreachable backend", () => {
    const env = freshEnv({ BASE_URL: "http://localhost:3000", BACKEND_URL: "http://localhost:8000" })
    prepareE2eEnv(env, { ci: false })
    expect(env.BASE_URL).toBe(`http://localhost:${E2E_PORT}`)
    expect(env.NEXTAUTH_URL).toBe(`http://localhost:${E2E_PORT}`)
    expect(env.BACKEND_URL).toBe("http://127.0.0.1:9")
    expect(E2E_PORT).not.toBe(3000)
  })

  it("leaves the environment alone in CI, where the workflow supplies the server and secrets", () => {
    const supplied = "supplied-by-the-workflow-".repeat(2)
    const env = freshEnv({ AUTH_SECRET: supplied, BASE_URL: "http://localhost:3000" })
    prepareE2eEnv(env, { ci: true })
    expect(env.AUTH_SECRET).toBe(supplied)
    expect(env.BASE_URL).toBe("http://localhost:3000")
    expect(env.API_SECRET_KEY).toBeUndefined()
  })
})

describe("secret-free test configuration", () => {
  const root = path.resolve(__dirname, "../../..")

  it("playwright.config.ts does not load the root .env", () => {
    const src = readFileSync(path.join(root, "playwright.config.ts"), "utf8")
    expect(src).not.toMatch(/dotenv/)
  })

  it("vitest.config.ts does not load the root .env", () => {
    const src = readFileSync(path.join(root, "vitest.config.ts"), "utf8")
    expect(src).not.toMatch(/dotenv/)
  })
})
