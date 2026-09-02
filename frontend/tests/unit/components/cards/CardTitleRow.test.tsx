import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { CardTitleRow } from "@/components/cards/CardTitleRow"

describe("CardTitleRow", () => {
  it("renders the name as a titled, truncating heading", () => {
    render(<CardTitleRow name="A Very Long Game Title That Should Truncate" />)
    const h3 = screen.getByRole("heading", { level: 3 })
    expect(h3).toHaveTextContent("A Very Long Game Title That Should Truncate")
    expect(h3).toHaveAttribute("title", "A Very Long Game Title That Should Truncate")
    expect(h3).toHaveClass("truncate")
    expect(h3.parentElement).toHaveClass("min-w-0", "flex-1")
  })

  it("renders the developer and an extra subtitle line when given", () => {
    render(<CardTitleRow name="Hades II" developer="Supergiant Games" subtitle={<p>Released 3 days ago</p>} />)
    expect(screen.getByText("Supergiant Games")).toBeInTheDocument()
    expect(screen.getByText("Released 3 days ago")).toBeInTheDocument()
  })

  it("omits the developer line when there is none", () => {
    render(<CardTitleRow name="x" />)
    expect(screen.queryByText(/Games$/)).not.toBeInTheDocument()
  })

  it("renders badges on the right, capped to 55% width", () => {
    render(<CardTitleRow name="x" badges={<span>Steam</span>} />)
    const badge = screen.getByText("Steam")
    expect(badge.parentElement).toHaveClass("max-w-[55%]", "justify-end")
  })

  it("renders no badge slot when none is given", () => {
    const { container } = render(<CardTitleRow name="x" />)
    expect(container.querySelector(".max-w-\\[55\\%\\]")).toBeNull()
  })
})
