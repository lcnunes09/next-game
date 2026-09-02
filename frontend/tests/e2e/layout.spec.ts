/**
 * Layout contract E2E tests.
 *
 * Every authenticated route must render inside the viewport: no horizontal
 * scrolling on a phone. Confirmed live before this suite existed: at 390px
 * every page scrolled to 433px (the mobile nav row), /recommendations to
 * 827px (a card title that couldn't truncate) and /settings to 849px (an
 * eight-tab strip that neither wrapped nor scrolled).
 *
 * Auth: the pre-seeded storageState from playwright.config.ts. API calls are
 * mocked; a last-resort proxy route (registered first, so the specific
 * handlers in mockApiRoutes win) keeps routes without a dedicated mock
 * rendering instead of erroring.
 */
import { test, expect, type Page } from "@playwright/test"
import { mockApiRoutes } from "./helpers/mock-api"

const AUTHENTICATED_ROUTES = [
  "/library",
  "/catalog",
  "/wishlist",
  "/recommendations",
  "/insights",
  "/stats",
  "/chat",
  "/settings",
]

const PHONE = { width: 390, height: 844 }

async function setup(page: Page) {
  await page.route("**/api/proxy/**", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: "[]" })
  )
  // Catalog reads `total_games` off this object — an empty array throws.
  await page.route("**/api/proxy/master-db/status", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ total_games: 0, status: "idle", progress: null }),
    })
  )
  await mockApiRoutes(page)
}

/** Widest element that pokes past the viewport — for a readable failure message. */
async function overflowReport(page: Page) {
  return page.evaluate(() => {
    const vw = window.innerWidth
    const offenders: string[] = []
    for (const el of Array.from(document.querySelectorAll("body *"))) {
      const r = el.getBoundingClientRect()
      if (r.right > vw + 1 && r.width > 40) {
        offenders.push(`${el.tagName.toLowerCase()}.${String(el.className).slice(0, 60)} right=${Math.round(r.right)}`)
      }
    }
    return {
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: vw,
      offenders: offenders.slice(0, 5),
    }
  })
}

test.describe("Layout contract", () => {
  for (const route of AUTHENTICATED_ROUTES) {
    test(`${route} does not scroll horizontally at phone width`, async ({ page }) => {
      await page.setViewportSize(PHONE)
      await setup(page)
      await page.goto(route)
      await page.locator("header").waitFor({ timeout: 15_000 })
      // Let client-side fetches resolve and skeletons swap for content.
      await page.waitForTimeout(1500)

      const report = await overflowReport(page)
      expect(
        report.scrollWidth,
        `document scrolls sideways on ${route}: ${JSON.stringify(report)}`
      ).toBeLessThanOrEqual(report.innerWidth)
    })
  }

  test("catalog and insights titles use the app heading style", async ({ page }) => {
    await setup(page)
    for (const [route, name] of [
      ["/catalog", /Game Catalog/i],
      ["/insights", /Insights/i],
    ] as const) {
      await page.goto(route)
      const h1 = page.getByRole("heading", { level: 1, name })
      await h1.waitFor({ timeout: 15_000 })
      const font = await h1.evaluate((el) => getComputedStyle(el).fontFamily)
      // `font-heading` was never a defined class — these two titles used to
      // fall back to the body font.
      expect(font.toLowerCase()).toContain("orbitron")
    }
  })
})
