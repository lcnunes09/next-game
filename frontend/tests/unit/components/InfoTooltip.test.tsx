import { describe, it, expect, vi, beforeAll } from "vitest"
import { render, screen, fireEvent } from "@testing-library/react"

vi.unmock("@/components/ui/tooltip")
const { InfoTooltip } = await import("@/components/InfoTooltip")

beforeAll(() => {
  class RO {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  vi.stubGlobal("ResizeObserver", RO)
})

describe("InfoTooltip", () => {
  it("is a labelled button that toggles the tooltip on click", () => {
    render(<InfoTooltip ariaLabel="About taste fit">Explains taste fit</InfoTooltip>)
    const btn = screen.getByRole("button", { name: "About taste fit" })
    expect(screen.queryByText("Explains taste fit")).toBeNull()
    fireEvent.click(btn)
    expect(screen.getAllByText("Explains taste fit").length).toBeGreaterThan(0)
    fireEvent.click(btn)
    expect(screen.queryByText("Explains taste fit")).toBeNull()
  })

  it("has a 24px hit box on any pointer and 44px on touch, without moving the icon", () => {
    render(<InfoTooltip>x</InfoTooltip>)
    const btn = screen.getByRole("button", { name: "More information" })
    expect(btn).toHaveClass("-m-1.5", "p-1.5")
    expect(btn.className).toContain("pointer-coarse:before:-inset-2.5")
  })

  it("defaults its accessible name", () => {
    render(<InfoTooltip>x</InfoTooltip>)
    expect(screen.getByRole("button", { name: "More information" })).toBeInTheDocument()
  })
})
