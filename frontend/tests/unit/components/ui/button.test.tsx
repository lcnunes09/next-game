import { describe, it, expect, vi } from "vitest"
import { render, screen } from "@testing-library/react"

vi.unmock("@/components/ui/button")
const { Button } = await import("@/components/ui/button")

describe("Button", () => {
  it("renders a button with the primary recipe by default", () => {
    render(<Button>Save</Button>)
    const el = screen.getByRole("button", { name: "Save" })
    expect(el).toHaveClass("bg-purple-600", "h-9")
  })

  it("asChild renders the child element with button styling", () => {
    render(
      <Button asChild variant="outline">
        <a href="/library">Go</a>
      </Button>
    )
    const link = screen.getByRole("link", { name: "Go" })
    expect(link.tagName).toBe("A")
    expect(link).toHaveClass("inline-flex", "border-purple-600/50")
    expect(screen.queryByRole("button")).toBeNull()
  })

  it("has an xs size", () => {
    render(<Button size="xs">Tiny</Button>)
    expect(screen.getByRole("button")).toHaveClass("h-6", "text-xs")
  })

  it("destructive uses the danger token, not a raw palette colour", () => {
    render(<Button variant="destructive">Delete</Button>)
    const cls = screen.getByRole("button").className
    expect(cls).toMatch(/danger-600/)
    expect(cls).not.toMatch(/\bred-/)
  })

  it("carries the shared focus ring", () => {
    render(<Button>Focus</Button>)
    expect(screen.getByRole("button")).toHaveClass("focus-visible:ring-purple-500")
  })
})
