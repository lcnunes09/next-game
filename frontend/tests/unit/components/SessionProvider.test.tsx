/**
 * Unit tests for components/SessionProvider.tsx.
 */
import { describe, it, expect, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import { SessionProvider, useSession } from "@/components/SessionProvider"
import type { Session } from "@/lib/auth"

const mockSession: Session = { steamId: "1", name: "Luciana", avatar: "" }

function Consumer() {
  const session = useSession()
  return <span>{session.name}</span>
}

describe("SessionProvider / useSession", () => {
  it("hands the session down to a consumer", () => {
    render(
      <SessionProvider session={mockSession}>
        <Consumer />
      </SessionProvider>
    )
    expect(screen.getByText("Luciana")).toBeInTheDocument()
  })

  it("throws outside a provider", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {})
    expect(() => render(<Consumer />)).toThrow(/useSession\(\) called outside/)
    spy.mockRestore()
  })
})
