/**
 * Unit tests for components/AppShell.tsx — the wrapper every authenticated
 * route renders inside (see app/(app)/layout.tsx).
 */
import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { AppShell } from "@/components/AppShell"
import { SessionProvider } from "@/components/SessionProvider"
import type { Session } from "@/lib/auth"

const mockSession: Session = { steamId: "1", name: "Luciana", avatar: "" }

function renderShell(children: React.ReactNode) {
  return render(
    <SessionProvider session={mockSession}>
      <AppShell>{children}</AppShell>
    </SessionProvider>
  )
}

describe("AppShell", () => {
  it("renders NavBar, the page content in a labelled main, and BottomNav", () => {
    renderShell(<p>Page content</p>)
    // NavBar's desktop row and BottomNav are both "Primary" — real browsers
    // show only one at a time (a CSS display toggle at the `md` breakpoint),
    // but jsdom applies no CSS, so both are present here. Two is correct.
    expect(screen.getAllByRole("navigation", { name: "Primary" })).toHaveLength(2)
    expect(screen.getByText("Page content")).toBeInTheDocument()
    expect(screen.getByTestId("page-container").tagName).toBe("MAIN")
  })

  it("gives every page the same width token", () => {
    renderShell(<p>x</p>)
    expect(screen.getByTestId("page-container")).toHaveClass("max-w-page")
  })
})
