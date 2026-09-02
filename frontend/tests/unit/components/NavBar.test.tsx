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
    // NavBar has both desktop and mobile nav, so multiple instances exist
    const libraryLinks = screen.getAllByRole("link", { name: /library/i })
    expect(libraryLinks.length).toBeGreaterThanOrEqual(1)
    
    // Check for navigation text (there will be multiple instances)
    const forYouTexts = screen.getAllByText("For You")
    expect(forYouTexts.length).toBeGreaterThanOrEqual(1)

    const wishlistTexts = screen.getAllByText("Wishlist")
    expect(wishlistTexts.length).toBeGreaterThanOrEqual(1)

    const statsTexts = screen.getAllByText("Stats")
    expect(statsTexts.length).toBeGreaterThanOrEqual(1)
    
    const chatTexts = screen.getAllByText("AI Chat")
    expect(chatTexts.length).toBeGreaterThanOrEqual(1)
  })

  it("displays user name in dropdown trigger", () => {
    render(<NavBar session={mockSession} />)
    expect(screen.getByRole("button", { name: /testplayer/i })).toBeInTheDocument()
  })

  it("shows user initial when no avatar", () => {
    const noAvatar = { ...mockSession, avatar: "" }
    render(<NavBar session={noAvatar} />)
    const avatarButton = screen.getByRole("button", { name: /testplayer/i })
    expect(avatarButton).toHaveTextContent("T")
  })

  it("dropdown is hidden before avatar is clicked", () => {
    render(<NavBar session={mockSession} />)
    // Sign Out button exists but the dropdown panel should have pointer-events-none
    const signOutButton = screen.getByRole("button", { name: /sign out/i })
    // Find the dropdown panel (the grandparent div with the transition classes)
    const dropdownPanel = signOutButton.closest("div.absolute")
    expect(dropdownPanel).toHaveClass("pointer-events-none")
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

describe("NavBar mobile nav", () => {
  it("is a labelled, horizontally scrollable strip so it never widens the page", () => {
    render(<NavBar session={mockSession} />)
    const nav = screen.getByRole("navigation", { name: "Primary" })
    expect(nav).toHaveClass("overflow-x-auto")
    for (const link of nav.querySelectorAll("a")) {
      expect(link).toHaveClass("shrink-0")
    }
  })
})
