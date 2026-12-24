import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { render, screen, act, fireEvent } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { WrapUpStories } from "@/components/wrap-up/WrapUpStories"
import { wrapUpFixture } from "../../fixtures/wrapUp"

const cards = wrapUpFixture().cards

describe("WrapUpStories", () => {
  beforeEach(() => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("reduce"), addEventListener() {}, removeEventListener() {} }))
  })
  afterEach(() => vi.unstubAllGlobals())

  it("starts on the first card, with the timer off for reduced motion", () => {
    render(<WrapUpStories cards={cards} year={2026} />)
    expect(screen.getByRole("heading", { name: /01 · Total hours/ })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Play" })).toBeInTheDocument()
  })

  it("moves with the buttons and the arrow keys", async () => {
    const user = userEvent.setup()
    render(<WrapUpStories cards={cards} year={2026} />)
    await user.click(screen.getByRole("button", { name: "Next card" }))
    expect(screen.getByRole("heading", { name: /02 · Games played/ })).toBeInTheDocument()
    fireEvent.keyDown(window, { key: "ArrowRight" })
    expect(screen.getByRole("heading", { name: /03 · Top game/ })).toBeInTheDocument()
    fireEvent.keyDown(window, { key: "ArrowLeft" })
    expect(screen.getByRole("heading", { name: /02 · Games played/ })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Previous card" })).toBeEnabled()
  })

  it("jumps to a card from the progress bars", async () => {
    const user = userEvent.setup()
    render(<WrapUpStories cards={cards} year={2026} />)
    await user.click(screen.getByRole("button", { name: /Go to card 12 of 12/ }))
    expect(screen.getByRole("heading", { name: /12 · Player type/ })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Next card" })).toBeDisabled()
  })

  it("plays on its own when motion is allowed", () => {
    vi.useFakeTimers()
    vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
    render(<WrapUpStories cards={cards} year={2026} />)
    act(() => { vi.advanceTimersByTime(8200) })
    expect(screen.getByRole("heading", { name: /02 · Games played/ })).toBeInTheDocument()
    vi.useRealTimers()
  })

  it("ignores arrow keys typed in a form control", () => {
    render(
      <>
        <select aria-label="Year"><option>2026</option></select>
        <WrapUpStories cards={cards} year={2026} />
      </>
    )
    fireEvent.keyDown(screen.getByLabelText("Year"), { key: "ArrowRight" })
    expect(screen.getByRole("heading", { name: /01 · Total hours/ })).toBeInTheDocument()
    fireEvent.keyDown(window, { key: "ArrowRight", ctrlKey: true })
    expect(screen.getByRole("heading", { name: /01 · Total hours/ })).toBeInTheDocument()
  })

  it("is announced only while paused", () => {
    vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
    const { container, rerender } = render(<WrapUpStories cards={cards} year={2026} />)
    expect(container.querySelector("[aria-live]")).toHaveAttribute("aria-live", "off")
    fireEvent.click(screen.getByRole("button", { name: "Pause" }))
    expect(container.querySelector("[aria-live]")).toHaveAttribute("aria-live", "polite")
    rerender(<WrapUpStories cards={cards} year={2026} />)
  })
})
