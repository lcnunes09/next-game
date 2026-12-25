/**
 * Layout contract E2E tests.
 *
 * Every authenticated route must render inside the viewport: no horizontal
 * scrolling on a phone.
 *
 * Auth: the pre-seeded storageState from playwright.config.ts. API calls are
 * mocked; a last-resort proxy route (registered first, so the specific
 * handlers in mockApiRoutes win) keeps routes without a dedicated mock
 * rendering instead of erroring.
 */
import { test, expect, type Page } from "@playwright/test"
import { mockApiRoutes } from "./helpers/mock-api"
import { wrapUpFixture } from "../fixtures/wrapUp"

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
  // Stats reads `ranker.status` off this object — an empty array crashes the page.
  await page.route("**/api/proxy/recommendations/quality-stats", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ranker: { status: "no_data", last_evaluated_at: null, ndcg_at_10: null, mrr: null, baseline_ndcg_at_10: null, previous_ndcg_at_10: null, n_test: null, note: "No retrain yet." },
        comparisons: { status: "no_data", batch_generated_at: null, total: 0, strong: 0, weak: 0, ungrounded: 0, weak_rate: null, note: "No batch yet." },
        explanations: { status: "no_data", scored: 0, mean_grounding_score: null, note: "No explanations yet." },
      }),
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
  test("/wrap-up one-page view does not scroll sideways on a 360 px phone", async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 800 })
    await setup(page)
    // Registered after setup so the wrap-up fixture wins over the catch-all.
    await page.route("**/api/proxy/wrap-up**", (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(wrapUpFixture()) })
    )
    await page.goto("/wrap-up")
    await page.getByRole("article").first().waitFor({ timeout: 15_000 })

    const report = await overflowReport(page)
    expect(
      report.scrollWidth,
      `the wrap-up page scrolls sideways: ${JSON.stringify(report)}`
    ).toBeLessThanOrEqual(report.innerWidth)
  })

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

  for (const route of AUTHENTICATED_ROUTES) {
    test(`${route} content edges align with the navbar at desktop width`, async ({ page }) => {
      await page.setViewportSize({ width: 1440, height: 1000 })
      const problems: string[] = []
      page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`))
      page.on("crash", () => problems.push("renderer crashed"))
      await setup(page)
      const response = await page.goto(route)
      expect(response?.ok(), `${route} responded ${response?.status()}`).toBe(true)
      const nav = page.getByTestId("navbar-inner")
      const main = page.getByTestId("page-container").first()
      await nav.waitFor({ timeout: 15_000 })
      await main.waitFor({ timeout: 15_000 }).catch(() => {
        throw new Error(`no page container on ${route}; url=${page.url()}; ${problems.join(" | ")}`)
      })
      const [n, m] = await Promise.all([nav.boundingBox(), main.boundingBox()])
      expect(n, `navbar box on ${route}`).not.toBeNull()
      expect(m, `page container on ${route}`).not.toBeNull()
      // Six different widths used to sit under one 1280px navbar.
      expect(Math.abs(m!.x - n!.x), `${route} left edge`).toBeLessThanOrEqual(1)
      expect(Math.abs(m!.width - n!.width), `${route} width`).toBeLessThanOrEqual(1)
    })
  }

  for (const route of AUTHENTICATED_ROUTES) {
    test(`${route} has exactly one Orbitron page title`, async ({ page }) => {
      await setup(page)
      await page.goto(route)
      const h1 = page.getByRole("heading", { level: 1 })
      await h1.waitFor({ timeout: 15_000 })
      // Five title treatments (some missing `font-heading`/`text-gradient`
      // entirely — undefined classes, silent fallback to the body font)
      // collapsed into one: PageHeader's h1.
      await expect(h1).toHaveCount(1)
      const font = await h1.evaluate((el) => getComputedStyle(el).fontFamily)
      expect(font.toLowerCase()).toContain("orbitron")
    })
  }

  test("every page title has the same anatomy and sits in the same place", async ({ page }) => {
    // This one test visits every route in turn, so its time grows with the
    // route list: the shared per-test limit is sized for a single page. On a
    // cold dev server each route also compiles on its first visit. The value is
    // a total ceiling (15 s for each route), not a per-route cap: every wait
    // below still fails on its own limit, so a broken route fails quickly.
    // Only this test gets it, rather than raising the limit for every test.
    test.setTimeout(AUTHENTICATED_ROUTES.length * 15_000)
    await page.setViewportSize({ width: 1440, height: 1000 })
    await setup(page)
    const seen: Record<string, { x: number; y: number; size: string; icon: number; subtitle: number; edge: number }> = {}
    for (const route of AUTHENTICATED_ROUTES) {
      await page.goto(route)
      const h1 = page.getByRole("heading", { level: 1 })
      await h1.waitFor({ timeout: 15_000 })
      // The subtitle can arrive after the title (Library's comes from a stats
      // request), so measure once it is there.
      await expect(h1.locator("xpath=following-sibling::p")).toHaveCount(1)
      const [box, size] = await Promise.all([
        h1.boundingBox(),
        h1.evaluate((el) => getComputedStyle(el).fontSize),
      ])
      const main = await page.getByTestId("page-container").first().boundingBox()
      seen[route] = {
        x: Math.round(box!.x),
        y: Math.round(box!.y),
        size,
        icon: await h1.locator("svg").count(),
        subtitle: await h1.locator("xpath=following-sibling::p").count(),
        edge: Math.round(main!.x),
      }
    }
    const first = Object.values(seen)[0]
    for (const [route, got] of Object.entries(seen)) {
      expect(got, `${route} title differs from ${AUTHENTICATED_ROUTES[0]}'s`).toEqual({ ...first, icon: 1, subtitle: 1 })
    }
  })

  for (const route of AUTHENTICATED_ROUTES) {
    test(`${route} shows the fixed bottom nav at phone width, not the desktop links`, async ({ page }) => {
      await page.setViewportSize(PHONE)
      await setup(page)
      await page.goto(route)
      const bottomNav = page.getByRole("navigation", { name: "Primary" })
      await expect(bottomNav).toBeVisible({ timeout: 15_000 })
      await expect(bottomNav).toHaveCSS("position", "fixed")
      // NavBar's desktop link row shares the "Primary" name but is
      // `hidden` below `md` — real CSS applies here, unlike the jsdom
      // unit tests, so exactly one "Primary" nav is actually visible.
      await expect(page.getByRole("navigation", { name: "Primary" })).toHaveCount(1)
    })
  }

  test("For You's library lane renders as a 2-column grid at desktop width", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 1000 })
    await setup(page)
    await page.goto("/recommendations")
    const cards = page.getByTestId("recommendation-card")
    await cards.nth(1).waitFor({ timeout: 15_000 })
    const count = await cards.count()
    expect(count, "expected at least 2 mocked recommendations").toBeGreaterThanOrEqual(2)
    // Cards animate in (framer-motion, staggered by index) — let that settle
    // before reading positions, or a slow run can catch the second card
    // mid-transition and read a false vertical offset.
    await page.waitForTimeout(900)
    const [first, second] = await Promise.all([cards.nth(0).boundingBox(), cards.nth(1).boundingBox()])
    expect(first).not.toBeNull()
    expect(second).not.toBeNull()
    // Same row, side by side — not stacked into a single column.
    expect(Math.abs(first!.y - second!.y)).toBeLessThanOrEqual(1)
    expect(second!.x).toBeGreaterThan(first!.x)
  })

  test("chat's own workspace scrolls; the document never does", async ({ page }) => {
    await setup(page)
    for (const viewport of [{ width: 1440, height: 900 }, PHONE]) {
      await page.setViewportSize(viewport)
      await page.goto("/chat")
      await page.locator("header").waitFor({ timeout: 15_000 })
      await page.waitForTimeout(500)
      const scrollsVertically = await page.evaluate(
        () => document.documentElement.scrollHeight > document.documentElement.clientHeight + 1
      )
      expect(scrollsVertically, `document scrolls vertically on /chat at ${viewport.width}px`).toBe(false)
    }
  })
})
