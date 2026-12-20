/**
 * Unit tests for components/cards/CoverImage.tsx — the one place that
 * renders a cover image with a live fallback chain and a placeholder.
 */
import { describe, it, expect } from "vitest"
import { fireEvent, render, screen } from "@testing-library/react"
import { CoverImage } from "@/components/cards/CoverImage"

describe("CoverImage", () => {
  it("renders the first real candidate", () => {
    render(<CoverImage srcs={[null, "https://example.com/a.jpg"]} alt="Game" sizes="100px" />)
    expect(screen.getByRole("img", { name: "Game" })).toHaveAttribute("src", "https://example.com/a.jpg")
  })

  it("moves to the next candidate when the current one fails to load", () => {
    render(<CoverImage srcs={["https://example.com/a.jpg", "https://example.com/b.jpg"]} alt="Game" sizes="100px" />)
    fireEvent.error(screen.getByRole("img", { name: "Game" }))
    expect(screen.getByRole("img", { name: "Game" })).toHaveAttribute("src", "https://example.com/b.jpg")
  })

  it("shows the placeholder, not a broken image, once every candidate has failed", () => {
    render(<CoverImage srcs={["https://example.com/a.jpg"]} alt="Game" sizes="100px" />)
    fireEvent.error(screen.getByRole("img", { name: "Game" }))
    expect(screen.queryByRole("img", { name: "Game" })).not.toBeInTheDocument()
    expect(screen.getByTestId("cover-placeholder")).toBeInTheDocument()
  })

  it("shows the placeholder straight away when there is no candidate", () => {
    render(<CoverImage srcs={[null, undefined]} alt="Game" sizes="100px" />)
    expect(screen.getByText("🎮")).toBeInTheDocument()
  })

  it("puts the title in the placeholder only when asked to", () => {
    const { rerender } = render(<CoverImage srcs={[]} alt="Game" sizes="100px" />)
    expect(screen.getByTestId("cover-placeholder")).not.toHaveTextContent("Game")
    rerender(<CoverImage srcs={[]} alt="Game" sizes="100px" placeholderTitle="Game" />)
    expect(screen.getByTestId("cover-placeholder")).toHaveTextContent("Game")
  })
})
