import { describe, it, expect, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { ReadyNotice } from "@/components/ReadyNotice"

const NOTICE = { title: "Your library is ready.", body: "940 games from Steam. All game details are loaded." }

describe("ReadyNotice", () => {
  it("shows the title and body", () => {
    render(<ReadyNotice notice={NOTICE} onDismiss={() => {}} />)
    expect(screen.getByText("Your library is ready.")).toBeInTheDocument()
    expect(screen.getByText(NOTICE.body)).toBeInTheDocument()
  })

  it("is a named region so it can be found by landmark", () => {
    render(<ReadyNotice notice={NOTICE} onDismiss={() => {}} />)
    expect(screen.getByRole("region", { name: "Your library is ready." })).toBeInTheDocument()
  })

  it("calls onDismiss from the Dismiss button", async () => {
    const onDismiss = vi.fn()
    render(<ReadyNotice notice={NOTICE} onDismiss={onDismiss} />)
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }))
    expect(onDismiss).toHaveBeenCalledOnce()
  })
})
