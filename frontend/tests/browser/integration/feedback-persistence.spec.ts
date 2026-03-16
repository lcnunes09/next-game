/**
 * Feedback Persistence E2E Tests
 * 
 * These tests verify that feedback (like, dislike, dismiss) persists across page refreshes.
 * Uses mocked API responses with shared in-memory state to simulate backend persistence.
 * 
 * Prerequisites: Frontend running on port 3000
 */

import { test, expect } from "@playwright/test"
import { mockApiRoutes, sharedFeedbackStore } from "../helpers/mock-api"

test.describe.serial("Feedback Persistence", () => {
  
  test.beforeEach(async ({ page }) => {
    // Clear feedback state before each test
    sharedFeedbackStore.clear()
    
    // Install mock API routes (includes feedback handling with shared store)
    await mockApiRoutes(page)
  })

  test("Like button state persists after refresh", async ({ page }) => {
    await page.goto("/recommendations")
    await page.waitForLoadState("networkidle")
    await page.waitForSelector('[data-testid="recommendation-card"]', { timeout: 10000 })
    
    const cards = page.locator('[data-testid="recommendation-card"]')
    const cardCount = await cards.count()
    expect(cardCount).toBeGreaterThan(0)
    
    // Get first card
    const firstCard = cards.first()
    const gameName = await firstCard.locator('h3').textContent()
    expect(gameName).toBeTruthy()
    
    // Click Like button (exact match to avoid matching "Dislike")
    const likeButton = firstCard.getByRole("button", { name: "Like" }).first()
    await likeButton.click()
    await page.waitForTimeout(1000)
    
    // Verify button is pressed (accessible state)
    await expect(likeButton).toHaveAttribute("aria-pressed", "true")
    
    // Refresh page (this is the key test - does state persist?)
    await page.reload()
    await page.waitForLoadState("networkidle")
    await page.waitForSelector('[data-testid="recommendation-card"]', { timeout: 10000 })
    
    // Find same game card
    const sameCard = page.locator('[data-testid="recommendation-card"]').filter({ hasText: gameName! })
    await expect(sameCard).toBeVisible()
    
    // KEY ASSERTION: Like button should still be pressed after refresh
    const likeButtonAfter = sameCard.getByRole("button", { name: "Like" }).first()
    await expect(likeButtonAfter).toHaveAttribute("aria-pressed", "true")
  })

  test("Dislike button state persists after refresh", async ({ page }) => {
    await page.goto("/recommendations")
    await page.waitForLoadState("networkidle")
    await page.waitForSelector('[data-testid="recommendation-card"]', { timeout: 10000 })
    
    const cards = page.locator('[data-testid="recommendation-card"]')
    const cardCount = await cards.count()
    expect(cardCount).toBeGreaterThan(0)
    
    // Get second card (to avoid conflicts with like test if run together)
    const secondCard = cards.nth(1)
    const gameName = await secondCard.locator('h3').textContent()
    expect(gameName).toBeTruthy()
    
    // Click Dislike button
    const dislikeButton = secondCard.getByRole("button", { name: "Dislike" }).first()
    await dislikeButton.click()
    await page.waitForTimeout(1000)
    
    // Verify button is pressed (accessible state)
    await expect(dislikeButton).toHaveAttribute("aria-pressed", "true")
    
    // Refresh page
    await page.reload()
    await page.waitForLoadState("networkidle")
    await page.waitForSelector('[data-testid="recommendation-card"]', { timeout: 10000 })
    
    // Find same game card
    const sameCard = page.locator('[data-testid="recommendation-card"]').filter({ hasText: gameName! })
    await expect(sameCard).toBeVisible()
    
    // KEY ASSERTION: Dislike button should still be pressed after refresh
    const dislikeButtonAfter = sameCard.getByRole("button", { name: "Dislike" }).first()
    await expect(dislikeButtonAfter).toHaveAttribute("aria-pressed", "true")
  })

  test("Dismissed game does NOT reappear after refresh", async ({ page }) => {
    await page.goto("/recommendations")
    await page.waitForLoadState("networkidle")
    await page.waitForSelector('[data-testid="recommendation-card"]', { timeout: 10000 })
    
    const cards = page.locator('[data-testid="recommendation-card"]')
    const cardCount = await cards.count()
    expect(cardCount).toBeGreaterThanOrEqual(3)
    
    // Get last card
    const lastCard = cards.last()
    const gameName = await lastCard.locator('h3').textContent()
    expect(gameName).toBeTruthy()
    
    // Click Dismiss button
    const dismissButton = lastCard.getByRole("button", { name: "Dismiss" }).first()
    await dismissButton.click()
    await page.waitForTimeout(2000) // Wait for dismiss API call and UI update
    
    // Refresh page
    await page.reload()
    await page.waitForLoadState("networkidle")
    await page.waitForSelector('[data-testid="recommendation-card"]', { timeout: 10000 })
    
    // KEY ASSERTION: Dismissed game should NOT reappear after refresh
    const dismissedCard = page.locator('[data-testid="recommendation-card"]').filter({ hasText: gameName! })
    await expect(dismissedCard).not.toBeVisible()
    
    // Verify we still have other cards (dismiss didn't break the page)
    const remainingCards = await page.locator('[data-testid="recommendation-card"]').count()
    expect(remainingCards).toBeGreaterThan(0)
    expect(remainingCards).toBeLessThan(cardCount) // Should have fewer cards after dismiss
  })
})
