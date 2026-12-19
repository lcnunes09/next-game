import { describe, it, expect, vi } from "vitest"
import { render, screen, fireEvent } from "@testing-library/react"
import { Slider } from "@/components/ui/slider"

describe("Slider", () => {
  it("is a range input with the caller's accessible name and value", () => {
    render(<Slider aria-label="Balance" value={40} onChange={() => {}} />)
    const slider = screen.getByRole("slider", { name: "Balance" })
    expect(slider).toHaveValue("40")
    expect(slider).toHaveAttribute("type", "range")
  })

  it("defaults to a 0-100 range in steps of 5", () => {
    render(<Slider aria-label="Balance" value={0} onChange={() => {}} />)
    const slider = screen.getByRole("slider")
    expect(slider).toHaveAttribute("min", "0")
    expect(slider).toHaveAttribute("max", "100")
    expect(slider).toHaveAttribute("step", "5")
  })

  it("reports changes and respects disabled", () => {
    const onChange = vi.fn()
    const { rerender } = render(<Slider aria-label="Balance" value={10} onChange={onChange} />)
    fireEvent.change(screen.getByRole("slider"), { target: { value: "55" } })
    expect(onChange).toHaveBeenCalledOnce()

    rerender(<Slider aria-label="Balance" value={10} onChange={onChange} disabled />)
    expect(screen.getByRole("slider")).toBeDisabled()
  })

  it("is a 24px row on any pointer and 44px on touch, with the 8px track drawn inside it", () => {
    render(<Slider aria-label="Balance" value={10} onChange={() => {}} />)
    const cls = screen.getByRole("slider").className
    expect(cls).toContain("h-6")
    expect(cls).toContain("pointer-coarse:h-11")
    expect(cls).toContain("[&::-webkit-slider-runnable-track]:h-2")
    expect(cls).toContain("[&::-moz-range-track]:h-2")
  })

  it("tints the thumb by accent", () => {
    const { rerender } = render(<Slider aria-label="x" value={1} onChange={() => {}} />)
    expect(screen.getByRole("slider").className).toContain("[&::-webkit-slider-thumb]:bg-purple-500")
    rerender(<Slider aria-label="x" value={1} onChange={() => {}} accent="teal" />)
    expect(screen.getByRole("slider").className).toContain("[&::-webkit-slider-thumb]:bg-teal-500")
  })
})
