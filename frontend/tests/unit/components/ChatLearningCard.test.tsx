import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { ChatLearningCard } from "@/components/settings/ChatLearningCard"

const state = (over = {}) => ({ enabled: true, turns: 12, feedback: 3, glossary: 2, retention_months: 12, ...over })

vi.mock("@/lib/api", () => ({
  getChatLearning: vi.fn(),
  setChatLearning: vi.fn(),
}))
import { getChatLearning, setChatLearning } from "@/lib/api"

describe("ChatLearningCard", () => {
  beforeEach(() => {
    vi.mocked(getChatLearning).mockReset().mockResolvedValue(state())
    vi.mocked(setChatLearning).mockReset()
  })

  it("shows the switch on with the counts", async () => {
    render(<ChatLearningCard />)
    const toggle = await screen.findByRole("switch", { name: /keep chat questions/i })
    expect(toggle).toHaveAttribute("aria-checked", "true")
    expect(screen.getByText(/12 answers/i)).toBeInTheDocument()
    expect(screen.getByText(/12 months/i)).toBeInTheDocument()
  })

  it("turns it off and says what was kept", async () => {
    vi.mocked(setChatLearning).mockResolvedValue(state({ enabled: false }))
    render(<ChatLearningCard />)
    await userEvent.click(await screen.findByRole("switch", { name: /keep chat questions/i }))
    expect(setChatLearning).toHaveBeenCalledWith(false)
    await waitFor(() => expect(screen.getByRole("switch", { name: /keep chat questions/i })).toHaveAttribute("aria-checked", "false"))
    expect(screen.getByText(/already saved is kept/i)).toBeInTheDocument()
  })

  it("keeps the old state and says so when saving fails", async () => {
    vi.mocked(setChatLearning).mockRejectedValue(new Error("boom"))
    render(<ChatLearningCard />)
    await userEvent.click(await screen.findByRole("switch", { name: /keep chat questions/i }))
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not be changed/i)
    expect(screen.getByRole("switch", { name: /keep chat questions/i })).toHaveAttribute("aria-checked", "true")
  })

  it("points to the command for deleting, and has no delete button", async () => {
    render(<ChatLearningCard />)
    await screen.findByRole("switch", { name: /keep chat questions/i })
    expect(screen.getByText("next-game data chat delete")).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /delete/i })).toBeNull()
  })

  it("says it could not load when the state cannot be read", async () => {
    vi.mocked(getChatLearning).mockRejectedValue(new Error("down"))
    render(<ChatLearningCard />)
    expect(await screen.findByText(/could not be loaded/i)).toBeInTheDocument()
    expect(screen.queryByRole("switch")).toBeNull()
  })
})
