import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { wrapUpFixture } from "../../fixtures/wrapUp"

const getWrapUp = vi.fn()
vi.mock("@/lib/api", () => ({ getWrapUp: (...args: unknown[]) => getWrapUp(...args) }))

const WrapUpPage = (await import("@/app/(app)/wrap-up/page")).default

describe("WrapUpPage", () => {
  beforeEach(() => {
    getWrapUp.mockReset()
    getWrapUp.mockResolvedValue(wrapUpFixture())
  })

  it("shows all twelve cards on one page", async () => {
    render(<WrapUpPage />)
    expect(await screen.findAllByRole("article")).toHaveLength(12)
  })

  it("asks for all four platforms by default", async () => {
    render(<WrapUpPage />)
    await screen.findAllByRole("article")
    expect(getWrapUp).toHaveBeenCalledWith(new Date().getFullYear(), ["playstation", "xbox", "steam", "nintendo"])
  })

  it("refetches when a platform is switched off, and keeps at least one on", async () => {
    const user = userEvent.setup()
    render(<WrapUpPage />)
    await screen.findAllByRole("article")
    await user.click(screen.getByRole("button", { name: "Xbox" }))
    await waitFor(() => expect(getWrapUp).toHaveBeenLastCalledWith(expect.any(Number), ["playstation", "steam", "nintendo"]))
    for (const name of ["PlayStation", "Steam"]) await user.click(screen.getByRole("button", { name }))
    await user.click(screen.getByRole("button", { name: "Nintendo" }))
    expect(screen.getByRole("button", { name: "Nintendo", pressed: true })).toBeInTheDocument()
  })

  it("keeps the year picker at the 44 px phone touch size", async () => {
    render(<WrapUpPage />)
    await screen.findAllByRole("article")
    expect(screen.getByRole("combobox", { name: "Year" }).className).toContain("max-md:min-h-11")
  })

  it("lets the cards shrink so a wide calendar cannot widen the phone page", async () => {
    render(<WrapUpPage />)
    for (const card of await screen.findAllByRole("article")) {
      expect(card.className).toContain("min-w-0")
    }
  })

  it("switches to the story view", async () => {
    const user = userEvent.setup()
    render(<WrapUpPage />)
    await screen.findAllByRole("article")
    await user.click(screen.getByRole("button", { name: "Stories" }))
    expect(screen.getAllByRole("article")).toHaveLength(1)
  })

  it("says so plainly when the year has no activity", async () => {
    getWrapUp.mockResolvedValue(wrapUpFixture({ has_activity: false }))
    render(<WrapUpPage />)
    expect(await screen.findByText("A quiet year, so far.")).toBeInTheDocument()
    expect(screen.queryByRole("article")).not.toBeInTheDocument()
  })

  it("reports a load failure", async () => {
    getWrapUp.mockRejectedValue(new Error("boom"))
    render(<WrapUpPage />)
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be loaded")
  })

  it("hides the old cards while a new request is open", async () => {
    const user = userEvent.setup()
    render(<WrapUpPage />)
    await screen.findAllByRole("article")
    getWrapUp.mockReturnValue(new Promise(() => {}))
    await user.click(screen.getByRole("button", { name: "Xbox" }))
    expect(screen.queryByRole("article")).not.toBeInTheDocument()
    expect(document.querySelector("[aria-busy=true]")).not.toBeNull()
  })
})
