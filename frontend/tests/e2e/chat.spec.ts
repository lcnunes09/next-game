/**
 * E2E tests for the AI Gaming Chat page
 *
 * Covers:
 * - Page renders without error
 * - Chat input area is visible and accepts text
 * - New chat button is visible
 */
import { test, expect } from "@playwright/test"
import { mockApiRoutes } from "./helpers/mock-api"

test.describe("AI Gaming Chat", () => {
  test.beforeEach(async ({ page }) => {
    await mockApiRoutes(page)
    await page.goto("/chat")
    await page.waitForLoadState("domcontentloaded")
  })

  test("chat page renders without error", async ({ page }) => {
    await expect(page.locator("body")).toBeVisible()
    await expect(page.getByText(/500|error occurred|something went wrong/i)).not.toBeVisible()
  })

  test("chat text input is visible", async ({ page }) => {
    // The chat page uses an <Input> component (type=text) with a specific placeholder
    await expect(page.getByPlaceholder(/Ask about any game/i)).toBeVisible({ timeout: 10_000 })
  })

  test("user can type a message in the chat input", async ({ page }) => {
    const chatInput = page.getByPlaceholder(/Ask about any game/i)
    await expect(chatInput).toBeVisible({ timeout: 10_000 })
    await chatInput.fill("What game should I play next?")
    await expect(chatInput).toHaveValue("What game should I play next?")
  })

  test("New chat button is visible", async ({ page }) => {
    // The button text includes "New" — use accessible name query to avoid fragile class selectors
    await expect(
      page.getByRole("button", { name: /New/i }).first()
    ).toBeVisible({ timeout: 10_000 })
  })
})
