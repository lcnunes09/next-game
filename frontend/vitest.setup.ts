import "@testing-library/jest-dom"
import React from "react"
import { vi } from "vitest"

// @vitejs/plugin-react v6: ensure React is available for JSX in tests
;(globalThis as unknown as { React: typeof React }).React = React

// Mock next/image globally — prevents real image loading in tests
vi.mock("next/image", () => ({
  default: ({ src, alt, ...props }: { src: string; alt: string; [key: string]: unknown }) => {
    // eslint-disable-next-line @next/next/no-img-element
    return Object.assign(document.createElement("img"), { src, alt, ...props })
  },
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
