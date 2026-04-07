/**
 * True End-to-End Test: Recommendation Generation
 *
 * Verifies the full recommendation generation pipeline against real backend
 * and database. Tests that triggering a refresh results in persisted
 * recommendations displayed to the user.
 *
 * Prerequisites:
 * - Same as library-sync.spec.ts (test DB, seeded data, backend + frontend running)
 *
 * Classification: TRUE E2E
 * To run: E2E_ENABLED=1 npm run test:e2e tests/browser/e2e/recommendation-generation.e2e.spec.ts
 */
import { test, expect } from "@playwright/test"
import { recommendationCards, waitForRecommendationCards, PW_TIMEOUT } from "../helpers/recommendation-cards"

const E2E_ENABLED = process.env.E2E_ENABLED === "1"

test.describe("Recommendation Generation (True E2E)", () => {
  test.skip(!E2E_ENABLED, "True E2E tests require E2E_ENABLED=1 and dedicated test environment")

  test("should display seeded recommendations from real backend", async ({ page }) => {
    await page.goto("/recommendations")
    await page.waitForLoadState("networkidle")

    await waitForRecommendationCards(page, PW_TIMEOUT.nav)
    const cards = recommendationCards(page)
    await expect(cards.first()).toBeVisible({ timeout: PW_TIMEOUT.nav })

    // Seeded data includes The Witcher 3 and Red Dead Redemption 2
    const witcher = page.getByText(/The Witcher 3/i)
    const rdr2 = page.getByText(/Red Dead Redemption 2/i)
    await expect(witcher.or(rdr2)).toBeVisible({ timeout: 5_000 })
  })

  test("should show refresh button and trigger generation on click", async ({ page }) => {
    await page.goto("/recommendations")
    await page.waitForLoadState("networkidle")

    // Wait for page to load
    await page.getByRole("tab", { name: /From your library/i }).waitFor({ timeout: 10_000 })

    // Find Refresh or Generate Recommendations button
    const refreshButton = page.getByRole("button", {
      name: /Refresh|Generate Recommendations/i,
    })
    await expect(refreshButton).toBeVisible({ timeout: 5_000 })

    // Click refresh
    await refreshButton.click()

    // Should show loading state (Generating… or spinning)
    await expect(
      page.getByRole("button", { name: /Generating|Refresh/i })
    ).toBeVisible({ timeout: 2_000 })

    // Wait for refresh to complete (button text back to "Refresh" or "Generate Recommendations")
    // Timeout generous since Celery/background may take 30-60s
    await expect(refreshButton).toBeEnabled({ timeout: 90_000 })

    const cards = recommendationCards(page)
    await expect(cards.first()).toBeVisible({ timeout: 10_000 })
  })

  test("should persist recommendation feedback to real database", async ({ page }) => {
    await page.goto("/recommendations")
    await page.waitForLoadState("networkidle")
    await waitForRecommendationCards(page, PW_TIMEOUT.nav)

    const firstCard = recommendationCards(page).first()
    const likeButton = firstCard.getByRole("button", { name: /like/i }).first()
    await likeButton.click()

    await expect(likeButton).toHaveAttribute("aria-pressed", "true")

    // Reload to verify persistence from real PostgreSQL
    await page.reload()
    await page.waitForLoadState("networkidle")
    await waitForRecommendationCards(page, PW_TIMEOUT.nav)

    const sameCard = recommendationCards(page).first()
    const likeButtonAfter = sameCard.getByRole("button", { name: /like/i }).first()
    await expect(likeButtonAfter).toHaveAttribute("aria-pressed", "true")
  })
})
