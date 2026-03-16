/**
 * Insights page E2E tests
 * 
 * Note: These tests verify the page doesn't crash.
 * The page requires authentication and will redirect to login if no session exists.
 */
import { test, expect } from "@playwright/test"

test.describe("Insights Page", () => {
  test("should not return 500 error", async ({ page }) => {
    // Try to navigate to insights
    const response = await page.goto("/insights")
    
    // Should not return 500 error (may redirect to login or show page)
    expect(response?.status()).toBeLessThan(500)
    
    // Wait for page to settle
    await page.waitForLoadState("networkidle")
    
    // Should either be on login page OR insights page (depending on session state)
    const url = page.url()
    expect(url).toMatch(/\/(login|insights)/)
  })

  test("tabs should load without 500 errors", async ({ page }) => {
    // Navigate to insights
    await page.goto("/insights")
    
    // If redirected to login, skip this test
    if (page.url().includes("/login")) {
      test.skip()
      return
    }
    
    // Wait for page to load
    await page.waitForLoadState("networkidle")
    
    // Click on "What I've Learned" tab
    const learnedTab = page.getByRole("tab", { name: /what i've learned/i })
    if (await learnedTab.isVisible()) {
      await learnedTab.click()
      
      // Wait for any API calls to complete
      await page.waitForLoadState("networkidle")
      
      // Check for error messages in the page
      const errorText = await page.textContent("body")
      expect(errorText).not.toContain("500")
      expect(errorText).not.toContain("Internal Server Error")
    }
    
    // Click on "How It Works" tab
    const howTab = page.getByRole("tab", { name: /how it works/i })
    if (await howTab.isVisible()) {
      await howTab.click()
      await page.waitForLoadState("networkidle")
      
      const errorText = await page.textContent("body")
      expect(errorText).not.toContain("500")
      expect(errorText).not.toContain("Internal Server Error")
    }
    
    // Click on "Feedback History" tab
    const feedbackTab = page.getByRole("tab", { name: /feedback history/i })
    if (await feedbackTab.isVisible()) {
      await feedbackTab.click()
      await page.waitForLoadState("networkidle")
      
      const errorText = await page.textContent("body")
      expect(errorText).not.toContain("500")
      expect(errorText).not.toContain("Internal Server Error")
    }
  })
})
