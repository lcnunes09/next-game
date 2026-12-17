import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { PlatformGlyph } from "@/components/PlatformGlyph"
import { platformConfig } from "@/lib/platforms"

function glyph(value: string) {
  const config = platformConfig(value)
  if (!config) throw new Error(`no config for ${value}`)
  return render(<PlatformGlyph config={config} />)
}

describe("PlatformGlyph", () => {
  it("draws the platform's logo and names it", () => {
    glyph("steam")
    const logo = screen.getByRole("img", { name: "Steam" })
    expect(logo.tagName.toLowerCase()).toBe("svg")
    expect(logo.querySelector("path")?.getAttribute("d")).toBe(platformConfig("steam")?.icon)
  })

  it("shows no text for a platform without a suffix", () => {
    const { container } = glyph("xbox")
    expect(container).toHaveTextContent("")
  })

  it("hides itself from assistive tech when the text label sits beside it", () => {
    const config = platformConfig("steam")!
    const { container } = render(<PlatformGlyph config={config} decorative />)
    expect(screen.queryByRole("img")).not.toBeInTheDocument()
    expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true")
  })

  it("adds the console suffix next to the PlayStation mark", () => {
    const { container } = glyph("ps5")
    expect(screen.getByRole("img", { name: "PS5" })).toBeInTheDocument()
    expect(container).toHaveTextContent("5")
  })
})
