/**
 * Unit tests for app/(app)/settings/page.tsx — tab switching, the ?tab=
 * deep link, and the real tabpanel wiring (SegmentedControl replaced the
 * hand-rolled underline strip here).
 */
import { describe, it, expect, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { SessionProvider } from "@/components/SessionProvider"
import type { Session } from "@/lib/auth"

vi.mock("@/app/(app)/settings/tabs/ProfileTab", () => ({ ProfileTab: () => <div>Profile content</div> }))
vi.mock("@/app/(app)/settings/tabs/PlatformsTab", () => ({ PlatformsTab: () => <div>Platforms content</div> }))
vi.mock("@/app/(app)/settings/tabs/SubscriptionsTab", () => ({ SubscriptionsTab: () => <div>Subscriptions content</div> }))
vi.mock("@/app/(app)/settings/tabs/HiddenGamesTab", () => ({ HiddenGamesTab: () => <div>Hidden content</div> }))
vi.mock("@/app/(app)/settings/tabs/CategoriesTab", () => ({ CategoriesTab: () => <div>Categories content</div> }))
vi.mock("@/app/(app)/settings/tabs/AiDatasetTab", () => ({ AiDatasetTab: () => <div>AI dataset content</div> }))
vi.mock("@/components/PerformancePanel", () => ({ PerformancePanel: () => <div>Performance content</div> }))
vi.mock("@/components/MasterDatabaseSection", () => ({ MasterDatabaseSection: () => <div>Master DB content</div> }))

const SettingsPage = (await import("@/app/(app)/settings/page")).default
const mockSession: Session = { steamId: "1", name: "Luciana", avatar: "" }

function renderSettings() {
  return render(
    <SessionProvider session={mockSession}>
      <SettingsPage />
    </SessionProvider>
  )
}

describe("SettingsPage", () => {
  it("defaults to the Profile tab", () => {
    renderSettings()
    expect(screen.getByText("Profile content")).toBeInTheDocument()
    expect(screen.getByRole("tab", { name: "Profile" })).toHaveAttribute("aria-selected", "true")
  })

  it("deep-links to a tab via ?tab=", async () => {
    const { useSearchParams } = await import("next/navigation")
    ;(useSearchParams as ReturnType<typeof vi.fn>).mockReturnValue(new URLSearchParams("tab=ai-dataset"))
    renderSettings()
    expect(screen.getByText("AI dataset content")).toBeInTheDocument()
    ;(useSearchParams as ReturnType<typeof vi.fn>).mockReturnValue(new URLSearchParams())
  })

  it("ignores an unknown ?tab= value and falls back to Profile", async () => {
    const { useSearchParams } = await import("next/navigation")
    ;(useSearchParams as ReturnType<typeof vi.fn>).mockReturnValue(new URLSearchParams("tab=nonsense"))
    renderSettings()
    expect(screen.getByText("Profile content")).toBeInTheDocument()
    ;(useSearchParams as ReturnType<typeof vi.fn>).mockReturnValue(new URLSearchParams())
  })

  it("switches panels when a tab is clicked, wired to a real tabpanel", async () => {
    renderSettings()
    await userEvent.click(screen.getByRole("tab", { name: "Hidden Games" }))
    expect(screen.getByText("Hidden content")).toBeInTheDocument()
    expect(screen.queryByText("Profile content")).not.toBeInTheDocument()

    const panel = screen.getByRole("tabpanel")
    const tab = screen.getByRole("tab", { name: "Hidden Games" })
    expect(panel).toHaveAttribute("aria-labelledby", tab.id)
    expect(tab).toHaveAttribute("aria-controls", panel.id)
  })

  it("renders all eight tabs", () => {
    renderSettings()
    for (const name of [
      "Profile", "Platforms", "Subscriptions", "Hidden Games",
      "Categories", "Performance", "Master Database", "AI Dataset",
    ]) {
      expect(screen.getByRole("tab", { name })).toBeInTheDocument()
    }
  })
})
