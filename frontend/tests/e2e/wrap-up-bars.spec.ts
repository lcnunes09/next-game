/**
 * Real-browser check that the wrap-up bar charts are visible.
 *
 * Unit tests have no layout, so they cannot see a bar that collapses to zero
 * height. Here every bar must have a box on screen.
 */
import { test, expect, type Page } from "@playwright/test"
import { mockApiRoutes } from "./helpers/mock-api"
import { wrapUpFixture } from "../fixtures/wrapUp"
import type { WrapUpCard } from "@/types"

const chartCards = (): WrapUpCard[] => [
  {
    id: "total_hours", status: "available", note: "Counted from weekly snapshots.",
    data: { hours: 100, lifetime_hours: 900, tracked_since: "2026-01-05", by_month: [10, 20, 30, 0, 5, null, 8, 9, 10, 4, 3, 12.5] },
  },
  { id: "rhythm", status: "partial", note: "Weekdays.", data: { weekday_days: [8, 6, 7, 14, 9, 10, 5], weekend_share: 0.3, best_weekday: 3 }, coverage: { unit: "days", count: 59, text: "59 days with a sign of play" } },
  {
    id: "new_vs_classic", status: "partial", note: "19 games have no release year yet, so they are left out of the chart.",
    data: {
      buckets: [
        { label: "Earlier", count: 9 }, { label: "2019", count: 4 }, { label: "2020", count: 3 }, { label: "2021", count: 5 },
        { label: "2022", count: 4 }, { label: "2023", count: 3 }, { label: "2024", count: 3 }, { label: "2025", count: 0 },
        { label: "2026", count: 12 },
      ],
      new_count: 12, classic_count: 31, unknown_count: 19,
    },
    coverage: { unit: "games", covered: 43, total: 62, text: "43 of 62 games have a release year" },
  },
  {
    id: "ratings", status: "available", note: "Your own ratings.",
    coverage: { unit: "games", covered: 20, total: 21, text: "20 of 21 games rated" },
    data: { rated_count: 20, average: 7.4, histogram: [0, 0, 1, 1, 2, 3, 5, 4, 3, 1], top: [] },
  },
]

async function openWrapUp(page: Page) {
  await page.route("**/api/proxy/**", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: "[]" })
  )
  await mockApiRoutes(page)
  const base = wrapUpFixture()
  const ids = new Set(chartCards().map((c) => c.id))
  const cards = [...base.cards.filter((c) => !ids.has(c.id)), ...chartCards()]
  await page.route("**/api/proxy/wrap-up**", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ...base, cards }) })
  )
  await page.goto("/wrap-up")
  await page.getByRole("article").first().waitFor({ timeout: 15_000 })
}

for (const [name, size] of [["phone", { width: 360, height: 800 }], ["desktop", { width: 1280, height: 900 }]] as const) {
  test(`wrap-up bars are visible on ${name}`, async ({ page }) => {
    await page.setViewportSize(size)
    await openWrapUp(page)
    for (const label of ["Hours counted per month", "Days with a sign of play by weekday", "Games played by release year", "Number of games per rating"]) {
      const chart = page.getByRole("list", { name: label })
      await chart.scrollIntoViewIfNeeded()
      const boxes = await chart.getByTestId("bar").evaluateAll((els) => els.map((el) => el.getBoundingClientRect().height))
      expect(boxes.some((h) => h > 0), `${label}: no bar has any height`).toBe(true)
      expect(Math.max(...boxes), `${label}: tallest bar`).toBeGreaterThan(20)
      if (process.env.WRAP_UP_SHOTS) {
        await chart.locator("xpath=ancestor::article[1]").screenshot({ path: `${process.env.WRAP_UP_SHOTS}/${name}-${label.replace(/\W+/g, "-")}.png` })
      }
    }
  })
}
