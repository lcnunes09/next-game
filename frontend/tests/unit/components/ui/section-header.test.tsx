import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { Trophy } from "lucide-react"
import { SectionHeader } from "@/components/ui/section-header"

describe("SectionHeader", () => {
  it("renders an h2 in the section recipe with an icon and an action slot", () => {
    render(<SectionHeader icon={Trophy} title="Top played" action={<a href="/stats">All</a>} />)
    const h2 = screen.getByRole("heading", { level: 2, name: "Top played" })
    expect(h2).toHaveClass("font-orbitron", "uppercase", "tracking-widest")
    expect(h2.parentElement?.querySelector("svg")).toHaveClass("text-purple-400")
    expect(screen.getByRole("link", { name: "All" })).toBeInTheDocument()
  })

  it("renders without an icon", () => {
    const { container } = render(<SectionHeader title="Plain" />)
    expect(container.querySelector("svg")).toBeNull()
  })

  it("puts titleId on the heading", () => {
    render(<SectionHeader title="Library sources" titleId="sources-heading" />)
    expect(screen.getByRole("heading", { name: "Library sources" })).toHaveAttribute("id", "sources-heading")
  })
})
