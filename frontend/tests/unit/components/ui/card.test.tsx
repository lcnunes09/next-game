import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { Card } from "@/components/ui/card"

describe("Card", () => {
  it("is the one card surface, padded by default", () => {
    render(<Card data-testid="c">x</Card>)
    const el = screen.getByTestId("c")
    expect(el).toHaveClass("rounded-xl", "border", "border-bg-border", "bg-bg-card", "p-4")
    expect(el.className).not.toMatch(/bg-bg-surface|rounded-2xl/)
  })

  it("padded={false} drops the padding for media cards", () => {
    render(<Card data-testid="c" padded={false}>x</Card>)
    expect(screen.getByTestId("c")).not.toHaveClass("p-4")
  })

  it("interactive adds the hover affordance", () => {
    render(<Card data-testid="c" interactive>x</Card>)
    expect(screen.getByTestId("c")).toHaveClass("hover:border-purple-600/40", "hover:shadow-card-hover")
  })

  it("merges caller classes", () => {
    render(<Card data-testid="c" className="flex gap-3">x</Card>)
    expect(screen.getByTestId("c")).toHaveClass("flex", "gap-3", "p-4")
  })

  it("has no tone by default", () => {
    render(<Card data-testid="c">x</Card>)
    expect(screen.getByTestId("c")).not.toHaveAttribute("data-tone")
  })

  it.each([
    ["success", "border-green-500/50", "from-green-500/6"],
    ["danger", "border-danger-500/55", "from-danger-950/45"],
  ] as const)("tone %s tints the border and keeps the card surface", (tone, border, tint) => {
    render(<Card data-testid="c" tone={tone}>x</Card>)
    const el = screen.getByTestId("c")
    expect(el).toHaveClass(border, tint, "bg-bg-card")
    expect(el).toHaveAttribute("data-tone", tone)
  })
})
