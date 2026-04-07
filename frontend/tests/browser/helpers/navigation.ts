/**
 * Shared navigation helpers for browser tests that use {@link mockApiRoutes}.
 */
import type { Page } from "@playwright/test"
import { mockApiRoutes, type MockApiRoutesOptions } from "./mock-api"

export type { MockApiRoutesOptions }

export type OpenWithMocksOptions = MockApiRoutesOptions & {
  waitUntil?: "domcontentloaded" | "load" | "networkidle"
}

/** Install proxy mocks, then navigate (call before any `page.goto` in that test). */
export async function openWithMocks(
  page: Page,
  path: string,
  options?: OpenWithMocksOptions
): Promise<void> {
  const { waitUntil = "domcontentloaded", ...mockOpts } = options ?? {}
  await mockApiRoutes(page, mockOpts)
  await page.goto(path)
  await page.waitForLoadState(waitUntil)
}

/**
 * Navigate after mocks were already installed (e.g. `beforeEach` called `mockApiRoutes`).
 */
export async function gotoAfterMocks(
  page: Page,
  path: string,
  waitUntil: "domcontentloaded" | "load" | "networkidle" = "domcontentloaded"
): Promise<void> {
  await page.goto(path)
  await page.waitForLoadState(waitUntil)
}

const LIBRARY_HEADING = /My Library|Library/i

export async function waitForLibraryHeading(page: Page, timeout = 15_000): Promise<void> {
  await page.getByRole("heading", { name: LIBRARY_HEADING }).waitFor({ timeout })
}
