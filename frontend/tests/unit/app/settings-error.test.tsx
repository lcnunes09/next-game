/** Unit tests for the Settings route error fallback (app/(app)/settings/error.tsx). */
import { describe, it, expect, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import SettingsError from "@/app/(app)/settings/error"

describe("SettingsError", () => {
  it("shows a clear message with the cause and retries on click", async () => {
    const reset = vi.fn()
    render(<SettingsError error={new Error("boom")} reset={reset} />)
    expect(screen.getByRole("alert")).toHaveTextContent("Settings couldn't load")
    expect(screen.getByRole("alert")).toHaveTextContent("boom")
    await userEvent.click(screen.getByRole("button", { name: "Try again" }))
    expect(reset).toHaveBeenCalledOnce()
  })
})
