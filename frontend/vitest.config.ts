import { defineConfig } from "vitest/config"
import react from "@vitejs/plugin-react"
import path from "path"
import { config as loadEnv } from "dotenv"

// Load .env (single source of truth). Pass BASE_URL to workers — no fallback.
// quiet: true suppresses dotenv's own "injecting env... tip:" banner, which
// otherwise reprints (with a different random tip) once per test file, since
// each worker re-runs this config/setup in its own context.
loadEnv({ path: path.resolve(__dirname, "../.env"), quiet: true })

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    env: process.env.BASE_URL ? { BASE_URL: process.env.BASE_URL } : {},
    globals: true,
    // One jsdom worker per core saturates the CPU under coverage, pushing
    // interaction-heavy tests past the 5s timeout. Measured on 16 cores:
    // half the workers ran the suite in ~52s vs ~82s, with no timeouts.
    maxWorkers: "50%",
    // Files share a worker's jsdom and module cache instead of rebuilding
    // jsdom per file, which was ~43% of run time (~40s → ~20s). Per-file
    // state is reset in vitest.setup.ts; MSW is one server per worker
    // (tests/mocks/server.ts).
    isolate: false,
    // "verbose": lists every individual test by name (one line each) as it
    // finishes, without the default reporter's live-redrawing progress
    // tree (the repeated "[queued]" / "3/16" blocks) — still prints full
    // detail for any failure.
    reporters: ["verbose"],
    setupFiles: ["./vitest.setup.ts"],
    include: ["tests/unit/**/*.test.{ts,tsx}", "tests/integration/**/*.test.{ts,tsx}"],
    exclude: ["tests/e2e/**", "node_modules/**"],
    coverage: {
      provider: "v8",
      reporter: ["text", "json", "json-summary", "html", "lcov"],
      reportsDirectory: "./coverage",
      include: [
        "components/**/*.{ts,tsx}",
        "lib/**/*.{ts,tsx}",
        "app/api/**/*.{ts,tsx}",
        "proxy.ts",
      ],
      exclude: [
        "**/*.d.ts",
        "**/*.config.*",
        "node_modules/**",
        ".next/**",
        "tests/**",
        // Dev-only performance debugging panel; uses PerformanceObserver, Web Vitals, performance.getEntriesByType
        // — browser APIs incompatible with jsdom. No application logic; developer tool only.
        "components/PerformancePanel.tsx",
      ],
      thresholds: {
        lines: 80,
        functions: 80,
        branches: 75,
        statements: 80,
      },
    },
  },
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./"),
    },
  },
})
