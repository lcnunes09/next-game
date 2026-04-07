/**
 * E2E tests for Authentication
 *
 * Covers:
 * - Unauthenticated users are redirected to /login
 * - The login page is accessible without redirect loops
 * - The Steam sign-in button is visible and correct
 *
 * NOTE: These tests verify UNAUTHENTICATED behaviour.
 * context.clearCookies() overrides the default storageState set in playwright.config.ts.
 */
import { test, expect } from "@playwright/test"

test.describe("Authentication", () => {
  test.describe("Unauthenticated access", () => {
    // Clear the pre-seeded auth cookie so we test as an anonymous user
    test.beforeEach(async ({ context }) => {
      await context.clearCookies()
    })

    test("visiting protected routes redirects to login", async ({ page }) => {
      // Test one representative protected route (all use same middleware)
      await page.goto("/library")
      await expect(page).toHaveURL(/\/login/)
    })

    test("Steam sign-in button is visible on login page", async ({ page }) => {
      await page.goto("/login")
      await page.waitForLoadState("domcontentloaded")
      // The button is an <a> with href="/api/auth/steam/login" and text "Sign in through Steam"
      await expect(
        page.getByRole("link", { name: /Sign in through Steam/i })
      ).toBeVisible({ timeout: 10_000 })
    })
  })
})
