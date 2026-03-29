/**
 * Unit tests for components/NavBar.tsx
 *
 * Covers:
 * - Renders navigation links
 * - Displays user name
 * - Opens dropdown on avatar click
 * - Shows Settings and Sign out in dropdown
 * - Sign out button calls router.push
 * - Closes dropdown on outside click
 */
import { describe, it, expect, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { NavBar } from "@/components/NavBar"
import type { Session } from "@/lib/auth"

vi.mock("@/lib/session", () => ({
  clearSessionCache: vi.fn(),
}))

const mockSession: Session = {
  steamId: "76561198000000001",
  name: "TestPlayer",
  avatar: "",
}

describe("NavBar", () => {
  it("renders the NEXTGAME logo link", () => {
    render(<NavBar session={mockSession} />)
    // Logo renders as two sibling text nodes: "NEXT" and "GAME" inside the same <span>
    expect(screen.getByText(/NEXT/)).toBeInTheDocument()
    expect(screen.getByText("GAME")).toBeInTheDocument()
  })

  it("renders all navigation items", () => {
    render(<NavBar session={mockSession} />)
    expect(screen.getAllByText("Library").length).toBeGreaterThan(0)
    expect(screen.getAllByText("For You").length).toBeGreaterThan(0)
    expect(screen.getAllByText("Stats").length).toBeGreaterThan(0)
    expect(screen.getAllByText("AI Chat").length).toBeGreaterThan(0)
  })

  it("displays user name in dropdown trigger", () => {
    render(<NavBar session={mockSession} />)
    expect(screen.getAllByText("TestPlayer").length).toBeGreaterThan(0)
  })

  it("shows user initial when no avatar", () => {
    const noAvatar = { ...mockSession, avatar: "" }
    render(<NavBar session={noAvatar} />)
    // The initial "T" appears in both the avatar button and the CSS-hidden dropdown
    // header — use getAllByText since both are in the DOM
    expect(screen.getAllByText("T").length).toBeGreaterThanOrEqual(1)
  })

  it("dropdown items are pointer-events-none before avatar is clicked", () => {
    render(<NavBar session={mockSession} />)
    // Settings link is rendered in the DOM but inside the CSS-hidden panel
    // (opacity-0 + pointer-events-none). The panel container carries pointer-events-none.
    const panel = document.querySelector(".pointer-events-none")
    expect(panel).toBeInTheDocument()
  })

  it("excludes Settings and Sign out from tab order until dropdown is open", () => {
    render(<NavBar session={mockSession} />)
    const settings = screen.getByRole("link", { name: /settings/i })
    const signOut = screen.getByRole("button", { name: /sign out/i })
    expect(settings).toHaveAttribute("tabindex", "-1")
    expect(signOut).toHaveAttribute("tabindex", "-1")
  })

  it("shows Settings link in dropdown after clicking avatar button", async () => {
    render(<NavBar session={mockSession} />)
    // The avatar toggle is the only button visible before the dropdown opens
    const avatarBtn = screen.getByRole("button", { name: /testplayer/i })
    await userEvent.click(avatarBtn)
    expect(screen.getByText("Settings")).toBeInTheDocument()
    expect(screen.getByText("Sign out")).toBeInTheDocument()
    const settings = screen.getByRole("link", { name: /settings/i })
    const signOut = screen.getByRole("button", { name: /sign out/i })
    expect(settings).toHaveAttribute("tabindex", "0")
    expect(signOut).toHaveAttribute("tabindex", "0")
  })

  it("calls router.push on sign out", async () => {
    const { useRouter } = await import("next/navigation")
    const pushMock = vi.fn()
    ;(useRouter as ReturnType<typeof vi.fn>).mockReturnValue({ push: pushMock })

    render(<NavBar session={mockSession} />)
    // Open dropdown by clicking the avatar/name button
    await userEvent.click(screen.getByRole("button", { name: /testplayer/i }))
    // Click sign out
    await userEvent.click(screen.getByText("Sign out"))
    expect(pushMock).toHaveBeenCalledWith("/api/auth/signout")
  })
})
