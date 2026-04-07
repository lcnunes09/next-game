/**
 * Shared utilities for Playwright + axe accessibility specs.
 */
import type { Page } from "@playwright/test"
import { expect } from "@playwright/test"
import AxeBuilder from "@axe-core/playwright"
import { gotoAfterMocks, waitForLibraryHeading } from "./navigation"

export type AxeResult = {
  critical: import("axe-core").Result[]
  warnings: import("axe-core").Result[]
  all: import("axe-core").Result[]
}

const AXE_SETTLE_MS = 400

/** Run axe with WCAG 2.1 AA tags; logs minor/moderate violations, returns split results. */
export async function runAxe(page: Page): Promise<AxeResult> {
  await page.waitForLoadState("domcontentloaded")
  await page.waitForTimeout(AXE_SETTLE_MS)

  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .exclude("#__next-build-watcher")
    .analyze()

  const warnings = results.violations.filter(
    (v) => v.impact === "minor" || v.impact === "moderate"
  )
  if (warnings.length > 0) {
    console.warn(`[a11y] ${warnings.length} moderate/minor violation(s) on ${page.url()}:`)
    warnings.forEach((v) => console.warn(`  – ${v.id}: ${v.description}`))
  }

  const critical = results.violations.filter(
    (v) => v.impact === "critical" || v.impact === "serious"
  )
  return { critical, warnings, all: results.violations }
}

export function assertNoCriticalAxeViolations(
  critical: AxeResult["critical"],
  detail?: string
): void {
  const defaultDetail = `Critical violations: ${JSON.stringify(critical.map((v) => v.id))}`
  expect(critical, detail ?? defaultDetail).toHaveLength(0)
}

/** Library: heading + header so NavBar is mounted (keyboard + axe on settings-style pages). */
export async function waitForLibraryNavShell(page: Page, headerTimeout = 10_000): Promise<void> {
  await waitForLibraryHeading(page)
  await page.locator("header").waitFor({ timeout: headerTimeout })
}

/** When mocks are already installed: library with heading + header ready. */
export async function gotoMockedLibraryNavShell(page: Page): Promise<void> {
  await gotoAfterMocks(page, "/library")
  await waitForLibraryNavShell(page)
}

/** Badge selector — status pills on game cards (library). */
export const STATUS_BADGE_SELECTOR = ".inline-flex.items-center.rounded-full.border"

/** Library with at least one status badge visible (cards hydrated). */
export async function gotoMockedLibraryWithBadges(page: Page): Promise<void> {
  await gotoMockedLibraryNavShell(page)
  await page.locator(STATUS_BADGE_SELECTOR).first().waitFor({ timeout: 10_000 })
}
