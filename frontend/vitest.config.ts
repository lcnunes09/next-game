import { defineConfig } from "vitest/config"
import react from "@vitejs/plugin-react"
import path from "path"

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    globals: true,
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
        "middleware.ts",
      ],
      exclude: [
        "**/*.d.ts",
        "**/*.config.*",
        "node_modules/**",
        ".next/**",
        "tests/**",
        "components/ui/**",
        // PerformancePanel uses browser-only APIs (PerformanceObserver, Web Vitals,
        // performance.getEntriesByType) that are incompatible with jsdom.
        // It is a developer debugging tool with no application logic to unit-test.
        "components/PerformancePanel.tsx",
        // Dev-only authentication route (NODE_ENV check prevents testing in test env)
        "app/api/auth/dev-login/**",
        // Insights page components - feature in progress, tests pending
        "components/FeedbackHistoryTab.tsx",
        "components/HowItWorksTab.tsx",
        "components/LearnedPreferencesTab.tsx",
        // Analytics tracking - feature in progress, tests pending
        "lib/tracking.ts",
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
