import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { Progress } from "@/components/ui/progress"

describe("Progress", () => {
  it("exposes the value to assistive tech", () => {
    render(<Progress value={42} aria-label="Taste fit" />)
    const bar = screen.getByRole("progressbar", { name: "Taste fit" })
    expect(bar).toHaveAttribute("aria-valuenow", "42")
    expect(bar).toHaveAttribute("aria-valuemax", "100")
  })

  it("clamps out-of-range values", () => {
    render(<Progress value={140} aria-label="x" />)
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "100")
  })

  it.each([
    ["sm", "h-1"],
    ["md", "h-1.5"],
    ["lg", "h-2"],
  ] as const)("size %s is %s", (size, cls) => {
    render(<Progress value={10} size={size} aria-label="x" />)
    expect(screen.getByRole("progressbar")).toHaveClass(cls)
  })

  it("defaults to md", () => {
    render(<Progress value={10} aria-label="x" />)
    expect(screen.getByRole("progressbar")).toHaveClass("h-1.5")
  })

  it.each([
    ["purple", "bg-purple-500"],
    ["success", "bg-green-500"],
    ["warning", "bg-warning-500"],
    ["info", "bg-info-500"],
    ["danger", "bg-danger-500"],
    ["catalog", "bg-catalog-500"],
  ] as const)("color %s paints the indicator %s", (color, cls) => {
    const { container } = render(<Progress value={50} color={color} aria-label="x" />)
    expect(container.querySelector(`.${cls.replace("/", "\\/")}`)).not.toBeNull()
  })
})
