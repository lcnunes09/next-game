/**
 * ProgressRow — the one labeled bar row shared by Stats, Feedback History
 * and Patterns. The value must always be readable as text, never only as a
 * bar length.
 */
import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { ProgressRow } from "@/components/ui/progress-row"

describe("ProgressRow", () => {
  it("renders the label, an accessible bar sized to value/max, and the formatted value as text", () => {
    render(<ProgressRow label="Adventure" value={25} max={100} formatted="25 games" />)
    expect(screen.getByText("Adventure")).toHaveAttribute("title", "Adventure")
    expect(screen.getByRole("progressbar", { name: "Adventure" })).toHaveAttribute("aria-valuenow", "25")
    expect(screen.getByText("25 games")).toBeInTheDocument()
  })

  it("clamps to 100 and treats a zero max as an empty bar", () => {
    const { rerender } = render(<ProgressRow label="A" value={500} max={100} formatted="x" />)
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "100")
    rerender(<ProgressRow label="A" value={5} max={0} formatted="x" />)
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "0")
  })
})
