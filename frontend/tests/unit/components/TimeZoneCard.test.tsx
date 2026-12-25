import { describe, it, expect, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { TimeZoneCard } from "@/components/settings/TimeZoneCard"

const ZONES = ["UTC", "Europe/Lisbon", "America/Sao_Paulo"]

function setup(over: Partial<React.ComponentProps<typeof TimeZoneCard>> = {}) {
  const onSave = vi.fn().mockResolvedValue(undefined)
  render(<TimeZoneCard value="UTC" zones={ZONES} deviceZone="America/Sao_Paulo" onSave={onSave} {...over} />)
  return { onSave }
}

describe("TimeZoneCard", () => {
  it("shows the saved zone in a labelled select", () => {
    setup({ value: "Europe/Lisbon" })
    expect(screen.getByLabelText(/time zone/i)).toHaveValue("Europe/Lisbon")
  })

  it("explains what the zone is used for", () => {
    setup()
    expect(screen.getByText(/year wrap-up/i)).toBeInTheDocument()
    expect(screen.getByText(/midnight/i)).toBeInTheDocument()
  })

  it("does not save until the choice changes", () => {
    setup()
    expect(screen.getByRole("button", { name: /^save/i })).toBeDisabled()
  })

  it("saves the chosen zone", async () => {
    const { onSave } = setup()
    await userEvent.selectOptions(screen.getByLabelText(/time zone/i), "Europe/Lisbon")
    await userEvent.click(screen.getByRole("button", { name: /^save/i }))
    expect(onSave).toHaveBeenCalledWith("Europe/Lisbon")
    expect(await screen.findByText(/saved/i)).toBeInTheDocument()
  })

  it("offers this device's zone when it differs, and picks it without saving", async () => {
    const { onSave } = setup()
    await userEvent.click(screen.getByRole("button", { name: /use this device.*america\/sao_paulo/i }))
    expect(screen.getByLabelText(/time zone/i)).toHaveValue("America/Sao_Paulo")
    expect(onSave).not.toHaveBeenCalled()
  })

  it("hides the device shortcut when it already matches or is unknown", () => {
    setup({ value: "America/Sao_Paulo" })
    expect(screen.queryByRole("button", { name: /use this device/i })).not.toBeInTheDocument()
  })

  it("keeps a saved zone selectable even when the browser list lacks it", () => {
    setup({ value: "Pacific/Fakaofo", zones: ["UTC"] })
    expect(screen.getByLabelText(/time zone/i)).toHaveValue("Pacific/Fakaofo")
  })

  it("shows an error and keeps the choice when saving fails", async () => {
    setup({ onSave: vi.fn().mockRejectedValue(new Error("nope")) })
    await userEvent.selectOptions(screen.getByLabelText(/time zone/i), "Europe/Lisbon")
    await userEvent.click(screen.getByRole("button", { name: /^save/i }))
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not save/i)
    expect(screen.getByLabelText(/time zone/i)).toHaveValue("Europe/Lisbon")
  })
})
