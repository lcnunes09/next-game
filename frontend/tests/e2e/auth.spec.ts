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

    test("visiting root redirects to login", async ({ page }) => {
      await page.goto("/")
      await expect(page).toHaveURL(/\/login/)
    })

    test("visiting /library redirects to login", async ({ page }) => {
      await page.goto("/library")
      await expect(page).toHaveURL(/\/login/)
    })

    test("visiting /recommendations redirects to login", async ({ page }) => {
      await page.goto("/recommendations")
      await expect(page).toHaveURL(/\/login/)
    })

    test("visiting /stats redirects to login", async ({ page }) => {
      await page.goto("/stats")
      await expect(page).toHaveURL(/\/login/)
    })

    test("visiting /chat redirects to login", async ({ page }) => {
      await page.goto("/chat")
      await expect(page).toHaveURL(/\/login/)
    })

    test("visiting /settings redirects to login", async ({ page }) => {
      await page.goto("/settings")
      await expect(page).toHaveURL(/\/login/)
    })

    test("login page is accessible without redirect loop", async ({ page }) => {
      await page.goto("/login")
      await expect(page).toHaveURL(/\/login/)
      await expect(page.locator("body")).toBeVisible()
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
