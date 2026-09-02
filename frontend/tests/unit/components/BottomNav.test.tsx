/**
 * Unit tests for components/BottomNav.tsx — the fixed mobile nav.
 */
import { describe, it, expect } from "vitest"
import { render, screen, fireEvent } from "@testing-library/react"
import { BottomNav } from "@/components/BottomNav"

describe("BottomNav", () => {
  it("renders the four primary destinations plus a More trigger, in a named nav", () => {
    render(<BottomNav />)
    const nav = screen.getByRole("navigation", { name: "Primary" })
    for (const name of ["Library", "Catalog", "For You", "AI Chat"]) {
      expect(screen.getByRole("link", { name })).toBeInTheDocument()
    }
    expect(screen.getByRole("button", { name: "More" })).toBeInTheDocument()
    expect(nav.querySelectorAll("a").length).toBe(4)
  })

  it("More opens a menu with the remaining destinations", () => {
    render(<BottomNav />)
    expect(screen.queryByRole("menu")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "More" }))
    const menu = screen.getByRole("menu", { name: "More" })
    for (const name of ["Wishlist", "Insights", "Stats"]) {
      expect(screen.getByRole("menuitem", { name })).toBeInTheDocument()
    }
    expect(menu.querySelectorAll("a").length).toBe(3)
  })

  it("closes the More menu on Escape", () => {
    render(<BottomNav />)
    fireEvent.click(screen.getByRole("button", { name: "More" }))
    expect(screen.getByRole("menu")).toBeInTheDocument()
    fireEvent.keyDown(document, { key: "Escape" })
    expect(screen.queryByRole("menu")).toBeNull()
  })

  it("closes the More menu on an outside click", () => {
    render(
      <div>
        <div data-testid="outside">x</div>
        <BottomNav />
      </div>
    )
    fireEvent.click(screen.getByRole("button", { name: "More" }))
    expect(screen.getByRole("menu")).toBeInTheDocument()
    fireEvent.pointerDown(screen.getByTestId("outside"))
    expect(screen.queryByRole("menu")).toBeNull()
  })
})
