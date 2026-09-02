import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { PageSkeleton } from "@/components/ui/page-skeleton"

describe("PageSkeleton", () => {
  it("announces loading and hides the shapes from assistive tech", () => {
    render(<PageSkeleton />)
    const status = screen.getByRole("status")
    expect(status).toHaveAttribute("aria-busy", "true")
    expect(screen.getByText("Loading…")).toHaveClass("sr-only")
    expect(status.querySelector("[aria-hidden='true']")).not.toBeNull()
  })

  it.each(["grid", "list", "stats", "panel", "workspace"] as const)("renders the %s variant", (variant) => {
    const { container } = render(<PageSkeleton variant={variant} />)
    expect(container.querySelectorAll(".skeleton-shimmer").length).toBeGreaterThan(0)
  })

  it("grid uses portrait covers so the real grid doesn't reflow", () => {
    const { container } = render(<PageSkeleton variant="grid" header={false} />)
    expect(container.querySelectorAll(".aspect-3\\/4").length).toBe(10)
    expect(container.querySelector(".h-8.w-48")).toBeNull()
  })
})
