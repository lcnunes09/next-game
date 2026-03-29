import "@testing-library/jest-dom"
import React from "react"
import { vi } from "vitest"

// Required by lib/secret.ts (no fallbacks in app code) — CI may inject longer values.
process.env.AUTH_SECRET =
  process.env.AUTH_SECRET?.trim() ||
  "vitest-auth-secret-must-be-32-chars-minimum!!"
process.env.API_SECRET_KEY =
  process.env.API_SECRET_KEY?.trim() ||
  "vitest-api-secret-key-must-be-32-chars-min!!"

// @vitejs/plugin-react v6: ensure React is available for JSX in tests
;(globalThis as unknown as { React: typeof React }).React = React

// Mock next/image globally — prevents real image loading in tests
vi.mock("next/image", () => ({
  default: ({ src, alt, ...props }: { src: string; alt: string; [key: string]: unknown }) =>
    Object.assign(document.createElement("img"), { src, alt, ...props }),
}))

// Mock next/navigation
// useRouter is a vi.fn() so individual tests can override it via .mockReturnValue()
vi.mock("next/navigation", () => ({
  useRouter: vi.fn().mockReturnValue({
    push: vi.fn(),
    replace: vi.fn(),
    prefetch: vi.fn(),
    back: vi.fn(),
    forward: vi.fn(),
    refresh: vi.fn(),
  }),
  usePathname: vi.fn().mockReturnValue("/"),
  useSearchParams: vi.fn().mockReturnValue(new URLSearchParams()),
  redirect: vi.fn(),
}))

// Suppress console.error noise from React in tests (e.g. act() warnings)
const originalError = console.error
beforeAll(() => {
  console.error = (...args: unknown[]) => {
    if (
      typeof args[0] === "string" &&
      (args[0].includes("Warning:") || args[0].includes("act("))
    ) {
      return
    }
    originalError(...args)
  }
})

afterAll(() => {
  console.error = originalError
})
