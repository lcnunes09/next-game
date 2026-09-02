import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { CoverThumb } from "@/components/cards/CoverThumb"

describe("CoverThumb", () => {
  it("renders the cover image with the given alt text", () => {
    render(<CoverThumb src="https://example.com/cover.jpg" alt="Hollow Knight" />)
    expect(screen.getByAltText("Hollow Knight")).toBeInTheDocument()
  })

  it("falls back to a placeholder when there's no image", () => {
    render(<CoverThumb src={null} alt="Hollow Knight" />)
    expect(screen.queryByAltText("Hollow Knight")).not.toBeInTheDocument()
    expect(screen.getByText("🎮")).toBeInTheDocument()
  })

  it("shows a numbered rank badge only when given one", () => {
    const { rerender } = render(<CoverThumb src={null} alt="x" rank={2} />)
    expect(screen.getByText("2")).toBeInTheDocument()
    rerender(<CoverThumb src={null} alt="x" />)
    expect(screen.queryByText("2")).not.toBeInTheDocument()
  })
})
