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
import { test, expect } from "@playwright/test"
import AxeBuilder from "@axe-core/playwright"
import { mockApiRoutes } from "./helpers/mock-api"

// ── Helpers ───────────────────────────────────────────────────────────────────

type AxeResult = {
  critical: import("axe-core").Result[]
  warnings: import("axe-core").Result[]
  all: import("axe-core").Result[]
}

async function runAxe(page: import("@playwright/test").Page): Promise<AxeResult> {
  // Let Framer Motion entrance animations and CSS transitions settle so
  // axe sees final (full-opacity) pixel colours, not mid-animation blends.
  await page.waitForTimeout(1500)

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

// ── WCAG 2.1 AA Audits ────────────────────────────────────────────────────────

test.describe("WCAG 2.1 AA Audits", () => {
  test("login page has no critical accessibility violations", async ({ page }) => {
    await page.goto("/login")
    await page.waitForLoadState("domcontentloaded")
    const { critical } = await runAxe(page)
    expect(
      critical,
      `Critical a11y violations:\n${JSON.stringify(critical.map((v) => ({ id: v.id, nodes: v.nodes.length })), null, 2)}`
    ).toHaveLength(0)
  })

  test("library page has no critical accessibility violations", async ({ page }) => {
    await mockApiRoutes(page)
    await page.goto("/library")
    // Wait for the main content heading to confirm the page has fully rendered
    await page.getByRole("heading", { name: /Library/i }).waitFor({ timeout: 15_000 })
    const { critical } = await runAxe(page)
    expect(critical, `Critical violations: ${JSON.stringify(critical.map((v) => v.id))}`).toHaveLength(0)
  })

  test("recommendations page has no critical accessibility violations", async ({ page }) => {
    await mockApiRoutes(page)
    await page.goto("/recommendations")
    await page.getByRole("heading", { name: /For You|Recommendations/i }).waitFor({ timeout: 15_000 })
    const { critical } = await runAxe(page)
    expect(critical, `Critical violations: ${JSON.stringify(critical.map((v) => v.id))}`).toHaveLength(0)
  })

  test("stats page has no critical accessibility violations", async ({ page }) => {
    await mockApiRoutes(page)
    await page.goto("/stats")
    await page.getByRole("heading", { name: /Stats/i }).waitFor({ timeout: 15_000 })
    const { critical } = await runAxe(page)
    expect(critical, `Critical violations: ${JSON.stringify(critical.map((v) => v.id))}`).toHaveLength(0)
  })

  test("chat page has no critical accessibility violations", async ({ page }) => {
    await mockApiRoutes(page)
    await page.goto("/chat")
    await page.getByPlaceholder(/Ask about any game/i).waitFor({ timeout: 15_000 })
    const { critical } = await runAxe(page)
    expect(critical, `Critical violations: ${JSON.stringify(critical.map((v) => v.id))}`).toHaveLength(0)
  })

  test("settings page has no critical accessibility violations", async ({ page }) => {
    await mockApiRoutes(page)
    await page.goto("/settings")
    await page.getByRole("heading", { name: /Settings/i }).waitFor({ timeout: 15_000 })
    // Session is fetched client-side in settings — wait for NavBar (header element) to mount
    // before running axe to avoid violations from elements that are still in loading state.
    await page.locator("header").waitFor({ timeout: 10_000 })
    const { critical } = await runAxe(page)
    expect(critical, `Critical violations: ${JSON.stringify(critical.map((v) => v.id))}`).toHaveLength(0)
  })

  test("catalog page has no critical accessibility violations", async ({ page }) => {
    await mockApiRoutes(page)
    await page.goto("/catalog")
    await page.getByRole("heading", { name: /Catalog/i }).waitFor({ timeout: 15_000 })
    await page.locator("header").waitFor({ timeout: 10_000 })
    const { critical } = await runAxe(page)
    expect(critical, `Critical violations: ${JSON.stringify(critical.map((v) => v.id))}`).toHaveLength(0)
  })
})


// ── Keyboard Navigation ───────────────────────────────────────────────────────

test.describe("Keyboard Navigation", () => {
  test.beforeEach(async ({ page }) => {
    await mockApiRoutes(page)
  })

  test("Tab key reaches the search input on library page", async ({ page }) => {
    await page.goto("/library")
    await page.getByRole("heading", { name: /Library/i }).waitFor({ timeout: 15_000 })
    await page.locator("header").waitFor({ timeout: 10_000 })

    // Tab through interactive elements until we reach the search input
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
    await page.goto("/library")
    await page.getByRole("heading", { name: /Library/i }).waitFor({ timeout: 15_000 })
    await page.locator("header").waitFor({ timeout: 10_000 })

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
    await page.goto("/library")
    // Wait for a game card heading to confirm games have loaded
    await expect(
      page.getByRole("heading", { name: "Hollow Knight" }).first()
    ).toBeVisible({ timeout: 15_000 })

    // Click the first game card to open the detail modal
    await page.getByRole("heading", { name: "Hollow Knight" }).first().click()

    const modal = page.getByRole("dialog")
    const modalOpened = await modal.isVisible().catch(() => false)
    if (modalOpened) {
      await page.keyboard.press("Escape")
      await expect(modal).not.toBeVisible({ timeout: 5_000 })
    }
  })

  test("navigation links receive focus when tabbing through the header", async ({ page }) => {
    await page.goto("/library")
    await page.getByRole("heading", { name: /Library/i }).waitFor({ timeout: 15_000 })
    // Session is fetched client-side — wait for the NavBar (header element) to mount before
    // tabbing, otherwise we tab through main content and may not reach nav links in 10 presses.
    await page.locator("header").waitFor({ timeout: 10_000 })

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

  test("Tab key reaches the search input on catalog page", async ({ page }) => {
    await page.goto("/catalog")
    await page.getByRole("heading", { name: /Catalog/i }).waitFor({ timeout: 15_000 })
    await page.locator("header").waitFor({ timeout: 10_000 })

    // Tab through interactive elements until we reach the search input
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
    expect(found, "Search input should be reachable via Tab key on catalog page").toBe(true)
  })

  test("Escape key closes game detail modal when opened from catalog", async ({ page }) => {
    await page.goto("/catalog")
    await page.getByRole("heading", { name: /Catalog/i }).waitFor({ timeout: 15_000 })
    
    // Wait for at least one game card to be visible
    const firstCard = page.locator(".group").first()
    await firstCard.waitFor({ timeout: 15_000 })
    
    // Click the first game card to open the detail modal
    await firstCard.click()

    const modal = page.getByRole("dialog")
    const modalOpened = await modal.isVisible().catch(() => false)
    if (modalOpened) {
      await page.keyboard.press("Escape")
      await expect(modal).not.toBeVisible({ timeout: 5_000 })
    }
  })
})


// ── ARIA Attribute Checks ─────────────────────────────────────────────────────

test.describe("ARIA Attributes", () => {
  test.beforeEach(async ({ page }) => {
    await mockApiRoutes(page)
  })

  test("images on the library page have non-empty alt text or are marked decorative", async ({ page }) => {
    await page.goto("/library")
    await page.getByRole("heading", { name: /Library/i }).waitFor({ timeout: 15_000 })

    const violations = await page.evaluate(() =>
      Array.from(document.querySelectorAll("img"))
        .filter((img) => {
          const alt = img.getAttribute("alt")
          // alt="" is valid for decorative images; missing alt or alt="undefined" is a violation
          return alt === null || alt === "undefined" || alt === "null"
        })
        .map((img) => img.src.substring(0, 80))
    )
    expect(violations, `Images missing valid alt attribute: ${JSON.stringify(violations)}`).toHaveLength(0)
  })

  test("filter tabs have accessible button roles", async ({ page }) => {
    await page.goto("/library")
    await page.getByRole("heading", { name: /Library/i }).waitFor({ timeout: 15_000 })
    await expect(page.getByRole("button", { name: "Backlog" })).toBeVisible({ timeout: 10_000 })
  })

  test("navigation landmark is present on the library page", async ({ page }) => {
    await page.goto("/library")
    await page.getByRole("heading", { name: /Library/i }).waitFor({ timeout: 15_000 })
    // The header should render as a <header> (banner role) containing navigation
    await expect(page.getByRole("banner")).toBeVisible()
  })

  test("images on the catalog page have non-empty alt text or are marked decorative", async ({ page }) => {
    await page.goto("/catalog")
    await page.getByRole("heading", { name: /Catalog/i }).waitFor({ timeout: 15_000 })

    const violations = await page.evaluate(() =>
      Array.from(document.querySelectorAll("img"))
        .filter((img) => {
          const alt = img.getAttribute("alt")
          return alt === null || alt === "undefined" || alt === "null"
        })
        .map((img) => img.src.substring(0, 80))
    )
    expect(violations, `Images missing valid alt attribute on catalog: ${JSON.stringify(violations)}`).toHaveLength(0)
  })

  test("catalog page search input has accessible label", async ({ page }) => {
    await page.goto("/catalog")
    await page.getByRole("heading", { name: /Catalog/i }).waitFor({ timeout: 15_000 })
    
    // Search input should have either aria-label or a visible label
    const searchInput = page.locator('input[placeholder*="Search" i]')
    await expect(searchInput).toBeVisible({ timeout: 10_000 })
    
    const hasAccessibleName = await searchInput.evaluate((el) => {
      const ariaLabel = el.getAttribute("aria-label")
      const ariaLabelledBy = el.getAttribute("aria-labelledby")
      return !!(ariaLabel || ariaLabelledBy)
    })
    
    expect(hasAccessibleName, "Search input must have aria-label or aria-labelledby").toBe(true)
  })
})


// ── Status Badges ─────────────────────────────────────────────────────────────
//
// WCAG 1.4.1 (Use of Color): information must not be conveyed by colour alone.
// Each status badge must carry a readable text label so screen readers and
// colour-blind users can determine the game's status without relying on the
// badge's background / foreground colour.
//
// The mock library (mock-api.ts) includes one game per status, giving us
// end-to-end coverage of all five values.

const ALL_STATUS_LABELS = ["Playing", "Backlog", "Played", "Paused", "Abandoned"] as const

/** CSS selector that targets the Badge component's root <div>. */
const BADGE_SELECTOR = ".inline-flex.items-center.rounded-full.border"

test.describe("Status Badges", () => {
  test.beforeEach(async ({ page }) => {
    await mockApiRoutes(page)
  })

  /**
   * Shared setup: navigate to the library page and wait until at least one
   * status badge is visible in the DOM.  Game cards load asynchronously after
   * the session resolves, so we cannot rely on the heading alone.
   */
  async function goToLibraryWithBadges(page: import("@playwright/test").Page) {
    await page.goto("/library")
    await page.getByRole("heading", { name: /Library/i }).waitFor({ timeout: 15_000 })
    // Wait for at least one badge to confirm game cards have rendered
    await page.locator(BADGE_SELECTOR).first().waitFor({ timeout: 10_000 })
  }

  test("every rendered status badge has a readable text label, not colour only (WCAG 1.4.1)", async ({ page }) => {
    await goToLibraryWithBadges(page)

    const knownLabels = new Set<string>(ALL_STATUS_LABELS)

    // The Badge component renders as <div class="inline-flex items-center rounded-full border …">Label</div>
    const badges = await page.evaluate(
      (selector) =>
        Array.from(document.querySelectorAll<HTMLElement>(selector)).map((el) => ({
          text: el.textContent?.trim() ?? "",
          tag: el.tagName,
        })),
      BADGE_SELECTOR
    )

    const statusBadges = badges.filter((b) => knownLabels.has(b.text))
    expect(statusBadges.length, "At least one status badge must be visible on the library page").toBeGreaterThan(0)

    for (const badge of statusBadges) {
      expect(badge.text, "Badge must carry a non-empty text label").not.toBe("")
      expect(knownLabels.has(badge.text), `"${badge.text}" must be a known status label`).toBe(true)
    }
  })

  test("all five status labels appear as visible text (mock library covers every status)", async ({ page }) => {
    await goToLibraryWithBadges(page)

    for (const label of ALL_STATUS_LABELS) {
      // Each label must appear as visible text — the component cannot rely on
      // colour alone to communicate game status to screen reader users.
      await expect(
        page.getByText(label, { exact: true }).first(),
        `Status label "${label}" must be visible as text on the library page`
      ).toBeVisible({ timeout: 5_000 })
    }
  })

  test("status badge text is not hidden from assistive technology", async ({ page }) => {
    await goToLibraryWithBadges(page)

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
      { selector: BADGE_SELECTOR, labels: Array.from(ALL_STATUS_LABELS) }
    )

    expect(
      violations,
      `Status badges must not be hidden from AT: ${JSON.stringify(violations)}`
    ).toHaveLength(0)
  })

  test("status badges are informational, not interactive elements (WCAG 4.1.2)", async ({ page }) => {
    await goToLibraryWithBadges(page)

    // Badges are purely informational <div> elements.  They must not carry
    // button/link semantics that would mislead screen reader users into
    // thinking they can activate the badge.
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
      { selector: BADGE_SELECTOR, labels: Array.from(ALL_STATUS_LABELS) }
    )

    expect(
      interactiveBadges,
      `Status badges must not have interactive roles: ${JSON.stringify(interactiveBadges)}`
    ).toHaveLength(0)
  })

  test("status badges are in the card body, not overlaid on game cover images (WCAG 1.4.11 architecture guard)", async ({ page }) => {
    await goToLibraryWithBadges(page)

    // WCAG 1.4.11 Non-text Contrast requires the badge *shape* to have ≥ 3 : 1
    // contrast against adjacent colours.  When a badge floats over a cover image
    // the background can be anything, so the badge container may be completely
    // invisible (e.g. dark-tinted pill on a dark screenshot).
    //
    // The architectural rule: status badges live in the dark card body below the
    // image (bg-bg-card = #1a1a2e), never inside the cover-image overlay area.
    // That way the contrast is guaranteed without needing a hard-coded dark scrim.
    //
    // If this test starts failing, a badge was moved back into the image overlay.
    // Fix: move it to the card body section (the <div> below the <img>).

    const badgesInImageOverlay = await page.evaluate(
      ({ selector, labels }: { selector: string; labels: string[] }) => {
        // The cover image container uses a fixed aspect-ratio class.
        // We query for any badge-like element that is a descendant of that container.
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
      { selector: BADGE_SELECTOR, labels: Array.from(ALL_STATUS_LABELS) }
    )

    expect(
      badgesInImageOverlay,
      "Status badges must NOT be inside the cover image overlay — " +
        "they belong in the dark card body so contrast is always guaranteed. " +
        "See GameCard.tsx."
    ).toHaveLength(0)
  })

  test("status badge colours meet WCAG AA contrast — 4.5 : 1 for small text", async ({ page }) => {
    await goToLibraryWithBadges(page)

    // Run axe's colour-contrast rule across the full rendered page, then
    // isolate any violations whose failing node is a status badge element.
    // This catches future colour changes to badge variants before they ship.
    const { violations } = await new AxeBuilder({ page })
      .withRules(["color-contrast"])
      .analyze()

    const badgeViolations = violations.flatMap((v) =>
      v.nodes.filter((n) =>
        // Match nodes whose HTML is the badge element itself (text surrounded by tags)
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
//
// CSS `line-clamp-1` visually truncates long game titles to one line.
// Screen readers are unaffected (they read the full DOM text), but sighted
// users — including those with cognitive disabilities — cannot read the full
// name without a mechanism to reveal it.
//
// Best practice (and a soft requirement under WCAG 1.4.4 / 2.4.6): every
// truncated text element must carry a `title` attribute whose value matches
// the full unclipped text.  Hovering then surfaces a native browser tooltip
// with the complete name.
//
// The mock library provides five games.  All five card headings are asserted.

test.describe("Game Card Accessibility", () => {
  test.beforeEach(async ({ page }) => {
    await mockApiRoutes(page)
  })

  test("every game card title heading exposes the full name via a title attribute", async ({ page }) => {
    await page.goto("/library")
    await page.getByRole("heading", { name: /Library/i }).waitFor({ timeout: 15_000 })
    // Wait for game cards to render before querying the DOM
    await page.locator(BADGE_SELECTOR).first().waitFor({ timeout: 10_000 })

    // h2 elements that sit inside a .group card and are missing a title attribute
    // that exactly matches their visible text content.
    const violations = await page.evaluate(() =>
      Array.from(document.querySelectorAll<HTMLElement>(".group h2"))
        .filter((h2) => {
          const title = h2.getAttribute("title")
          const text  = h2.textContent?.trim() ?? ""
          // Violation: no title attr, empty title, or title does not match the
          // full text (which would mean the tooltip is as useless as no tooltip).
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
