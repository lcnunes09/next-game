/**
 * E2E tests for the Recommendations page (Rendering & Display)
 *
 * These tests verify that the recommendations page renders correctly with mocked data.
 * For feedback behavior (like, dislike, dismiss) persistence, see feedback-persistence.spec.ts
 *
 * Covers:
 * - Page renders and loads recommendation cards
 * - Match percentage is displayed
 * - AI explanation expands on button click
 * - HLTB time estimates are shown
 * - IGDB score is shown
 */
import { test, expect } from "@playwright/test"
import { mockApiRoutes } from "../helpers/mock-api"

test.describe("Recommendations", () => {
  test.beforeEach(async ({ page }) => {
    // Install route mocks before navigating so all API calls are intercepted
    await mockApiRoutes(page)
    await page.goto("/recommendations")
    // Wait for the main content area to be ready
    await page.waitForLoadState("domcontentloaded")
  })

  test("recommendation cards are displayed", async ({ page }) => {
    // Hades is in the mock data — wait for its heading to appear
    await expect(page.getByRole("heading", { name: "Hades" }).first()).toBeVisible({ timeout: 10_000 })
  })

  test("recommendation shows match percentage", async ({ page }) => {
    // score: 0.91 → 91%
    await expect(page.getByText("91%").first()).toBeVisible({ timeout: 10_000 })
  })

  test("AI explanation expands on button click", async ({ page }) => {
    const explBtn = page.getByText(/Why you'd like this/i).first()
    await expect(explBtn).toBeVisible({ timeout: 15_000 })
    await explBtn.click()
    // When explanation_text is pre-loaded the component shows it directly without
    // an API call. The mock rec has: "challenging action games, Hades is a perfect fit."
    await expect(page.getByText(/challenging action games/i).first()).toBeVisible({ timeout: 10_000 })
  })

  test("HLTB main story time is shown on a card", async ({ page }) => {
    // hltb_main: 26.0 → formatHltb renders "26.0h"
    await expect(page.getByText(/26\.0h/).first()).toBeVisible({ timeout: 10_000 })
  })

  test("IGDB community score is shown on a card", async ({ page }) => {
    // igdb_rating: 90.0 → component renders Math.round(90.0) = "90" (no /100 suffix)
    // Use a locator scoped to the recommendations area to avoid other "90" values
    await expect(
      page.locator("span").filter({ hasText: /^90$/ }).first()
    ).toBeVisible({ timeout: 10_000 })
  })

  // NOTE: Feedback behavior tests (like, dislike, dismiss) have been moved to
  // feedback-persistence.spec.ts for proper integration testing with real backend
})
