import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { wrapUpFixture } from "../../fixtures/wrapUp"

const getCurrentUser = vi.fn()
vi.mock("@/lib/api", () => ({ getCurrentUser: (...a: unknown[]) => getCurrentUser(...a) }))
const saveExport = vi.fn()
vi.mock("@/lib/wrapUpExport", async (orig) => ({ ...(await orig<typeof import("@/lib/wrapUpExport")>()), saveExport: (...a: unknown[]) => saveExport(...a) }))

const { WrapUpExport } = await import("@/components/wrap-up/WrapUpExport")

describe("WrapUpExport", () => {
  beforeEach(() => {
    getCurrentUser.mockReset().mockResolvedValue({ display_name: "Sam" })
    saveExport.mockReset().mockResolvedValue(undefined)
  })

  it("offers both sizes and keeps the name off by default", () => {
    render(<WrapUpExport data={wrapUpFixture()} />)
    expect(screen.getByRole("button", { name: "Save story image" })).toBeEnabled()
    expect(screen.getByRole("button", { name: "Save poster image" })).toBeEnabled()
    expect(screen.getByRole("checkbox", { name: /show my name/i })).not.toBeChecked()
  })

  it("exports without a name and without asking for the account", async () => {
    const user = userEvent.setup()
    render(<WrapUpExport data={wrapUpFixture()} />)
    await user.click(screen.getByRole("button", { name: "Save story image" }))
    await waitFor(() => expect(saveExport).toHaveBeenCalled())
    expect(saveExport.mock.calls[0][0]).toMatchObject({ kind: "story", playerName: null })
    expect(getCurrentUser).not.toHaveBeenCalled()
  })

  it("includes the name once the switch is on", async () => {
    const user = userEvent.setup()
    render(<WrapUpExport data={wrapUpFixture()} />)
    await user.click(screen.getByRole("checkbox", { name: /show my name/i }))
    await user.click(screen.getByRole("button", { name: "Save poster image" }))
    await waitFor(() => expect(saveExport).toHaveBeenCalled())
    expect(saveExport.mock.calls[0][0]).toMatchObject({ kind: "poster", playerName: "Sam" })
    expect(screen.getByRole("status")).toHaveTextContent("Saved on this device")
    expect(screen.getByRole("region", { name: "Save as an image" })).toHaveAttribute("aria-busy", "false")
  })

  it("keeps an empty status region in place before any save, and shows busy text while saving", async () => {
    let finish: () => void = () => {}
    saveExport.mockReturnValue(new Promise<void>((r) => { finish = r }))
    const user = userEvent.setup()
    render(<WrapUpExport data={wrapUpFixture()} />)
    expect(screen.getByRole("status")).toBeEmptyDOMElement()
    await user.click(screen.getByRole("button", { name: "Save story image" }))
    expect(screen.getByRole("status")).toHaveTextContent("Saving")
    expect(screen.getByRole("region", { name: "Save as an image" })).toHaveAttribute("aria-busy", "true")
    finish()
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Saved on this device"))
  })

  it("says the image sizes in text", () => {
    render(<WrapUpExport data={wrapUpFixture()} />)
    expect(screen.getByText(/1080 × 1920/)).toBeInTheDocument()
    expect(screen.getByText(/1080 × 1350/)).toBeInTheDocument()
  })

  it("exports without a name when none is stored", async () => {
    getCurrentUser.mockResolvedValue({ display_name: null })
    const user = userEvent.setup()
    render(<WrapUpExport data={wrapUpFixture()} />)
    await user.click(screen.getByRole("checkbox", { name: /show my name/i }))
    await user.click(screen.getByRole("button", { name: "Save story image" }))
    await waitFor(() => expect(saveExport).toHaveBeenCalled())
    expect(saveExport.mock.calls[0][0].playerName).toBeNull()
  })

  it("reports a failed save", async () => {
    saveExport.mockRejectedValue(new Error("no canvas"))
    const user = userEvent.setup()
    render(<WrapUpExport data={wrapUpFixture()} />)
    await user.click(screen.getByRole("button", { name: "Save story image" }))
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be saved")
  })

  it("disables saving for a quiet year", () => {
    render(<WrapUpExport data={wrapUpFixture({ has_activity: false })} />)
    expect(screen.getByRole("button", { name: "Save story image" })).toBeDisabled()
    expect(screen.getByText(/nothing to save/i)).toBeInTheDocument()
  })
})
