import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { Library, BarChart3 } from "lucide-react"
import { PageHeader } from "@/components/layout/PageHeader"

describe("PageHeader", () => {
  it("renders the one h1 recipe with a gradient title", () => {
    render(<PageHeader title="Library" icon={Library} subtitle="297 games" />)
    const h1 = screen.getByRole("heading", { level: 1, name: "Library" })
    expect(h1).toHaveClass("font-orbitron", "text-2xl", "font-bold")
    expect(h1.querySelector("span")).toHaveClass("gaming-gradient")
    expect(h1.querySelector("svg")).toHaveClass("h-6", "w-6", "text-purple-400")
    expect(screen.getByText("297 games")).toHaveClass("text-sm", "text-text-muted")
  })

  it("puts actions in a slot that stacks under the title on small screens", () => {
    render(<PageHeader title="Stats" icon={BarChart3} actions={<button>Refresh</button>} />)
    const btn = screen.getByRole("button", { name: "Refresh" })
    expect(btn.parentElement).toHaveClass("flex", "flex-wrap")
    expect(btn.parentElement?.parentElement).toHaveClass("flex-col", "sm:flex-row")
  })
})
