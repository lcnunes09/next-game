/**
 * Insights page browser tests (mocked API + session).
 *
 * Uses the same proxy mocks as other integration specs so the page is
 * deterministic without a running backend.
 */
import { test, expect } from "@playwright/test"
import { openWithMocks } from "../helpers/navigation"

test.describe("Insights Page", () => {
  test.beforeEach(async ({ page }) => {
    await openWithMocks(page, "/insights")
  })

  test("loads without error and stays on /insights", async ({ page }) => {
    await expect(page).toHaveURL(/\/insights/)
    await expect(page).not.toHaveURL(/\/login/)
    await page.getByRole("heading", { name: /^Insights$/i }).waitFor({ timeout: 15_000 })
  })

  test("tabs switch and feedback tab does not show load failure", async ({ page }) => {
    await page.getByRole("heading", { name: /^Insights$/i }).waitFor({ timeout: 15_000 })

    const tabs = page.getByRole("tab")
    await expect(tabs).toHaveCount(3)

    await expect(tabs.nth(0)).toHaveAttribute("data-state", "active")
    await expect(page.getByText(/Failed to load feedback history/i)).toHaveCount(0)

    await tabs.nth(1).click()
    await expect(tabs.nth(1)).toHaveAttribute("data-state", "active")

    await tabs.nth(2).click()
    await expect(tabs.nth(2)).toHaveAttribute("data-state", "active")

    await tabs.nth(0).click()
    await expect(tabs.nth(0)).toHaveAttribute("data-state", "active")
    await expect(page.getByText(/Failed to load feedback history/i)).toHaveCount(0)
  })
})
