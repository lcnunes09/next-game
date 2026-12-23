import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { AnswerBadge } from "@/components/chat/AnswerBadge"

describe("AnswerBadge", () => {
  it("shows nothing for an answer as the model wrote it", () => {
    const { container } = render(<AnswerBadge source="model" dropped={0} />)
    expect(container).toBeEmptyDOMElement()
  })

  it("shows nothing when the source is unknown (an older saved answer)", () => {
    const { container } = render(<AnswerBadge source={undefined} dropped={0} />)
    expect(container).toBeEmptyDOMElement()
  })

  it("says how many sentences were removed from a checked answer", () => {
    render(<AnswerBadge source="model_checked" dropped={2} />)
    expect(screen.getByText(/Checked against your library/)).toBeInTheDocument()
    expect(screen.getByText(/2 sentences were removed/)).toBeInTheDocument()
  })

  it("uses the singular for one sentence", () => {
    render(<AnswerBadge source="model_checked" dropped={1} />)
    expect(screen.getByText(/1 sentence was removed/)).toBeInTheDocument()
  })

  it("says a facts-only answer is the plain library facts", () => {
    render(<AnswerBadge source="facts_only" dropped={3} />)
    expect(screen.getByText(/From your library data only/)).toBeInTheDocument()
  })

  it("does not call an unreliable answer the plain facts", () => {
    render(<AnswerBadge source="unreliable" dropped={1} />)
    expect(screen.getByText(/no answer is shown/)).toBeInTheDocument()
    expect(screen.queryByText(/plain facts/)).toBeNull()
  })

  it("carries its meaning in words, not only an icon or a colour", () => {
    render(<AnswerBadge source="facts_only" dropped={1} />)
    expect(screen.getByRole("note")).toHaveTextContent(/library data only/)
  })
})
