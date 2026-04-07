/**
 * True End-to-End Test: Feedback Persistence
 *
 * Verifies that recommendation feedback (like, dislike, dismiss) persists
 * across page reloads when using the real backend and PostgreSQL.
 *
 * Prerequisites: Same as library-sync.e2e.spec.ts
 * - TEST_DATABASE_URL, seeded data, backend + frontend running
 *
 * To run: E2E_ENABLED=1 npm run test:e2e tests/browser/e2e/feedback-persistence.e2e.spec.ts
 */
import { test, expect } from "@playwright/test"
import { recommendationCards, waitForRecommendationCards, PW_TIMEOUT } from "../helpers/recommendation-cards"

const E2E_ENABLED = process.env.E2E_ENABLED === "1"

test.describe("Feedback Persistence (True E2E)", () => {
  test.skip(!E2E_ENABLED, "True E2E tests require E2E_ENABLED=1 and dedicated test environment")

  test("Like feedback persists after page reload", async ({ page }) => {
    await page.goto("/recommendations")
    await page.waitForLoadState("networkidle")

    await waitForRecommendationCards(page, PW_TIMEOUT.nav)
    const firstCard = recommendationCards(page).first()
    const gameName = await firstCard.locator("h3").textContent()

    const likeButton = firstCard.getByRole("button", { name: "Like" }).first()
    await likeButton.click()
    await expect(likeButton).toHaveAttribute("aria-pressed", "true")

    await page.reload()
    await page.waitForLoadState("networkidle")
    await waitForRecommendationCards(page, PW_TIMEOUT.nav)

    const sameCard = recommendationCards(page).filter({ hasText: gameName! })
    const likeAfter = sameCard.getByRole("button", { name: "Like" }).first()
    await expect(likeAfter).toHaveAttribute("aria-pressed", "true")
  })

  test("Dislike feedback persists after page reload", async ({ page }) => {
    await page.goto("/recommendations")
    await page.waitForLoadState("networkidle")

    await waitForRecommendationCards(page, PW_TIMEOUT.nav)
    const cards = recommendationCards(page)
    const secondCard = cards.nth(1)
    const gameName = await secondCard.locator("h3").textContent()

    const dislikeButton = secondCard.getByRole("button", { name: "Dislike" }).first()
    await dislikeButton.click()
    await expect(dislikeButton).toHaveAttribute("aria-pressed", "true")

    await page.reload()
    await page.waitForLoadState("networkidle")
    await waitForRecommendationCards(page, PW_TIMEOUT.nav)

    const sameCard = recommendationCards(page).filter({ hasText: gameName! })
    const dislikeAfter = sameCard.getByRole("button", { name: "Dislike" }).first()
    await expect(dislikeAfter).toHaveAttribute("aria-pressed", "true")
  })

  test("Dismissed game does not reappear after reload", async ({ page }) => {
    await page.goto("/recommendations")
    await page.waitForLoadState("networkidle")

    await waitForRecommendationCards(page, PW_TIMEOUT.nav)
    const cards = recommendationCards(page)
    const initialCount = await cards.count()
    const lastCard = cards.nth(initialCount - 1)
    const gameName = await lastCard.locator("h3").textContent()

    const dismissButton = lastCard.getByRole("button", { name: "Dismiss" }).first()
    await dismissButton.click()
    await expect(lastCard).not.toBeVisible()

    await page.reload()
    await page.waitForLoadState("networkidle")
    await waitForRecommendationCards(page, PW_TIMEOUT.nav)

    const dismissedCard = recommendationCards(page).filter({ hasText: gameName! })
    await expect(dismissedCard).not.toBeVisible()
  })
})
