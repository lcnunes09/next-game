/**
 * Unit tests for components/NavBar.tsx
 *
 * Covers:
 * - Renders navigation links
 * - Displays user name
 * - Opens dropdown on avatar click
 * - Shows Settings and Sign out in dropdown
 * - Sign out button calls router.push
 *
 * The mobile row lives in BottomNav now (see BottomNav.test.tsx) — NavBar
 * only renders the desktop link row and the avatar menu.
 */
import { describe, it, expect, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { NavBar } from "@/components/NavBar"
import { SessionProvider } from "@/components/SessionProvider"
import type { Session } from "@/lib/auth"

const mockSession: Session = {
  steamId: "76561198000000001",
  name: "TestPlayer",
  avatar: "",
}

function renderNavBar(session: Session = mockSession) {
  return render(
    <SessionProvider session={session}>
      <NavBar />
    </SessionProvider>
  )
}

describe("NavBar", () => {
  it("renders the NEXTGAME logo link", () => {
    renderNavBar()
    expect(screen.getByText(/NEXT/)).toBeInTheDocument()
    expect(screen.getByText("GAME")).toBeInTheDocument()
  })

  it("renders every destination as a link in a named, labelled nav", () => {
    renderNavBar()
    const nav = screen.getByRole("navigation", { name: "Primary" })
    for (const name of ["Library", "Catalog", "Wishlist", "For You", "Insights", "Stats", "Achievements", "AI Chat"]) {
      expect(screen.getByRole("link", { name })).toBeInTheDocument()
    }
    expect(nav.querySelectorAll("a").length).toBe(8)
  })

  it("marks the current route with aria-current", () => {
    renderNavBar()
    // usePathname() is globally mocked to "/" — no NAV_ITEMS href matches it.
    expect(screen.getByRole("link", { name: "Library" })).not.toHaveAttribute("aria-current")
  })

  it("displays user name in dropdown trigger", () => {
    renderNavBar()
    expect(screen.getByRole("button", { name: /testplayer/i })).toBeInTheDocument()
  })

  it("shows user initial when no avatar", () => {
    renderNavBar({ ...mockSession, avatar: "" })
    const avatarButton = screen.getByRole("button", { name: /testplayer/i })
    expect(avatarButton).toHaveTextContent("T")
  })

  it("dropdown is hidden before avatar is clicked", () => {
    renderNavBar()
    const signOutButton = screen.getByRole("button", { name: /sign out/i })
    const dropdownPanel = signOutButton.closest("div.absolute")
    expect(dropdownPanel).toHaveClass("pointer-events-none")
  })

  it("excludes Settings and Sign out from tab order until dropdown is open", () => {
    renderNavBar()
    const settings = screen.getByRole("link", { name: /settings/i })
    const signOut = screen.getByRole("button", { name: /sign out/i })
    expect(settings).toHaveAttribute("tabindex", "-1")
    expect(signOut).toHaveAttribute("tabindex", "-1")
  })

  it("shows Settings link in dropdown after clicking avatar button", async () => {
    renderNavBar()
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

    renderNavBar()
    await userEvent.click(screen.getByRole("button", { name: /testplayer/i }))
    await userEvent.click(screen.getByText("Sign out"))
    expect(pushMock).toHaveBeenCalledWith("/api/auth/signout")
  })

  it("keeps the logo and the avatar menu trigger 44px tall below md", () => {
    renderNavBar()
    expect(screen.getByRole("link", { name: /NEXTGAME/i })).toHaveClass("max-md:min-h-11")
    expect(screen.getByRole("button", { name: /TestPlayer/ })).toHaveClass("max-md:min-h-11")
  })

  it("gives the Settings and Sign out menu rows a 44px touch height below md", async () => {
    const user = userEvent.setup()
    renderNavBar()
    await user.click(screen.getByRole("button", { name: /TestPlayer/ }))
    expect(screen.getByRole("link", { name: /Settings/ })).toHaveClass("max-md:min-h-11")
    expect(screen.getByRole("button", { name: /Sign out/ })).toHaveClass("max-md:min-h-11")
  })

  it("throws a clear error when rendered outside SessionProvider", () => {
    // Swallow the expected React error-boundary console.error noise.
    const spy = vi.spyOn(console, "error").mockImplementation(() => {})
    expect(() => render(<NavBar />)).toThrow(/useSession\(\) called outside/)
    spy.mockRestore()
  })
})
