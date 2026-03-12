/**
 * Unit tests for components/SimpleMarkdown.tsx
 *
 * Covers:
 * - Rendering plain paragraphs
 * - Bold (**text**) and italic (*text*) inline formatting
 * - Numbered list items
 * - Bullet list items (- and •)
 * - Blank line handling
 * - Multiple paragraphs
 * - Mixed content
 */
import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { SimpleMarkdown } from "@/components/SimpleMarkdown"

describe("SimpleMarkdown", () => {
  it("renders plain text as a paragraph", () => {
    render(<SimpleMarkdown text="This is plain text." />)
    expect(screen.getByText("This is plain text.")).toBeInTheDocument()
  })

  it("renders bold text with strong element", () => {
    render(<SimpleMarkdown text="This is **bold** text." />)
    const strong = document.querySelector("strong")
    expect(strong).toBeInTheDocument()
    expect(strong?.textContent).toBe("bold")
  })

  it("renders italic text with em element", () => {
    render(<SimpleMarkdown text="This is *italic* text." />)
    const em = document.querySelector("em")
    expect(em).toBeInTheDocument()
    expect(em?.textContent).toBe("italic")
  })

  it("renders numbered list items", () => {
    render(<SimpleMarkdown text={"1. First item\n2. Second item"} />)
    expect(screen.getByText(/First item/)).toBeInTheDocument()
    expect(screen.getByText(/Second item/)).toBeInTheDocument()
  })

  it("renders bullet list items with dash", () => {
    render(<SimpleMarkdown text={"- Bullet one\n- Bullet two"} />)
    expect(screen.getByText(/Bullet one/)).toBeInTheDocument()
    expect(screen.getByText(/Bullet two/)).toBeInTheDocument()
  })

  it("renders bullet list items with dot", () => {
    render(<SimpleMarkdown text={"• Dot bullet"} />)
    expect(screen.getByText(/Dot bullet/)).toBeInTheDocument()
  })

  it("skips blank lines without rendering empty elements", () => {
    const { container } = render(<SimpleMarkdown text={"Line one\n\nLine two"} />)
    const paragraphs = container.querySelectorAll("p")
    expect(paragraphs).toHaveLength(2)
  })

  it("renders multiple paragraphs", () => {
    render(<SimpleMarkdown text={"First paragraph.\nSecond paragraph."} />)
    expect(screen.getByText("First paragraph.")).toBeInTheDocument()
    expect(screen.getByText("Second paragraph.")).toBeInTheDocument()
  })

  it("handles bold within a list item", () => {
    render(<SimpleMarkdown text={"- This is **important** advice."} />)
    const strong = document.querySelector("strong")
    expect(strong?.textContent).toBe("important")
  })

  it("applies custom className to wrapper", () => {
    const { container } = render(<SimpleMarkdown text="Hello" className="test-class" />)
    const wrapper = container.firstChild as HTMLElement
    expect(wrapper.classList.contains("test-class")).toBe(true)
  })

  it("renders empty string without crashing", () => {
    const { container } = render(<SimpleMarkdown text="" />)
    expect(container.firstChild).toBeInTheDocument()
  })

  it("handles numbered list with parenthesis separator", () => {
    render(<SimpleMarkdown text="1) First\n2) Second" />)
    expect(screen.getByText(/First/)).toBeInTheDocument()
    expect(screen.getByText(/Second/)).toBeInTheDocument()
  })
})
