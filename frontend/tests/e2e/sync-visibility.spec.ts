/**
 * Library sources card: accessibility in every state, keyboard reach, reduced motion,
 * the one-time ready notice and per-card details placeholders.
 * See specs/sync-visibility.md Phases 1, 1b and 2.
 */
import { test, expect, type Page } from "@playwright/test"
import AxeBuilder from "@axe-core/playwright"
import { mockApiRoutes, mockGame, mockUserGame } from "./helpers/mock-api"

type Source = {
  platform: string; label: string; linked: boolean; status: string; game_count: number
  last_sync_at: string | null; error_code: string | null; error_detail: string | null; action: string | null
}

function source(platform: string, label: string, over: Partial<Source> = {}): Source {
  return {
    platform, label, linked: false, status: "not_connected", game_count: 0,
    last_sync_at: null, error_code: null, error_detail: null, action: null, ...over,
  }
}

const DAY_MS = 24 * 3_600_000
// Relative to the run, because the app compares last_sync_at with the real clock.
const ago = (ms: number) => new Date(Date.now() - ms).toISOString()
const SYNCED = { linked: true, status: "synced", game_count: 940, last_sync_at: ago(3_600_000) }

function statusBody(
  steam: Partial<Source>,
  xbox: Partial<Source>,
  details: Record<string, unknown>,
  status = "complete"
) {
  return {
    status,
    game_count: 940,
    sources: [
      source("steam", "Steam", steam),
      source("xbox", "Xbox", xbox),
      source("playstation", "PlayStation"),
      source("switch", "Nintendo Switch"),
    ],
    details: {
      total_games: 940, details_done: 940, hltb_done: 940, state: "done",
      blocked_reason: null, last_progress_at: null, ...details,
    },
  }
}

const STATES: Record<string, ReturnType<typeof statusBody>> = {
  syncing: statusBody({ linked: true, status: "syncing", game_count: 470 }, {}, { total_games: 470, details_done: 0, state: "running" }, "syncing"),
  "partly loaded": statusBody(SYNCED, {}, { details_done: 312, state: "running" }),
  "private profile": statusBody(
    { linked: true, status: "needs_attention", error_code: "steam_profile_private", action: "retry" },
    {}, { total_games: 0, details_done: 0, state: "idle" }, "error"
  ),
  "token expired": statusBody(
    SYNCED,
    { linked: true, status: "needs_attention", error_code: "token_expired", action: "reconnect", game_count: 212 },
    { details_done: 312, state: "running" }
  ),
  ready: statusBody(SYNCED, {}, {}),
  outdated: statusBody(SYNCED, { ...SYNCED, game_count: 31, last_sync_at: ago(30 * DAY_MS) }, {}),
}

const READY_DISMISSED_KEY = "ng_ready_notice_dismissed"

/** Opens the Library page. The ready notice starts dismissed unless `freshNotice` is set. */
async function openLibrary(page: Page, body: unknown, { freshNotice = false } = {}) {
  if (!freshNotice) await page.addInitScript((key) => localStorage.setItem(key, "1"), READY_DISMISSED_KEY)
  await mockApiRoutes(page)
  await page.route("**/api/proxy/library/sync-status", (route) => route.fulfill({ status: 200, json: body }))
  await page.goto("/library")
  await page.getByRole("button", { name: "Sync details" }).waitFor({ timeout: 15_000 })
}

async function criticalViolations(page: Page) {
  await page.waitForTimeout(1000)
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .exclude("#__next-build-watcher")
    .analyze()
  return results.violations
    .filter((v) => v.impact === "critical" || v.impact === "serious")
    .map((v) => ({ id: v.id, nodes: v.nodes.map((n) => n.target) }))
}

test.describe("Library sources card", () => {
  for (const [name, body] of Object.entries(STATES)) {
    test(`has no critical accessibility violations: ${name}`, async ({ page }) => {
      await openLibrary(page, body)
      expect(await criticalViolations(page)).toEqual([])
    })
  }

  test("has no critical accessibility violations: hidden", async ({ page }) => {
    await openLibrary(page, STATES["partly loaded"])
    const toggle = page.getByRole("button", { name: "Sync details" })
    await toggle.click()
    await expect(toggle).toHaveAttribute("aria-expanded", "false")
    await expect(page.getByRole("region", { name: "Library sources" })).toBeHidden()
    expect(await criticalViolations(page)).toEqual([])
  })

  test("shows the approved copy for a private Steam profile", async ({ page }) => {
    await openLibrary(page, STATES["private profile"])
    await expect(page.getByText("Steam can't see your games.")).toBeVisible()
    await expect(page.getByRole("button", { name: "Try again" })).toBeVisible()
  })

  test("a quiet library starts hidden and the owner can show it, remembered after reload", async ({ page }) => {
    await openLibrary(page, STATES.ready)
    const toggle = page.getByRole("button", { name: "Sync details" })
    await expect(toggle).toHaveAttribute("aria-expanded", "false")
    await toggle.click()
    await expect(page.getByRole("list", { name: "Sources" })).toBeVisible()
    await page.reload()
    await expect(page.getByRole("button", { name: "Sync details" })).toHaveAttribute("aria-expanded", "true")
    await expect(page.getByRole("list", { name: "Sources" })).toBeVisible()
  })

  test("a remembered hide opens by itself for an error, but not for a normal sync", async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem("ng_sources_hidden", "1"))
    await openLibrary(page, STATES["private profile"])
    await expect(page.getByRole("button", { name: "Sync details" })).toHaveAttribute("aria-expanded", "true")
    expect(await page.evaluate(() => localStorage.getItem("ng_sources_hidden"))).toBe("1")
    await page.unroute("**/api/proxy/library/sync-status")
    await page.route("**/api/proxy/library/sync-status", (route) => route.fulfill({ status: 200, json: STATES["partly loaded"] }))
    await page.reload()
    await expect(page.getByRole("button", { name: "Sync details" })).toHaveAttribute("aria-expanded", "false")
  })

  test("an outdated source shows an amber chip with Sync now, and an amber dot once hidden", async ({ page }) => {
    await openLibrary(page, STATES.outdated)
    const toggle = page.getByRole("button", { name: "Sync details" })
    await expect(toggle).toHaveAttribute("aria-expanded", "true")
    const chip = page.getByRole("list", { name: "Sources" }).getByRole("listitem").filter({ hasText: "Xbox" })
    await expect(chip).toContainText("30d ago · Outdated")
    await expect(chip.getByRole("button", { name: /Sync now/ })).toBeVisible()
    await toggle.click()
    await expect(toggle.locator('[data-dot="warning"]')).toBeVisible()
    await expect(toggle.getByText("1 source outdated")).toBeAttached()
  })

  test("a hidden card with a failing source shows a dot with the reason", async ({ page }) => {
    await openLibrary(page, STATES["private profile"])
    const toggle = page.getByRole("button", { name: "Sync details" })
    await toggle.click()
    await expect(toggle).toHaveAttribute("aria-expanded", "false")
    await expect(toggle.getByText("1 source needs attention")).toBeAttached()
    await expect(toggle.locator('[data-dot="danger"]')).toBeVisible()
  })

  test("keyboard reaches the toggle, Manage accounts and the error action", async ({ page }) => {
    await openLibrary(page, STATES["private profile"])
    const card = page.getByRole("region", { name: "Library sources" })
    const toggle = page.getByRole("button", { name: "Sync details" })
    await toggle.focus()
    await expect(toggle).toBeFocused()
    const manage = card.getByRole("link", { name: "Manage accounts" })
    await manage.focus()
    await expect(manage).toBeFocused()
    const tryAgain = card.getByRole("button", { name: "Try again" })
    for (let i = 0; i < 10 && !(await tryAgain.evaluate((el) => el === document.activeElement)); i++) {
      await page.keyboard.press("Tab")
    }
    await expect(tryAgain).toBeFocused()
    await expect(tryAgain).toHaveCSS("box-shadow", /rgb/)
  })

  test("reduced motion shows a static bar", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" })
    await openLibrary(page, STATES.syncing)
    const indicator = page.getByRole("progressbar", { name: "Finding your games on Steam" }).locator("> div")
    await expect(indicator).toHaveCSS("animation-name", "none")
    await expect(page.locator(".animate-spin").first()).toHaveCSS("animation-name", "none")
  })

  test("with motion allowed the indeterminate bar slides", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "no-preference" })
    await openLibrary(page, STATES.syncing)
    const indicator = page.getByRole("progressbar", { name: "Finding your games on Steam" }).locator("> div")
    await expect(indicator).toHaveCSS("animation-name", "slide-bar")
  })
})

test.describe("Library ready notice", () => {
  const notice = (page: Page) => page.getByRole("region", { name: "Your library is ready." })

  test("holds a quiet card open until dismissed, then hides it and moves focus to the toggle", async ({ page }) => {
    await openLibrary(page, STATES.ready, { freshNotice: true })
    await expect(notice(page)).toContainText("940 games from Steam. All game details are loaded.")
    const toggle = page.getByRole("button", { name: "Sync details" })
    await expect(toggle).toHaveAttribute("aria-expanded", "true")
    await notice(page).getByRole("button", { name: "Dismiss" }).click()
    await expect(notice(page)).toHaveCount(0)
    await expect(toggle).toHaveAttribute("aria-expanded", "false")
    await expect(toggle).toBeFocused()
    await page.reload()
    await page.getByRole("button", { name: "Sync details" }).waitFor()
    await expect(notice(page)).toHaveCount(0)
  })

  test("with details still loading, Dismiss keeps the card and moves focus to it", async ({ page }) => {
    await openLibrary(page, STATES["partly loaded"], { freshNotice: true })
    await expect(notice(page)).toContainText("Game details are still loading.")
    await notice(page).getByRole("button", { name: "Dismiss" }).click()
    await expect(page.getByRole("region", { name: "Library sources" })).toBeFocused()
  })

  test("does not show while the first sync is still running", async ({ page }) => {
    await openLibrary(page, STATES.syncing, { freshNotice: true })
    await expect(notice(page)).toHaveCount(0)
  })

  test("has no critical accessibility violations with the notice up", async ({ page }) => {
    await openLibrary(page, STATES["partly loaded"], { freshNotice: true })
    await expect(notice(page)).toBeVisible()
    expect(await criticalViolations(page)).toEqual([])
  })
})

test.describe("Game card details placeholder", () => {
  test("shows a placeholder for a game whose details are loading, with no accessibility violations", async ({ page }) => {
    await openLibrary(page, STATES["partly loaded"])
    await page.route(/\/api\/proxy\/library(\?.*)?$/, (route) =>
      route.fulfill({
        status: 200,
        json: [
          mockUserGame({ details_state: "ready" }),
          mockUserGame({
            id: 2, details_state: "pending",
            game: mockGame({ id: 2, steam_appid: 730, name: "CS2", genres: [], hltb_main: null }),
          }),
        ],
      })
    )
    await page.reload()
    await expect(page.getByText("Details loading")).toHaveCount(1)
    expect(await criticalViolations(page)).toEqual([])
  })
})
