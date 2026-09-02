import * as dotenv from "dotenv"
import * as path from "path"

// Load root .env so BASE_URL and other vars are available to integration tests.
// quiet: true suppresses dotenv's own "injecting env... tip:" banner — see
// the matching note in vitest.config.ts for why this runs once per file.
dotenv.config({ path: path.resolve(__dirname, "../.env"), quiet: true })

import "@testing-library/jest-dom"
import React from "react"
import { vi } from "vitest"
import { setupServer } from "msw/node"

// Required by lib/secret.ts (no fallbacks in app code) — CI may inject longer values.
process.env.AUTH_SECRET =
  process.env.AUTH_SECRET?.trim() ||
  "vitest-auth-secret-must-be-32-chars-minimum!!"
process.env.API_SECRET_KEY =
  process.env.API_SECRET_KEY?.trim() ||
  "vitest-api-secret-key-must-be-32-chars-min!!"

// @vitejs/plugin-react v6: ensure React is available for JSX in tests
;(globalThis as unknown as { React: typeof React }).React = React

// Mock next/image — avoid passing Next-only boolean props (fill, priority, unoptimized) to DOM <img>
vi.mock("next/image", () => ({
  default: ({
    src,
    alt,
    className,
  }: {
    src: string
    alt: string
    className?: string
  }) => React.createElement("img", { src, alt, className }),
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

// Mock sonner toast notifications globally.
// Real sonner's `toast` is callable directly (a plain, neutral toast) AND
// carries .success/.error/etc as properties — a plain object here would
// make `toast("message")` throw "toast is not a function" for any
// component using that real, valid usage.
const toastMock = Object.assign(vi.fn(), {
  success: vi.fn(),
  error: vi.fn(),
  info: vi.fn(),
  warning: vi.fn(),
})
vi.mock("sonner", () => ({
  toast: toastMock,
  Toaster: () => null,
}))

// Mock framer-motion globally
vi.mock("framer-motion", () => ({
  motion: {
    div: (props: React.HTMLAttributes<HTMLDivElement> & { children?: React.ReactNode }) => 
      React.createElement("div", props, props.children),
    button: (props: React.ButtonHTMLAttributes<HTMLButtonElement> & { children?: React.ReactNode }) => 
      React.createElement("button", props, props.children),
    span: (props: React.HTMLAttributes<HTMLSpanElement> & { children?: React.ReactNode }) => 
      React.createElement("span", props, props.children),
  },
  AnimatePresence: ({ children }: { children: React.ReactNode }) => children,
}))

// Mock UI components globally
vi.mock("@/components/ui/button", () => ({
  Button: ({ asChild, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement> & { asChild?: boolean; variant?: string; size?: string; children?: React.ReactNode }) =>
    asChild && React.isValidElement(props.children)
      ? React.cloneElement(props.children as React.ReactElement<Record<string, unknown>>, { ...props, children: undefined, ...(props.children as React.ReactElement<Record<string, unknown>>).props })
      : React.createElement("button", props, props.children),
}))

vi.mock("@/components/ui/dialog", () => ({
  Dialog: ({ open, children }: { open?: boolean; children: React.ReactNode }) =>
    open ? React.createElement("div", { role: "dialog" }, children) : null,
  DialogContent: ({ children }: { children: React.ReactNode }) => React.createElement("div", null, children),
  DialogHeader: ({ children }: { children: React.ReactNode }) => React.createElement("div", null, children),
  DialogTitle: ({ children }: { children: React.ReactNode }) => React.createElement("h2", null, children),
  DialogDescription: ({ children }: { children: React.ReactNode }) => React.createElement("p", null, children),
  DialogFooter: ({ children }: { children: React.ReactNode }) => React.createElement("div", null, children),
}))

vi.mock("@/components/ui/select", () => ({
  Select: ({ children, onValueChange }: { children: React.ReactNode; onValueChange?: (value: string) => void }) =>
    React.createElement("select", { onChange: (e: React.ChangeEvent<HTMLSelectElement>) => onValueChange?.(e.target.value) }, children),
  SelectTrigger: ({ children }: { children: React.ReactNode }) => React.createElement("div", null, children),
  SelectValue: ({ placeholder }: { placeholder?: string }) => React.createElement("span", null, placeholder),
  SelectContent: ({ children }: { children: React.ReactNode }) => React.createElement("div", null, children),
  SelectItem: ({ value, children }: { value: string; children: React.ReactNode }) =>
    React.createElement("option", { value }, children),
}))

vi.mock("@/components/ui/tabs", () => ({
  Tabs: ({ children, defaultValue }: { children: React.ReactNode; defaultValue?: string }) =>
    React.createElement("div", { "data-default-value": defaultValue }, children),
  TabsList: ({ children }: { children: React.ReactNode }) => React.createElement("div", { role: "tablist" }, children),
  TabsTrigger: ({ value, children }: { value: string; children: React.ReactNode }) =>
    React.createElement("button", { role: "tab", "data-value": value }, children),
  TabsContent: ({ value, children }: { value: string; children: React.ReactNode }) =>
    React.createElement("div", { role: "tabpanel", "data-value": value }, children),
}))

const TooltipOpenContext = React.createContext(true)
vi.mock("@/components/ui/tooltip", () => ({
  // Honours a controlled `open` so InfoTooltip's click-to-toggle is testable;
  // uncontrolled tooltips render their content (hover can't be simulated).
  Tooltip: ({ children, open }: { children: React.ReactNode; open?: boolean }) =>
    React.createElement(TooltipOpenContext.Provider, { value: open ?? true }, children),
  TooltipTrigger: ({ children }: { children: React.ReactNode }) => children,
  TooltipContent: ({ children }: { children: React.ReactNode }) =>
    React.useContext(TooltipOpenContext) ? React.createElement("div", { role: "tooltip" }, children) : null,
  TooltipProvider: ({ children }: { children: React.ReactNode }) => children,
}))

// Global MSW server for API mocking
export const server = setupServer()

beforeAll(() => server.listen({ onUnhandledRequest: "bypass" }))
afterEach(() => server.resetHandlers())
afterAll(() => server.close())

// Suppress console.error noise from React in tests (e.g. act() warnings)
const originalError = console.error
// Every component's catch block in this codebase logs the same way —
// console.error("Failed to <thing>:", err) — deliberately, so a real
// production error still reaches the browser console. Matching the shape
// rather than an enumerated list of exact phrases means a newly written
// component's own "Failed to ..." log doesn't have to be added here by
// hand; this only silences the printed line in test output, never the
// underlying test assertion, so a genuine bug still fails its test.
const COMPONENT_API_FAILURE_LOG = /^Failed to /

beforeAll(() => {
  console.error = (...args: unknown[]) => {
    if (
      typeof args[0] === "string" &&
      (args[0].includes("Warning:") || args[0].includes("act("))
    ) {
      return
    }
    // Intentional catch-path logs from components when API mocks reject
    if (typeof args[0] === "string" && COMPONENT_API_FAILURE_LOG.test(args[0])) {
      return
    }
    originalError(...args)
  }
})

afterAll(() => {
  console.error = originalError
})
