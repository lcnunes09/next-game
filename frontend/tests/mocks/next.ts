/**
 * Mock implementations for Next.js modules.
 * Import these in vitest.setup.ts for global availability.
 */
import { vi } from "vitest"
import React from "react"

export const mockNextImage = {
  default: (props: { src: string; alt: string; [key: string]: unknown }) =>
    React.createElement("img", props),
}

export const mockNextNavigation = {
  useRouter: vi.fn(() => ({
    push: vi.fn(),
    replace: vi.fn(),
    back: vi.fn(),
    forward: vi.fn(),
    refresh: vi.fn(),
    prefetch: vi.fn(),
  })),
  usePathname: vi.fn(() => "/"),
  useSearchParams: vi.fn(() => new URLSearchParams()),
}
