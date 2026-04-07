/**
 * True End-to-End Test: Authentication Flow
 *
 * Verifies authentication behavior against the real application stack.
 *
 * What is tested:
 * - Unauthenticated users are redirected to /login
 * - Login page displays Steam sign-in option
 *
 * What is NOT tested (requires real Steam):
 * - Actual Steam OpenID redirect and callback
 *
 * Classification: TRUE E2E
 * To run: E2E_ENABLED=1 npm run test:e2e tests/browser/e2e/auth.e2e.spec.ts
 */
import { test, expect } from "@playwright/test"

const E2E_ENABLED = process.env.E2E_ENABLED === "1"

test.describe("Auth (True E2E)", () => {
  test.skip(!E2E_ENABLED, "True E2E tests require E2E_ENABLED=1 and dedicated test environment")

  test("unauthenticated user is redirected to login when accessing protected route", async ({
    context,
    page,
  }) => {
    await context.clearCookies()
    await page.goto("/library")
    await page.waitForLoadState("networkidle")

    expect(page.url()).toContain("/login")
  })

  test("login page displays Steam sign-in option", async ({ context, page }) => {
    await context.clearCookies()
    await page.goto("/login")
    await page.waitForLoadState("networkidle")

    const steamLink = page.getByRole("link", { name: /sign in through steam/i })
    await expect(steamLink).toBeVisible()
    expect(await steamLink.getAttribute("href")).toContain("/api/auth/steam/login")
  })
})
