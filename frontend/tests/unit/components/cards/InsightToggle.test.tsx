import { describe, it, expect, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { InsightToggle } from "@/components/cards/InsightToggle"

describe("InsightToggle", () => {
  it("shows the collapsed label and no panel when closed", () => {
    render(
      <InsightToggle
        expanded={false}
        onToggle={vi.fn()}
        loading={false}
        loadingLabel="Loading…"
        explanation=""
        onRegenerate={vi.fn()}
        collapsedLabel="Why you'd like this"
      />
    )
    expect(screen.getByText("Why you'd like this")).toBeInTheDocument()
    expect(screen.queryByText("Regenerate")).not.toBeInTheDocument()
  })

  it("calls onToggle when the header is clicked", async () => {
    const onToggle = vi.fn()
    render(
      <InsightToggle
        expanded={false}
        onToggle={onToggle}
        loading={false}
        loadingLabel="Loading…"
        explanation=""
        onRegenerate={vi.fn()}
        collapsedLabel="Why you'd like this"
      />
    )
    await userEvent.click(screen.getByText("Why you'd like this"))
    expect(onToggle).toHaveBeenCalled()
  })

  it("shows a loading state instead of the explanation while loading", () => {
    render(
      <InsightToggle
        expanded
        onToggle={vi.fn()}
        loading
        loadingLabel="Generating personalised insight…"
        explanation=""
        onRegenerate={vi.fn()}
        collapsedLabel="Why you'd like this"
      />
    )
    expect(screen.getByText("Generating personalised insight…")).toBeInTheDocument()
    expect(screen.queryByText("Regenerate")).not.toBeInTheDocument()
  })

  it("renders the explanation, a Regenerate action, and an expanded label once loaded", async () => {
    const onRegenerate = vi.fn()
    render(
      <InsightToggle
        expanded
        onToggle={vi.fn()}
        loading={false}
        loadingLabel="Loading…"
        explanation="It matches your taste for roguelikes."
        onRegenerate={onRegenerate}
        collapsedLabel="Why you'd like this"
        expandedLabel="Hide AI insight"
      />
    )
    expect(screen.getByText(/matches your taste/)).toBeInTheDocument()
    expect(screen.getByText("Hide AI insight")).toBeInTheDocument()
    await userEvent.click(screen.getByText("Regenerate"))
    expect(onRegenerate).toHaveBeenCalled()
  })

  it("renders an extra action next to Regenerate when given", () => {
    render(
      <InsightToggle
        expanded
        onToggle={vi.fn()}
        loading={false}
        loadingLabel="Loading…"
        explanation="text"
        onRegenerate={vi.fn()}
        collapsedLabel="Why you'd like this"
        extraAction={<button>More Details</button>}
      />
    )
    expect(screen.getByRole("button", { name: "More Details" })).toBeInTheDocument()
  })
})
