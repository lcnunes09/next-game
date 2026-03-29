/**
 * Accessibility E2E tests
 *
 * Uses @axe-core/playwright to run automated WCAG 2.1 AA audits.
 *
 * Strategy:
 * - "Critical" (impact: critical|serious) violations FAIL the test — they
 *   prevent assistive-technology users from using the page at all.
 * - "Minor/moderate" violations are LOGGED as warnings only.
 *
 * Auth: All authenticated pages use the pre-seeded storageState from
 * playwright.config.ts (created by global-setup.ts). The login page test
 * uses no auth.
 *
 * Additional checks:
 * - Keyboard navigation: Tab order, focus reachability
 * - ARIA attributes: roles, aria-labels, filter tab roles
 * - Image alt text
 */
import type { Page } from "@playwright/test"
import { test, expect } from "@playwright/test"
import AxeBuilder from "@axe-core/playwright"
import { mockApiRoutes } from "../helpers/mock-api"
import { openWithMocks, gotoAfterMocks, waitForLibraryHeading } from "../helpers/navigation"
import {
  runAxe,
  assertNoCriticalAxeViolations,
  gotoMockedLibraryNavShell,
  gotoMockedLibraryWithBadges,
  STATUS_BADGE_SELECTOR,
} from "../helpers/accessibility"

// Prefer reduced motion so Framer Motion settles faster than a fixed sleep.
test.use({ reducedMotion: "reduce" })

const HEADING_WAIT = 15_000

/** Mocked pages scanned with full WCAG 2.1 AA axe tags (library uses heading-only ready state). */
const MOCKED_WCAG_TARGETS: Array<{ title: string; prepare: (page: Page) => Promise<void> }> = [
  {
    title: "library",
    prepare: async (page) => {
      await openWithMocks(page, "/library")
      await waitForLibraryHeading(page)
    },
  },
  {
    title: "recommendations",
    prepare: async (page) => {
      await openWithMocks(page, "/recommendations")
      await page.getByRole("heading", { name: /For You|Recommendations/i }).waitFor({ timeout: HEADING_WAIT })
    },
  },
  {
    title: "stats",
    prepare: async (page) => {
      await openWithMocks(page, "/stats")
      await page.getByRole("heading", { name: /Stats/i }).waitFor({ timeout: HEADING_WAIT })
    },
  },
  {
    title: "chat",
    prepare: async (page) => {
      await openWithMocks(page, "/chat")
      await page.getByPlaceholder(/Ask about any game/i).waitFor({ timeout: HEADING_WAIT })
    },
  },
  {
    title: "settings",
    prepare: async (page) => {
      await openWithMocks(page, "/settings")
      await page.getByRole("heading", { name: /Settings/i }).waitFor({ timeout: HEADING_WAIT })
      await page.locator("header").waitFor({ timeout: 10_000 })
    },
  },
]

// ── WCAG 2.1 AA Audits ────────────────────────────────────────────────────────

test.describe("WCAG 2.1 AA Audits", () => {
  test("login page has no critical accessibility violations", async ({ page }) => {
    await page.goto("/login")
    await page.waitForLoadState("domcontentloaded")
    const { critical } = await runAxe(page)
    assertNoCriticalAxeViolations(
      critical,
      `Critical a11y violations:\n${JSON.stringify(critical.map((v) => ({ id: v.id, nodes: v.nodes.length })), null, 2)}`
    )
  })

  for (const { title, prepare } of MOCKED_WCAG_TARGETS) {
    test(`${title} page has no critical accessibility violations`, async ({ page }) => {
      await prepare(page)
      const { critical } = await runAxe(page)
      assertNoCriticalAxeViolations(critical)
    })
  }
})

// ── Keyboard Navigation ───────────────────────────────────────────────────────

test.describe("Keyboard Navigation", () => {
  test.beforeEach(async ({ page }) => {
    await mockApiRoutes(page)
  })

  test("Tab key reaches the search input on library page", async ({ page }) => {
    await gotoMockedLibraryNavShell(page)

    let found = false
    for (let i = 0; i < 15; i++) {
      await page.keyboard.press("Tab")
      const placeholder = await page.evaluate(
        () => document.activeElement?.getAttribute("placeholder") ?? ""
      )
      if (placeholder.toLowerCase().includes("search")) {
        found = true
        break
      }
    }
    expect(found, "Search input should be reachable via Tab key").toBe(true)
  })

  test("Tab key reaches status filter tabs on library page", async ({ page }) => {
    await gotoMockedLibraryNavShell(page)

    const tabLabels = new Set(["All", "Backlog", "Playing", "Played", "Paused", "Abandoned", "Favorites"])
    let foundTab = false
    for (let i = 0; i < 20; i++) {
      await page.keyboard.press("Tab")
      const text = await page.evaluate(
        () => (document.activeElement as HTMLElement)?.textContent?.trim() ?? ""
      )
      if (tabLabels.has(text)) {
        foundTab = true
        break
      }
    }
    expect(foundTab, "A filter tab should be reachable via Tab key").toBe(true)
  })

  test("Escape key closes game detail modal when open", async ({ page }) => {
    await gotoAfterMocks(page, "/library")
    await expect(
      page.getByRole("heading", { name: "Hollow Knight" }).first()
    ).toBeVisible({ timeout: 15_000 })

    await page.getByRole("heading", { name: "Hollow Knight" }).first().click()

    const modal = page.getByRole("dialog")
    const modalOpened = await modal.isVisible().catch(() => false)
    if (modalOpened) {
      await page.keyboard.press("Escape")
      await expect(modal).not.toBeVisible({ timeout: 5_000 })
    }
  })

  test("navigation links receive focus when tabbing through the header", async ({ page }) => {
    await gotoMockedLibraryNavShell(page)

    let focusedHref = ""
    for (let i = 0; i < 10; i++) {
      await page.keyboard.press("Tab")
      focusedHref = await page.evaluate(
        () => (document.activeElement as HTMLAnchorElement)?.href ?? ""
      )
      if (focusedHref.match(/library|recommendations|stats|chat/)) break
    }
    expect(focusedHref, "A nav link should be reachable via Tab key").toMatch(
      /library|recommendations|stats|chat/
    )
  })
})

// ── ARIA Attribute Checks ─────────────────────────────────────────────────────

test.describe("ARIA Attributes", () => {
  test.beforeEach(async ({ page }) => {
    await mockApiRoutes(page)
  })

  test("images on the library page have non-empty alt text or are marked decorative", async ({ page }) => {
    await gotoAfterMocks(page, "/library")
    await waitForLibraryHeading(page)

    const violations = await page.evaluate(() =>
      Array.from(document.querySelectorAll("img"))
        .filter((img) => {
          const alt = img.getAttribute("alt")
          return alt === null || alt === "undefined" || alt === "null"
        })
        .map((img) => img.src.substring(0, 80))
    )
    expect(violations, `Images missing valid alt attribute: ${JSON.stringify(violations)}`).toHaveLength(0)
  })

  test("filter tabs have accessible button roles", async ({ page }) => {
    await gotoAfterMocks(page, "/library")
    await waitForLibraryHeading(page)
    await expect(page.getByRole("button", { name: "Backlog" })).toBeVisible({ timeout: 10_000 })
  })

  test("navigation landmark is present on the library page", async ({ page }) => {
    await gotoAfterMocks(page, "/library")
    await waitForLibraryHeading(page)
    await expect(page.getByRole("banner")).toBeVisible()
  })
})

// ── Status Badges ─────────────────────────────────────────────────────────────
//
// WCAG 1.4.1 (Use of Color): information must not be conveyed by colour alone.
// The mock library (mock-api.ts) includes one game per status.

const ALL_STATUS_LABELS = ["Playing", "Backlog", "Played", "Paused", "Abandoned"] as const

test.describe("Status Badges", () => {
  test.beforeEach(async ({ page }) => {
    await mockApiRoutes(page)
  })

  test("every rendered status badge has a readable text label, not colour only (WCAG 1.4.1)", async ({ page }) => {
    await gotoMockedLibraryWithBadges(page)

    const knownLabels = new Set<string>(ALL_STATUS_LABELS)

    const badges = await page.evaluate(
      (selector) =>
        Array.from(document.querySelectorAll<HTMLElement>(selector)).map((el) => ({
          text: el.textContent?.trim() ?? "",
          tag: el.tagName,
        })),
      STATUS_BADGE_SELECTOR
    )

    const statusBadges = badges.filter((b) => knownLabels.has(b.text))
    expect(statusBadges.length, "At least one status badge must be visible on the library page").toBeGreaterThan(0)

    for (const badge of statusBadges) {
      expect(badge.text, "Badge must carry a non-empty text label").not.toBe("")
      expect(knownLabels.has(badge.text), `"${badge.text}" must be a known status label`).toBe(true)
    }
  })

  test("all five status labels appear as visible text (mock library covers every status)", async ({ page }) => {
    await gotoMockedLibraryWithBadges(page)

    for (const label of ALL_STATUS_LABELS) {
      await expect(
        page.getByText(label, { exact: true }).first(),
        `Status label "${label}" must be visible as text on the library page`
      ).toBeVisible({ timeout: 5_000 })
    }
  })

  test("status badge text is not hidden from assistive technology", async ({ page }) => {
    await gotoMockedLibraryWithBadges(page)

    const violations = await page.evaluate(
      ({ selector, labels }: { selector: string; labels: string[] }) =>
        Array.from(document.querySelectorAll<HTMLElement>(selector))
          .filter((el) => labels.includes(el.textContent?.trim() ?? ""))
          .filter((el) => {
            const style = getComputedStyle(el)
            return (
              el.getAttribute("aria-hidden") === "true" ||
              style.visibility === "hidden" ||
              style.display === "none"
            )
          })
          .map((el) => ({ text: el.textContent?.trim(), ariaHidden: el.getAttribute("aria-hidden") })),
      { selector: STATUS_BADGE_SELECTOR, labels: Array.from(ALL_STATUS_LABELS) }
    )

    expect(
      violations,
      `Status badges must not be hidden from AT: ${JSON.stringify(violations)}`
    ).toHaveLength(0)
  })

  test("status badges are informational, not interactive elements (WCAG 4.1.2)", async ({ page }) => {
    await gotoMockedLibraryWithBadges(page)

    const interactiveBadges = await page.evaluate(
      ({ selector, labels }: { selector: string; labels: string[] }) => {
        const isInteractive = (el: HTMLElement) =>
          ["BUTTON", "A", "INPUT", "SELECT"].includes(el.tagName) ||
          ["button", "link", "menuitem"].includes(el.getAttribute("role") ?? "")

        return Array.from(document.querySelectorAll<HTMLElement>(selector))
          .filter((el) => labels.includes(el.textContent?.trim() ?? ""))
          .filter(isInteractive)
          .map((el) => ({ tag: el.tagName, role: el.getAttribute("role"), text: el.textContent?.trim() }))
      },
      { selector: STATUS_BADGE_SELECTOR, labels: Array.from(ALL_STATUS_LABELS) }
    )

    expect(
      interactiveBadges,
      `Status badges must not have interactive roles: ${JSON.stringify(interactiveBadges)}`
    ).toHaveLength(0)
  })

  test("status badges are in the card body, not overlaid on game cover images (WCAG 1.4.11 architecture guard)", async ({ page }) => {
    await gotoMockedLibraryWithBadges(page)

    const badgesInImageOverlay = await page.evaluate(
      ({ selector, labels }: { selector: string; labels: string[] }) => {
        const imageContainers = document.querySelectorAll<HTMLElement>(
          '[class*="aspect-[460"]'
        )
        const found: Array<{ text: string; parentClass: string }> = []
        imageContainers.forEach((container) => {
          container.querySelectorAll<HTMLElement>(selector).forEach((el) => {
            if (labels.includes(el.textContent?.trim() ?? "")) {
              found.push({
                text: el.textContent?.trim() ?? "",
                parentClass: el.parentElement?.className ?? "",
              })
            }
          })
        })
        return found
      },
      { selector: STATUS_BADGE_SELECTOR, labels: Array.from(ALL_STATUS_LABELS) }
    )

    expect(
      badgesInImageOverlay,
      "Status badges must NOT be inside the cover image overlay — " +
        "they belong in the dark card body so contrast is always guaranteed. " +
        "See GameCard.tsx."
    ).toHaveLength(0)
  })

  test("status badge colours meet WCAG AA contrast — 4.5 : 1 for small text", async ({ page }) => {
    await gotoMockedLibraryWithBadges(page)

    const { violations } = await new AxeBuilder({ page })
      .withRules(["color-contrast"])
      .analyze()

    const badgeViolations = violations.flatMap((v) =>
      v.nodes.filter((n) =>
        ALL_STATUS_LABELS.some((label) => new RegExp(`>\\s*${label}\\s*<`).test(n.html))
      )
    )

    expect(
      badgeViolations.map((n) => ({ html: n.html, impact: n.impact })),
      [
        "Status badge colours must meet WCAG AA 4.5 : 1 for normal text.",
        "Expected ratios: Playing ≥4.5, Backlog ≥4.5, Played ≥4.5, Paused ≥4.5, Abandoned ≥4.5.",
        "If this fails, update the badge variant colours in components/ui/badge.tsx.",
      ].join(" ")
    ).toHaveLength(0)
  })
})

// ── Game Card Accessibility ───────────────────────────────────────────────────

test.describe("Game Card Accessibility", () => {
  test.beforeEach(async ({ page }) => {
    await mockApiRoutes(page)
  })

  test("every game card title heading exposes the full name via a title attribute", async ({ page }) => {
    await gotoMockedLibraryWithBadges(page)

    const violations = await page.evaluate(() =>
      Array.from(document.querySelectorAll<HTMLElement>(".group h2"))
        .filter((h2) => {
          const title = h2.getAttribute("title")
          const text = h2.textContent?.trim() ?? ""
          return !title || title.trim() === "" || title !== text
        })
        .map((h2) => ({ text: h2.textContent?.trim(), title: h2.getAttribute("title") }))
    )

    expect(
      violations,
      "Every game card title <h2> must have a title attribute equal to the full " +
        "game name so visually truncated text (line-clamp-1) remains discoverable " +
        "on hover.  Add title={game.name} to the <h2> in GameCard.tsx.\n" +
        JSON.stringify(violations, null, 2)
    ).toHaveLength(0)
  })
})

// ── Color Contrast ────────────────────────────────────────────────────────────

test.describe("Color Contrast", () => {
  test("login page color contrast meets WCAG AA standard", async ({ page }) => {
    await page.goto("/login")
    await page.waitForLoadState("domcontentloaded")

    const results = await new AxeBuilder({ page }).withRules(["color-contrast"]).analyze()
    const critical = results.violations.filter(
      (v) => v.id === "color-contrast" && (v.impact === "critical" || v.impact === "serious")
    )
    expect(critical, `Contrast violations: ${JSON.stringify(critical.map((v) => v.nodes.length))}`).toHaveLength(0)
  })
})
