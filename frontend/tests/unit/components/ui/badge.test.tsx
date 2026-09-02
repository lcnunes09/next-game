import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { Badge } from "@/components/ui/badge"

describe("Badge", () => {
  it("md is the rounded-full text-xs pill the e2e suite locates status badges by", () => {
    render(<Badge variant="playing">Playing</Badge>)
    const el = screen.getByText("Playing")
    expect(el.tagName).toBe("SPAN")
    expect(el).toHaveClass("inline-flex", "items-center", "rounded-full", "border", "text-xs")
  })

  it("sm is a rounded-md text-2xs chip, never rounded-full", () => {
    render(<Badge size="sm" variant="secondary">Steam</Badge>)
    const el = screen.getByText("Steam")
    expect(el).toHaveClass("rounded-md", "text-2xs")
    expect(el).not.toHaveClass("rounded-full")
  })

  it("paused is warning-toned; yellow no longer exists", () => {
    render(<Badge variant="paused">Paused</Badge>)
    const el = screen.getByText("Paused")
    expect(el.className).toMatch(/warning-500/)
    expect(el.className).not.toMatch(/yellow|amber/)
  })

  it("abandoned is danger-toned and catalog is catalog-toned", () => {
    render(
      <>
        <Badge variant="abandoned">Abandoned</Badge>
        <Badge variant="catalog">Catalog</Badge>
      </>
    )
    expect(screen.getByText("Abandoned").className).toMatch(/danger-600/)
    expect(screen.getByText("Catalog").className).toMatch(/catalog-500/)
  })

  it("variant none leaves colour to the caller", () => {
    render(<Badge variant="none" className="bg-steam-base text-white">PC</Badge>)
    const el = screen.getByText("PC")
    expect(el).toHaveClass("bg-steam-base", "text-white", "border")
    expect(el.className).not.toMatch(/purple/)
  })
})
