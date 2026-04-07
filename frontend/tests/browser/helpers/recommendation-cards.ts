/**
 * Locators and waits for recommendation cards on /recommendations.
 */
import type { Page } from "@playwright/test"

export const RECOMMENDATION_CARD = '[data-testid="recommendation-card"]'

export const PW_TIMEOUT = {
  short: 5_000,
  default: 10_000,
  nav: 15_000,
} as const

export function recommendationCards(page: Page) {
  return page.locator(RECOMMENDATION_CARD)
}

export async function waitForRecommendationCards(
  page: Page,
  timeout: number = PW_TIMEOUT.default
): Promise<void> {
  await recommendationCards(page).first().waitFor({ state: "visible", timeout })
}
