/**
 * E2E tests for the Settings page
 *
 * Covers:
 * - Page renders without an error boundary
 * - Profile section is visible
 * - Settings navigation/sections are present
 * - Sign out link is reachable from the nav bar
 */
import { test, expect } from "@playwright/test"
import { mockApiRoutes } from "./helpers/mock-api"

test.describe("Settings", () => {
  test.beforeEach(async ({ page }) => {
    await mockApiRoutes(page)
    await page.goto("/settings")
    await page.waitForLoadState("domcontentloaded")
  })

  test("settings page renders without error", async ({ page }) => {
    await expect(page.locator("body")).toBeVisible()
    await expect(page.getByText(/500|error occurred|something went wrong/i)).not.toBeVisible()
  })

  test("profile section is visible", async ({ page }) => {
    await expect(page.getByText(/Profile/i).first()).toBeVisible({ timeout: 10_000 })
  })

  test("at least one settings section is present", async ({ page }) => {
    // Settings pages always have headings — look for any h2/h3 section heading
    const sectionHeading = page.locator("h2, h3").first()
    await expect(sectionHeading).toBeVisible({ timeout: 10_000 })
  })

  test("Sign out option is accessible from the nav dropdown", async ({ page }) => {
    // The settings page fetches session client-side, so NavBar renders after hydration.
    // Wait for the user's name to appear in the header button before interacting.
    const userDropdown = page.getByRole("button", { name: /E2E TestPlayer/i })
    await userDropdown.waitFor({ timeout: 10_000 })
    await userDropdown.click()
    // Scope to the banner to avoid matching the separate Sign out button in the settings body.
    await expect(
      page.getByRole("banner").getByRole("button", { name: /Sign out/i })
    ).toBeVisible({ timeout: 5_000 })
  })
})
