import { describe, it, expect, vi } from "vitest"
import { render, screen, fireEvent } from "@testing-library/react"
import { SegmentedControl, segmentedPanelId } from "@/components/ui/segmented-control"
import { ACCENT_ACTIVE } from "@/lib/theme"

const items = [
  { value: "all", label: "All", count: 12 },
  { value: "backlog", label: "Backlog" },
  { value: "playing", label: "Playing", activeClass: "bg-green-500/15 text-green-400 border-green-500/25" },
  { value: "off", label: "Off", disabled: true },
]

describe("SegmentedControl", () => {
  it.each(["md", "sm"] as const)("every %s segment is a 44px touch target below md", (size) => {
    render(<SegmentedControl items={items} value="all" label="Lanes" size={size} />)
    for (const tab of screen.getAllByRole("tab")) {
      expect(tab).toHaveClass("max-md:min-h-11")
    }
  })

  describe("tabs", () => {
    it("renders a tablist with one selected, focusable tab", () => {
      render(<SegmentedControl items={items} value="backlog" label="Lanes" id="lanes" />)
      expect(screen.getByRole("tablist", { name: "Lanes" })).toBeInTheDocument()
      const tabs = screen.getAllByRole("tab")
      expect(tabs).toHaveLength(4)
      const active = screen.getByRole("tab", { name: "Backlog" })
      expect(active).toHaveAttribute("aria-selected", "true")
      expect(active).toHaveAttribute("tabindex", "0")
      expect(active).toHaveAttribute("aria-controls", segmentedPanelId("lanes", "backlog"))
      expect(screen.getByRole("tab", { name: /All/ })).toHaveAttribute("tabindex", "-1")
    })

    it("moves selection with arrow keys, Home and End, skipping disabled items", () => {
      const onChange = vi.fn()
      render(<SegmentedControl items={items} value="backlog" label="Lanes" onChange={onChange} />)
      const backlog = screen.getByRole("tab", { name: "Backlog" })
      fireEvent.keyDown(backlog, { key: "ArrowRight" })
      expect(onChange).toHaveBeenLastCalledWith("playing")
      expect(screen.getByRole("tab", { name: "Playing" })).toHaveFocus()
      // From Playing, ArrowRight wraps past the disabled item back to All.
      fireEvent.keyDown(screen.getByRole("tab", { name: "Playing" }), { key: "ArrowRight" })
      expect(onChange).toHaveBeenLastCalledWith("all")
      fireEvent.keyDown(backlog, { key: "Home" })
      expect(onChange).toHaveBeenLastCalledWith("all")
      fireEvent.keyDown(backlog, { key: "End" })
      expect(onChange).toHaveBeenLastCalledWith("playing")
      fireEvent.keyDown(backlog, { key: "ArrowLeft" })
      expect(onChange).toHaveBeenLastCalledWith("all")
    })

    it("selects on click", () => {
      const onChange = vi.fn()
      render(<SegmentedControl items={items} value="all" label="Lanes" onChange={onChange} />)
      fireEvent.click(screen.getByRole("tab", { name: "Backlog" }))
      expect(onChange).toHaveBeenCalledWith("backlog")
    })
  })

  describe("filter", () => {
    it("renders pressed buttons inside a named group", () => {
      render(<SegmentedControl semantics="filter" items={items} value="all" label="Status filter" />)
      expect(screen.getByRole("group", { name: "Status filter" })).toBeInTheDocument()
      expect(screen.getByRole("button", { name: /All/ })).toHaveAttribute("aria-pressed", "true")
      expect(screen.getByRole("button", { name: "Backlog" })).toHaveAttribute("aria-pressed", "false")
      expect(screen.getByRole("button", { name: "Off" })).toBeDisabled()
      expect(screen.queryByRole("tab")).toBeNull()
    })
  })

  describe("links", () => {
    it("renders navigation links with aria-current on the active route", () => {
      const linkItems = [
        { value: "/library", label: "Library", href: "/library" },
        { value: "/catalog", label: "Catalog", href: "/catalog" },
      ]
      render(<SegmentedControl semantics="links" items={linkItems} value="/catalog" label="Primary" />)
      expect(screen.getByRole("navigation", { name: "Primary" })).toBeInTheDocument()
      expect(screen.getByRole("link", { name: "Catalog" })).toHaveAttribute("aria-current", "page")
      expect(screen.getByRole("link", { name: "Library" })).not.toHaveAttribute("aria-current")
      expect(screen.getByRole("link", { name: "Library" })).toHaveAttribute("href", "/library")
    })
  })

  describe("styling", () => {
    it("uses the shared accent recipe for the active item and a per-item override when given", () => {
      const { rerender } = render(<SegmentedControl items={items} value="all" label="x" />)
      const all = screen.getByRole("tab", { name: /All/ })
      for (const cls of ACCENT_ACTIVE.split(" ")) expect(all).toHaveClass(cls)
      rerender(<SegmentedControl items={items} value="playing" label="x" />)
      const playing = screen.getByRole("tab", { name: "Playing" })
      expect(playing).toHaveClass("text-green-400")
      expect(playing).not.toHaveClass("text-purple-300")
    })

    it("sizes and contains the track", () => {
      const { rerender } = render(<SegmentedControl items={items} value="all" label="x" />)
      expect(screen.getByRole("tab", { name: "Backlog" })).toHaveClass("px-4", "py-2", "text-sm")
      expect(screen.getByRole("tablist")).toHaveClass("overflow-x-auto", "no-scrollbar", "bg-bg-surface", "p-1")
      rerender(<SegmentedControl items={items} value="all" label="x" size="sm" variant="bare" />)
      expect(screen.getByRole("tab", { name: "Backlog" })).toHaveClass("px-3", "py-1.5", "text-xs")
      expect(screen.getByRole("tablist")).not.toHaveClass("bg-bg-surface")
    })

    it("renders counts next to the label", () => {
      render(<SegmentedControl items={items} value="all" label="x" />)
      expect(screen.getByRole("tab", { name: /All/ })).toHaveTextContent("12")
    })
  })
})
