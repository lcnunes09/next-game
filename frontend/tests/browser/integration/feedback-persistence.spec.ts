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
import { gotoAfterMocks } from "../helpers/navigation"
import {
  recommendationCards,
  waitForRecommendationCards,
  PW_TIMEOUT,
} from "../helpers/recommendation-cards"

test.describe.serial("Feedback Persistence", () => {
  test.beforeEach(async ({ page }) => {
    sharedFeedbackStore.clear()
    await mockApiRoutes(page)
  })

  test("Like button state persists after refresh", async ({ page }) => {
    await gotoAfterMocks(page, "/recommendations")
    await waitForRecommendationCards(page, PW_TIMEOUT.nav)

    const cards = recommendationCards(page)
    const cardCount = await cards.count()
    expect(cardCount).toBeGreaterThan(0)
    
    // Get first card
    const firstCard = cards.first()
    const gameName = await firstCard.locator('h3').textContent()
    expect(gameName).toBeTruthy()
    
    // Click Like button (exact match to avoid matching "Dislike")
    const likeButton = firstCard.getByRole("button", { name: "Like" }).first()
    await likeButton.click()
    
    // Wait for button state to update
    await expect(likeButton).toHaveAttribute("aria-pressed", "true")
    
    await page.reload()
    await waitForRecommendationCards(page, PW_TIMEOUT.nav)

    const sameCard = recommendationCards(page).filter({ hasText: gameName! })
    await expect(sameCard).toBeVisible()
    
    // KEY ASSERTION: Like button should still be pressed after refresh
    const likeButtonAfter = sameCard.getByRole("button", { name: "Like" }).first()
    await expect(likeButtonAfter).toHaveAttribute("aria-pressed", "true")
  })

  test("Dislike button state persists after refresh", async ({ page }) => {
    await gotoAfterMocks(page, "/recommendations")
    await waitForRecommendationCards(page, PW_TIMEOUT.nav)

    const cards = recommendationCards(page)
    const cardCount = await cards.count()
    expect(cardCount).toBeGreaterThan(0)
    
    // Get second card (to avoid conflicts with like test if run together)
    const secondCard = cards.nth(1)
    const gameName = await secondCard.locator('h3').textContent()
    expect(gameName).toBeTruthy()
    
    // Click Dislike button
    const dislikeButton = secondCard.getByRole("button", { name: "Dislike" }).first()
    await dislikeButton.click()
    
    // Wait for button state to update
    await expect(dislikeButton).toHaveAttribute("aria-pressed", "true")
    
    await page.reload()
    await waitForRecommendationCards(page, PW_TIMEOUT.nav)

    const sameCard = recommendationCards(page).filter({ hasText: gameName! })
    await expect(sameCard).toBeVisible()
    
    // KEY ASSERTION: Dislike button should still be pressed after refresh
    const dislikeButtonAfter = sameCard.getByRole("button", { name: "Dislike" }).first()
    await expect(dislikeButtonAfter).toHaveAttribute("aria-pressed", "true")
  })

  test("Dismissed game does NOT reappear after refresh", async ({ page }) => {
    await gotoAfterMocks(page, "/recommendations")
    await waitForRecommendationCards(page, PW_TIMEOUT.nav)

    const cards = recommendationCards(page)
    const cardCount = await cards.count()
    expect(cardCount).toBeGreaterThanOrEqual(3)
    
    // Get last card
    const lastCard = cards.last()
    const gameName = await lastCard.locator('h3').textContent()
    expect(gameName).toBeTruthy()
    
    // Click Dismiss button
    const dismissButton = lastCard.getByRole("button", { name: "Dismiss" }).first()
    await dismissButton.click()

    const dismissedLocator = recommendationCards(page).filter({ hasText: gameName! })
    await expect(dismissedLocator).toHaveCount(0)

    await page.reload()
    await waitForRecommendationCards(page, PW_TIMEOUT.nav)

    const dismissedCard = recommendationCards(page).filter({ hasText: gameName! })
    await expect(dismissedCard).not.toBeVisible()
    
    const remainingCards = await recommendationCards(page).count()
    expect(remainingCards).toBeGreaterThan(0)
    expect(remainingCards).toBeLessThan(cardCount) // Should have fewer cards after dismiss
  })
})
