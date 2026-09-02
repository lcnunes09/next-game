/**
 * Unit tests for app/(app)/insights/page.tsx — tab switching and the real
 * tabpanel wiring (SegmentedControl replaced Radix ui/tabs here).
 */
import { describe, it, expect, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"

vi.mock("@/components/FeedbackHistoryTab", () => ({ default: () => <div>Feedback content</div> }))
vi.mock("@/components/LearnedPreferencesTab", () => ({ default: () => <div>Learned content</div> }))
vi.mock("@/components/HowItWorksTab", () => ({ default: () => <div>How content</div> }))

const InsightsPage = (await import("@/app/(app)/insights/page")).default

describe("InsightsPage", () => {
  it("shows the first tab's panel and hides the others", () => {
    render(<InsightsPage />)
    expect(screen.getByText("Feedback content")).toBeInTheDocument()
    expect(screen.queryByText("Learned content")).not.toBeInTheDocument()
    expect(screen.queryByText("How content")).not.toBeInTheDocument()
  })

  it("switches panels when a tab is clicked, each labelled by its tab", async () => {
    render(<InsightsPage />)
    await userEvent.click(screen.getByRole("tab", { name: "What I've Learned" }))
    expect(screen.getByText("Learned content")).toBeInTheDocument()
    expect(screen.queryByText("Feedback content")).not.toBeInTheDocument()

    const panel = screen.getByRole("tabpanel")
    const tab = screen.getByRole("tab", { name: "What I've Learned" })
    expect(panel).toHaveAttribute("aria-labelledby", tab.id)
    expect(tab).toHaveAttribute("aria-controls", panel.id)
  })

  it("only one tab is selected at a time", async () => {
    render(<InsightsPage />)
    await userEvent.click(screen.getByRole("tab", { name: "How It Works" }))
    expect(screen.getByRole("tab", { name: "How It Works" })).toHaveAttribute("aria-selected", "true")
    expect(screen.getByRole("tab", { name: "Feedback History" })).toHaveAttribute("aria-selected", "false")
  })
})
