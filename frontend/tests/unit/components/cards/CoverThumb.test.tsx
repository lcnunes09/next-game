import { describe, it, expect } from "vitest"
import { render, screen, fireEvent } from "@testing-library/react"
import { CoverThumb } from "@/components/cards/CoverThumb"

describe("CoverThumb", () => {
  it("renders the first candidate with the given alt text", () => {
    render(<CoverThumb srcs={["https://example.com/cover.jpg"]} alt="Hollow Knight" />)
    const img = screen.getByAltText("Hollow Knight")
    expect(img).toBeInTheDocument()
    expect(img).toHaveAttribute("src", "https://example.com/cover.jpg")
  })

  it("falls back to a placeholder when there are no candidates", () => {
    render(<CoverThumb srcs={[null, undefined]} alt="Hollow Knight" />)
    expect(screen.queryByAltText("Hollow Knight")).not.toBeInTheDocument()
    expect(screen.getByText("🎮")).toBeInTheDocument()
  })

  it("skips null/undefined entries and renders the first real candidate", () => {
    render(<CoverThumb srcs={[null, undefined, "https://example.com/cover.jpg"]} alt="x" />)
    expect(screen.getByAltText("x")).toHaveAttribute("src", "https://example.com/cover.jpg")
  })

  it("shows a numbered rank badge only when given one", () => {
    const { rerender } = render(<CoverThumb srcs={[null]} alt="x" rank={2} />)
    expect(screen.getByText("2")).toBeInTheDocument()
    rerender(<CoverThumb srcs={[null]} alt="x" />)
    expect(screen.queryByText("2")).not.toBeInTheDocument()
  })

  it("falls through to the next candidate live when one fails to load", () => {
    // Regression test for a real, confirmed-live bug: Steam's deterministic
    // portrait-cover URL genuinely 404s for an unreleased game (the asset
    // isn't generated until closer to release) — with no live fallback,
    // this rendered a permanently broken image instead of the perfectly
    // good candidate sitting right behind it.
    render(
      <CoverThumb
        srcs={["https://example.com/steam-404.jpg", "https://example.com/igdb-cover.jpg"]}
        alt="Hollow Knight"
      />
    )
    const img = screen.getByAltText("Hollow Knight")
    expect(img).toHaveAttribute("src", "https://example.com/steam-404.jpg")

    fireEvent.error(img)

    const recovered = screen.getByAltText("Hollow Knight")
    expect(recovered).toHaveAttribute("src", "https://example.com/igdb-cover.jpg")
  })

  it("falls all the way through to the placeholder when every candidate fails", () => {
    render(<CoverThumb srcs={["https://example.com/a.jpg", "https://example.com/b.jpg"]} alt="x" />)
    fireEvent.error(screen.getByAltText("x"))
    fireEvent.error(screen.getByAltText("x"))
    expect(screen.queryByAltText("x")).not.toBeInTheDocument()
    expect(screen.getByText("🎮")).toBeInTheDocument()
  })
})
