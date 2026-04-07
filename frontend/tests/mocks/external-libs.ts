/**
 * Mock implementations for external libraries.
 */
import { vi } from "vitest"
import React from "react"

export const mockSonner = {
  toast: {
    success: vi.fn(),
    error: vi.fn(),
    info: vi.fn(),
    warning: vi.fn(),
  },
  Toaster: () => null,
}

export const mockFramerMotion = {
  motion: {
    div: (props: React.HTMLAttributes<HTMLDivElement> & { children?: React.ReactNode }) => 
      React.createElement("div", props, props.children),
    button: (props: React.ButtonHTMLAttributes<HTMLButtonElement> & { children?: React.ReactNode }) => 
      React.createElement("button", props, props.children),
    span: (props: React.HTMLAttributes<HTMLSpanElement> & { children?: React.ReactNode }) => 
      React.createElement("span", props, props.children),
  },
  AnimatePresence: ({ children }: { children: React.ReactNode }) => children,
}

export const mockLucideReact = {
  // Add commonly used icons as needed
  ChevronDown: () => React.createElement("span", null, "▼"),
  ChevronUp: () => React.createElement("span", null, "▲"),
  X: () => React.createElement("span", null, "×"),
  Check: () => React.createElement("span", null, "✓"),
  Search: () => React.createElement("span", null, "🔍"),
  Star: () => React.createElement("span", null, "⭐"),
  Clock: () => React.createElement("span", null, "🕐"),
  Heart: () => React.createElement("span", null, "❤️"),
  ThumbsUp: () => React.createElement("span", null, "👍"),
  ThumbsDown: () => React.createElement("span", null, "👎"),
  EyeOff: () => React.createElement("span", null, "👁️"),
}
