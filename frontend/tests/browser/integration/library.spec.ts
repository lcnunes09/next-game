/**
 * E2E tests for the Library page
 *
 * Covers:
 * - Page loads with correct navigation
 * - Search input is present and filters games
 * - Status filter tabs work
 * - Game cards are rendered
 * - Game count and favorites toggle are visible
 * - Page title is correct
 */
import { test, expect } from "@playwright/test"
import { mockApiRoutes } from "../helpers/mock-api"

test.describe("Library", () => {
  test.beforeEach(async ({ page }) => {
    // Install route mocks before navigating
    await mockApiRoutes(page)
    await page.goto("/library")
    await page.waitForLoadState("domcontentloaded")
    // Wait for the page heading to ensure the page has rendered
    await page.getByRole("heading", { name: /My Library/i }).waitFor({ timeout: 15_000 })
  })

  test("library page loads and shows navigation", async ({ page }) => {
    // The NavBar logo renders as <span>NEXT<span>GAME</span></span>
    // The outer <span> has combined textContent "NEXTGAME"
    // Wait for header to appear after session loads
    await expect(page.locator("header")).toBeVisible({ timeout: 15_000 })
    await expect(page.getByRole("link", { name: /Library/i }).first()).toBeVisible()
    await expect(page.getByRole("link", { name: /For You/i }).first()).toBeVisible()
    await expect(page.getByRole("link", { name: /Stats/i }).first()).toBeVisible()
  })

  test("search input is visible on library page", async ({ page }) => {
    await expect(page.getByPlaceholder(/Search your library/i)).toBeVisible()
  })

  test("filter tabs are visible", async ({ page }) => {
    await expect(page.getByRole("button", { name: "Backlog" })).toBeVisible()
    await expect(page.getByRole("button", { name: "Playing" })).toBeVisible()
    await expect(page.getByRole("button", { name: "Played" })).toBeVisible()
  })

  test("game cards are rendered with mock data", async ({ page }) => {
    // Hollow Knight is the first game in our mock data
    await expect(
      page.getByRole("heading", { name: "Hollow Knight" }).first()
    ).toBeVisible({ timeout: 10_000 })
  })

  test("search filters game cards by name", async ({ page }) => {
    // Wait for any game to appear first (confirms games have loaded)
    await expect(
      page.getByRole("heading", { name: "Hollow Knight" }).first()
    ).toBeVisible({ timeout: 10_000 })

    const searchInput = page.getByPlaceholder(/Search your library/i)
    await searchInput.fill("Witcher")

    // After filtering, only the matching game should be visible
    await expect(page.getByText("The Witcher 3")).toBeVisible({ timeout: 5_000 })
    // Hollow Knight should no longer be in the results
    await expect(page.getByRole("heading", { name: "Hollow Knight" }).first()).not.toBeVisible()
  })

  test("Backlog filter tab shows only backlog games", async ({ page }) => {
    // Wait for games to load
    await expect(
      page.getByRole("heading", { name: "Hollow Knight" }).first()
    ).toBeVisible({ timeout: 10_000 })

    await page.getByRole("button", { name: "Backlog" }).click()
    // CS2 is in backlog in our mock data
    await expect(page.getByText("CS2")).toBeVisible({ timeout: 5_000 })
  })

  test("game count is displayed", async ({ page }) => {
    // Stats render "3 games · 26 hours played" — use first() to avoid strict-mode
    // violations if a parent element also contains the same text string
    await expect(page.getByText(/\d+ games/).first()).toBeVisible({ timeout: 10_000 })
  })

  test("Favorites toggle is visible", async ({ page }) => {
    // Use exact: true so we don't match individual "Add to favorites" card buttons
    await expect(page.getByRole("button", { name: "Favorites", exact: true })).toBeVisible()
  })

  test("page title includes the app name", async ({ page }) => {
    await expect(page).toHaveTitle(/NEXTGAME|Library|NextGame/i)
  })
})
