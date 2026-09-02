import { describe, it, expect } from "vitest"
import { render, screen, fireEvent } from "@testing-library/react"
import { Trophy } from "lucide-react"
import { StatCard } from "@/components/StatCard"

describe("StatCard", () => {
  it("renders label, value, footnote on the card surface", () => {
    render(<StatCard icon={Trophy} label="Perfect games" value={12} sub="of 297" />)
    expect(screen.getByText("Perfect games")).toBeInTheDocument()
    expect(screen.getByText("12")).toHaveClass("font-orbitron")
    expect(screen.getByText("of 297")).toBeInTheDocument()
    expect(screen.getByText("12").closest(".rounded-xl")).toHaveClass("bg-bg-card", "p-4")
  })

  it("shows an info tooltip button only when infoText is given", () => {
    const { rerender } = render(<StatCard icon={Trophy} label="A" value="1" />)
    expect(screen.queryByRole("button")).toBeNull()
    rerender(<StatCard icon={Trophy} label="A" value="1" infoText="Why this matters" />)
    const btn = screen.getByRole("button", { name: "Show more information" })
    expect(screen.queryByText("Why this matters")).toBeNull()
    fireEvent.click(btn)
    expect(screen.getByText("Why this matters")).toBeInTheDocument()
  })

  it.each([
    ["warning", "text-warning-400"],
    ["danger", "text-danger-400"],
    ["green", "text-green-400"],
    ["muted", "text-text-muted"],
  ] as const)("colour %s tints the icon with %s", (color, cls) => {
    const { container } = render(<StatCard icon={Trophy} label="A" value="1" color={color} />)
    expect(container.querySelector("svg")).toHaveClass(cls)
  })
})
