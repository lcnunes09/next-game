/** The "waking up" note: visible text, announced politely, never color-only. */
import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen } from "@testing-library/react"

const mockReadiness = vi.fn()
vi.mock("@/lib/hooks/useAssistantReadiness", () => ({
  useAssistantReadiness: () => mockReadiness(),
}))

import { AssistantWakeNote } from "@/components/AssistantWakeNote"

describe("AssistantWakeNote", () => {
  beforeEach(() => mockReadiness.mockReset())

  it.each(["checking", "ready"])("renders nothing while %s", (state) => {
    mockReadiness.mockReturnValue(state)
    const { container } = render(<AssistantWakeNote />)
    expect(container).toBeEmptyDOMElement()
  })

  it("says the assistant is waking up, in a polite live region", () => {
    mockReadiness.mockReturnValue("waking")
    render(<AssistantWakeNote />)
    const note = screen.getByRole("status")
    expect(note).toHaveTextContent("Waking up the assistant")
    expect(note).toHaveTextContent("first answer can take a minute")
  })

  it("explains a slow load without a spinner that never ends", () => {
    mockReadiness.mockReturnValue("slow")
    render(<AssistantWakeNote />)
    expect(screen.getByRole("status")).toHaveTextContent(/taking longer than usual/i)
  })

  it("explains an unreachable assistant and how to check it", () => {
    mockReadiness.mockReturnValue("unavailable")
    render(<AssistantWakeNote />)
    expect(screen.getByRole("status")).toHaveTextContent(/can't reach the assistant/i)
    expect(screen.getByRole("status")).toHaveTextContent("next-game status")
  })
})
