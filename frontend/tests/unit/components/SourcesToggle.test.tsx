import { describe, it, expect, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { SourcesToggle } from "@/components/SourcesToggle"

describe("SourcesToggle", () => {
  it("is one icon button named for the card, expanded while the card shows", () => {
    render(<SourcesToggle visible controls="card" dot={null} onToggle={vi.fn()} />)
    const button = screen.getByRole("button", { name: "Sync details" })
    expect(button).toHaveAttribute("aria-expanded", "true")
    expect(button).toHaveAttribute("aria-controls", "card")
    expect(button).toHaveTextContent("")
  })

  it("reports collapsed while the card is hidden", () => {
    render(<SourcesToggle visible={false} controls="card" dot={null} onToggle={vi.fn()} />)
    expect(screen.getByRole("button", { name: "Sync details" })).toHaveAttribute("aria-expanded", "false")
  })

  it("calls onToggle when pressed, by mouse or keyboard", async () => {
    const onToggle = vi.fn()
    render(<SourcesToggle visible controls="card" dot={null} onToggle={onToggle} />)
    await userEvent.tab()
    expect(screen.getByRole("button", { name: "Sync details" })).toHaveFocus()
    await userEvent.keyboard("{Enter}")
    await userEvent.click(screen.getByRole("button", { name: "Sync details" }))
    expect(onToggle).toHaveBeenCalledTimes(2)
  })

  it("shows no dot when nothing needs attention", () => {
    const { container } = render(<SourcesToggle visible={false} controls="card" dot={null} onToggle={vi.fn()} />)
    expect(container.querySelector("[data-dot]")).toBeNull()
  })

  it("shows a danger dot and says why, in words as well as colour", () => {
    const { container } = render(
      <SourcesToggle visible={false} controls="card" dot={{ level: "danger", reason: "1 source needs attention" }} onToggle={vi.fn()} />
    )
    expect(container.querySelector('[data-dot="danger"]')).not.toBeNull()
    expect(screen.getByText("1 source needs attention")).toBeInTheDocument()
  })

  it("explains itself in a tooltip on keyboard focus", async () => {
    render(<SourcesToggle visible={false} controls="card" dot={{ level: "danger", reason: "1 source needs attention" }} onToggle={vi.fn()} />)
    await userEvent.tab()
    expect(await screen.findByRole("tooltip")).toHaveTextContent("Show sync details · 1 source needs attention")
  })
})
