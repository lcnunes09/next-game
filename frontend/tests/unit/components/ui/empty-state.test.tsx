import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { Ghost } from "lucide-react"
import { EmptyState } from "@/components/ui/empty-state"

describe("EmptyState", () => {
  it("renders icon, title, description, and action inside a card", () => {
    render(
      <EmptyState
        icon={Ghost}
        title="Nothing here"
        description="Sync your library to get started."
        action={<button>Sync now</button>}
      />
    )
    const title = screen.getByRole("heading", { level: 3, name: "Nothing here" })
    expect(title).toHaveClass("font-orbitron")
    expect(screen.getByText("Sync your library to get started.")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Sync now" })).toBeInTheDocument()
    const card = title.closest(".rounded-xl")
    expect(card).toHaveClass("bg-bg-card", "py-12", "text-center")
    expect(card?.querySelector("svg")).toHaveClass("h-10", "w-10")
  })

  it("works with just a title", () => {
    render(<EmptyState title="Empty" />)
    expect(screen.getByRole("heading", { name: "Empty" })).toBeInTheDocument()
    expect(screen.queryByRole("button")).toBeNull()
  })
})
