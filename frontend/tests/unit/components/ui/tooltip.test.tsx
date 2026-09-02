import { describe, it, expect, vi, beforeAll } from "vitest"
import { render, screen } from "@testing-library/react"

vi.unmock("@/components/ui/tooltip")
const { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } = await import("@/components/ui/tooltip")

beforeAll(() => {
  // Radix positions the content with ResizeObserver, which jsdom lacks.
  class RO {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  vi.stubGlobal("ResizeObserver", RO)
})

describe("Tooltip", () => {
  it("renders content only while open, in the shared popover style", () => {
    const { rerender } = render(
      <TooltipProvider>
        <Tooltip open={false}>
          <TooltipTrigger>Hover me</TooltipTrigger>
          <TooltipContent>Hello there</TooltipContent>
        </Tooltip>
      </TooltipProvider>
    )
    expect(screen.queryByText("Hello there")).toBeNull()

    rerender(
      <TooltipProvider>
        <Tooltip open>
          <TooltipTrigger>Hover me</TooltipTrigger>
          <TooltipContent>Hello there</TooltipContent>
        </Tooltip>
      </TooltipProvider>
    )
    const content = screen.getAllByText("Hello there")[0]
    expect(content.closest("[data-state]")).toHaveClass("bg-bg-elevated", "border-bg-border", "text-xs")
  })
})
