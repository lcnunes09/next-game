import "./playwright-env.cjs"
import { defineConfig, devices } from "@playwright/test"
import * as dotenv from "dotenv"
import * as path from "path"

/**
 * Load the root .env so process.env.AUTH_SECRET matches the running dev server.
 * Without this, createTestJWT signs with the fallback string and every request
 * is rejected as unauthorised.
 */
dotenv.config({
  path: path.resolve(__dirname, "../.env"),
  quiet: true,
})

/**
 * Playwright configuration for E2E and accessibility testing.
 *
 * Local dev (fast feedback):  npx playwright test  — Chromium only
 * Full browser matrix (CI):   CI=1 npx playwright test
 * BrowserStack:               BROWSERSTACK=1 npx playwright test --project=browserstack-chrome
 *
 * Set BROWSERSTACK_USERNAME and BROWSERSTACK_ACCESS_KEY in environment
 * to run against BrowserStack Automate.
 */

const isBrowserStack = !!process.env.BROWSERSTACK
const isCI = !!process.env.CI

/** Monorepo root — so `npx playwright show-report` from repo root finds the HTML report */
const PLAYWRIGHT_REPORT_DIR = path.resolve(__dirname, "../playwright-report")

export default defineConfig({
  testDir: "./tests/e2e",

  /**
   * Per-test timeout.
   * 30 s is plenty for a local dev server with mocked API calls.
   * CI gets 60 s to account for slower infrastructure.
   */
  timeout: isCI ? 60_000 : 30_000,

  /** Assertion timeout — how long expect(...) waits before failing. */
  expect: { timeout: 10_000 },

  /** All test files run in parallel; tests within each file run sequentially. */
  fullyParallel: true,

  /** Retry twice on CI; once locally to handle first-compile latency on a dev server. */
  retries: isCI ? 2 : 1,

  /**
   * Parallelism:
   * - BrowserStack: 1 to respect API rate limits.
   * - CI: 4 workers (enough for most hosted runners).
   * - Local: 4 workers (sane default on a developer machine).
   */
  workers: isBrowserStack ? 1 : 4,

  reporter: [
    ["html", { outputFolder: PLAYWRIGHT_REPORT_DIR, open: "never" }],
    ["json", { outputFile: path.join(PLAYWRIGHT_REPORT_DIR, "results.json") }],
    isCI ? ["github"] : ["list"],
  ],

  /**
   * Global setup: creates e2e-auth-state.json once so every browser context
   * starts with a valid ng_session cookie — no per-test cookie writes.
   */
  globalSetup: "./tests/e2e/helpers/global-setup.ts",

  use: {
    /** Base URL — override with BASE_URL env var for staging/prod */
    baseURL: process.env.BASE_URL ?? "http://localhost:3000",

    /**
     * Shared auth state created by globalSetup.
     * Tests that need an unauthenticated context call context.clearCookies()
     * in their beforeEach (see auth.spec.ts).
     */
    storageState: "e2e-auth-state.json",

    /** Collect traces on first retry only to avoid bloating storage. */
    trace: "on-first-retry",

    /** Screenshot on failure for debugging. */
    screenshot: "only-on-failure",

    /** Video only on retry to avoid recording successful runs. */
    video: "on-first-retry",
  },

  projects: [
    // ── Local: Chromium only for fast feedback ───────────────────────────
    // Running all 5 browsers locally means 225 tests that take 3-5 minutes
    // for the same coverage you get from a single browser in 45 seconds.
    // Use --project=firefox (etc.) manually when cross-browser parity matters.
    ...(isCI || isBrowserStack
      ? []
      : [
          {
            name: "chromium",
            use: { ...devices["Desktop Chrome"] },
          },
        ]),

    // ── CI: Full browser matrix ──────────────────────────────────────────
    ...(isCI
      ? [
          { name: "chromium", use: { ...devices["Desktop Chrome"] } },
          { name: "firefox",  use: { ...devices["Desktop Firefox"] } },
          { name: "webkit",   use: { ...devices["Desktop Safari"] } },
          { name: "mobile-chrome", use: { ...devices["Pixel 5"] } },
          { name: "mobile-safari", use: { ...devices["iPhone 13"] } },
        ]
      : []),

    // ── BrowserStack Automate (opt-in via BROWSERSTACK=1) ────────────────
    ...(isBrowserStack
      ? [
          {
            name: "browserstack-chrome",
            use: {
              connectOptions: {
                wsEndpoint: `wss://cdp.browserstack.com/playwright?caps=${encodeURIComponent(
                  JSON.stringify({
                    browser: "chrome",
                    browser_version: "latest",
                    os: "Windows",
                    os_version: "11",
                    name: "NextGame E2E – Chrome",
                    build: process.env.GITHUB_RUN_NUMBER ?? "local",
                    "browserstack.username": process.env.BROWSERSTACK_USERNAME,
                    "browserstack.accessKey": process.env.BROWSERSTACK_ACCESS_KEY,
                  })
                )}`,
              },
            },
          },
          {
            name: "browserstack-safari",
            use: {
              connectOptions: {
                wsEndpoint: `wss://cdp.browserstack.com/playwright?caps=${encodeURIComponent(
                  JSON.stringify({
                    browser: "safari",
                    browser_version: "17",
                    os: "OS X",
                    os_version: "Sonoma",
                    name: "NextGame E2E – Safari",
                    build: process.env.GITHUB_RUN_NUMBER ?? "local",
                    "browserstack.username": process.env.BROWSERSTACK_USERNAME,
                    "browserstack.accessKey": process.env.BROWSERSTACK_ACCESS_KEY,
                  })
                )}`,
              },
            },
          },
          {
            name: "browserstack-firefox",
            use: {
              connectOptions: {
                wsEndpoint: `wss://cdp.browserstack.com/playwright?caps=${encodeURIComponent(
                  JSON.stringify({
                    browser: "playwright-firefox",
                    browser_version: "latest",
                    os: "Windows",
                    os_version: "11",
                    name: "NextGame E2E – Firefox",
                    build: process.env.GITHUB_RUN_NUMBER ?? "local",
                    "browserstack.username": process.env.BROWSERSTACK_USERNAME,
                    "browserstack.accessKey": process.env.BROWSERSTACK_ACCESS_KEY,
                  })
                )}`,
              },
            },
          },
          {
            name: "browserstack-mobile-safari",
            use: {
              connectOptions: {
                wsEndpoint: `wss://cdp.browserstack.com/playwright?caps=${encodeURIComponent(
                  JSON.stringify({
                    device: "iPhone 15",
                    os_version: "17",
                    browser: "safari",
                    name: "NextGame E2E – Mobile Safari",
                    build: process.env.GITHUB_RUN_NUMBER ?? "local",
                    "browserstack.username": process.env.BROWSERSTACK_USERNAME,
                    "browserstack.accessKey": process.env.BROWSERSTACK_ACCESS_KEY,
                  })
                )}`,
              },
            },
          },
          {
            name: "browserstack-mobile-chrome",
            use: {
              connectOptions: {
                wsEndpoint: `wss://cdp.browserstack.com/playwright?caps=${encodeURIComponent(
                  JSON.stringify({
                    device: "Google Pixel 8",
                    os_version: "14.0",
                    browser: "chrome",
                    name: "NextGame E2E – Mobile Chrome",
                    build: process.env.GITHUB_RUN_NUMBER ?? "local",
                    "browserstack.username": process.env.BROWSERSTACK_USERNAME,
                    "browserstack.accessKey": process.env.BROWSERSTACK_ACCESS_KEY,
                  })
                )}`,
              },
            },
          },
        ]
      : []),
  ],

  // Start Next.js dev server when running E2E locally.
  // In CI, the server is started by the workflow before Playwright runs.
  // reuseExistingServer: true — pre-start with `npm run dev` for faster iteration.
  webServer: isCI
    ? undefined
    : {
        command: "npm run dev -- --port 3000",
        url: "http://localhost:3000",
        reuseExistingServer: true,
        timeout: 120_000,
        // Playwright sets NODE_OPTIONS for the test runner (e.g. playwright-env.cjs).
        // The Next dev server inherits it and breaks `node --require dotenv/config`.
        env: { ...process.env, NODE_OPTIONS: "" },
      },
})
