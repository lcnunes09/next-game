import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { Input } from "@/components/ui/input"

describe("Input", () => {
  it("is a 44px touch target below md", () => {
    render(<Input aria-label="Search" />)
    expect(screen.getByRole("textbox", { name: "Search" })).toHaveClass("h-9", "max-md:min-h-11")
  })

  it("passes caller classes through", () => {
    render(<Input aria-label="Search" className="pl-9" />)
    expect(screen.getByRole("textbox")).toHaveClass("pl-9")
  })
})
