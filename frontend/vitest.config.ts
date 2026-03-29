import { defineConfig } from "vitest/config"
import react from "@vitejs/plugin-react"
import path from "path"
import { config as loadEnv } from "dotenv"

// Load .env (single source of truth). Pass BASE_URL to workers — no fallback.
loadEnv({ path: path.resolve(__dirname, "../.env") })

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    env: process.env.BASE_URL ? { BASE_URL: process.env.BASE_URL } : {},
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
        // Radix UI primitives — thin wrappers around third-party components; exercised via consumer components
        "components/ui/**",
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
