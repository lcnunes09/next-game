/**
 * True End-to-End Test: Library Sync
 *
 * This test verifies the complete library sync flow against a real backend
 * with a real database. It tests the full stack from browser to database.
 *
 * Prerequisites:
 * - TEST_DATABASE_URL must be set to a dedicated test database
 * - Test data must be seeded: python -m tests.fixtures.seed_test_data seed
 * - Backend must be running against the test database
 * - Frontend must be running and configured to use the test backend
 *
 * Classification: TRUE E2E
 * - Real browser (Playwright)
 * - Real Next.js frontend
 * - Real FastAPI backend
 * - Real PostgreSQL database
 * - Real persistence across requests
 *
 * This test is SKIPPED by default because it requires a dedicated test environment.
 * To run: E2E_ENABLED=1 npm run test:e2e tests/browser/e2e/
 */
import { test, expect } from "@playwright/test"

const E2E_ENABLED = process.env.E2E_ENABLED === "1"

test.describe("Library Sync (True E2E)", () => {
  test.skip(!E2E_ENABLED, "True E2E tests require E2E_ENABLED=1 and dedicated test environment")

  test("should display seeded library games", async ({ page }) => {
    // Navigate to library page
    await page.goto("/library")
    await page.waitForLoadState("networkidle")

    // Wait for library to load
    await page.getByRole("heading", { name: /My Library/i }).waitFor({ timeout: 10_000 })

    // Verify seeded games are displayed
    // Test data includes: Dota 2, Cyberpunk 2077, Elden Ring
    await expect(page.getByRole("heading", { name: "Dota 2" })).toBeVisible({ timeout: 10_000 })
    await expect(page.getByRole("heading", { name: "Cyberpunk 2077" })).toBeVisible()
    await expect(page.getByRole("heading", { name: "Elden Ring" })).toBeVisible()
  })

  test("should persist status changes across page reloads", async ({ page }) => {
    await page.goto("/library")
    await page.waitForLoadState("networkidle")

    // Find Elden Ring card (status: backlog in seed data) — GameCard has no
    // data-testid; this app's established e2e convention (see accessibility.spec.ts)
    // locates a card via its .group wrapper + h2[title] heading instead.
    const eldenRingCard = page.locator(".group").filter({ has: page.locator('h2[title="Elden Ring"]') })
    await eldenRingCard.waitFor({ timeout: 10_000 })

    // Open game detail modal
    await eldenRingCard.click()
    await page.getByRole("heading", { name: "Elden Ring" }).waitFor({ timeout: 5_000 })

    // Change status to "playing"
    const playingButton = page.getByRole("button", { name: "Playing" })
    await playingButton.click()
    
    // Wait for status update to complete (button should be selected)
    await expect(playingButton).toHaveAttribute("aria-pressed", "true")

    // Close modal
    await page.keyboard.press("Escape")
    await expect(page.getByRole("dialog")).not.toBeVisible()

    // Reload page
    await page.reload()
    await page.waitForLoadState("networkidle")

    // Open modal again
    const eldenRingCardAfter = page.locator(".group").filter({ has: page.locator('h2[title="Elden Ring"]') })
    await eldenRingCardAfter.click()
    await page.getByRole("heading", { name: "Elden Ring" }).waitFor({ timeout: 5_000 })

    // Verify status persisted
    const playingButtonAfter = page.getByRole("button", { name: "Playing" })
    await expect(playingButtonAfter).toHaveClass(/ring-2/)  // Active state
  })

  test("should display recommendations from real backend", async ({ page }) => {
    await page.goto("/recommendations")
    await page.waitForLoadState("networkidle")

    // Wait for recommendations to load
    await page.waitForSelector('[data-testid="recommendation-card"]', { timeout: 15_000 })

    // Verify seeded recommendations are displayed
    // Test data includes: The Witcher 3, Red Dead Redemption 2
    const cards = page.locator('[data-testid="recommendation-card"]')
    const count = await cards.count()
    expect(count).toBeGreaterThan(0)

    // Check for expected games
    const witcher3 = cards.filter({ hasText: "The Witcher 3" })
    const rdr2 = cards.filter({ hasText: "Red Dead Redemption 2" })

    await expect(witcher3.or(rdr2)).toBeVisible({ timeout: 5_000 })
  })

  test("should persist feedback across sessions", async ({ page }) => {
    await page.goto("/recommendations")
    await page.waitForLoadState("networkidle")
    await page.waitForSelector('[data-testid="recommendation-card"]', { timeout: 15_000 })

    // Like the first recommendation
    const firstCard = page.locator('[data-testid="recommendation-card"]').first()
    const gameName = await firstCard.locator("h3").textContent()
    
    const likeButton = firstCard.getByRole("button", { name: "Like" }).first()
    await likeButton.click()

    // Wait for button state to update
    await expect(likeButton).toHaveAttribute("aria-pressed", "true")

    // Reload page
    await page.reload()
    await page.waitForLoadState("networkidle")
    await page.waitForSelector('[data-testid="recommendation-card"]', { timeout: 15_000 })

    // Find the same card
    const sameCard = page.locator('[data-testid="recommendation-card"]').filter({ hasText: gameName! })
    const likeButtonAfter = sameCard.getByRole("button", { name: "Like" }).first()

    // Verify feedback persisted
    await expect(likeButtonAfter).toHaveAttribute("aria-pressed", "true")
  })
})
