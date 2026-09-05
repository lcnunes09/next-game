/**
 * MoodResultCard — one Mood Search result. Every match is a real,
 * retrieved game (never an invented one), so these tests focus on the
 * backlog/wishlist distinction and the detail-modal click-through, not on
 * re-testing grounding (that's covered server-side).
 */
import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MoodResultCard } from "@/components/MoodResultCard"
import { makeGame } from "../../fixtures/factories"
import type { MoodMatch } from "@/types"

const mockAddToWishlist = vi.fn()
const mockRemoveFromWishlist = vi.fn()

vi.mock("@/lib/api", () => ({
  addToWishlist: (...args: unknown[]) => mockAddToWishlist(...args),
  removeFromWishlist: (...args: unknown[]) => mockRemoveFromWishlist(...args),
}))

vi.mock("@/components/GameDetailModal", () => ({
  GameDetailModal: ({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) =>
    open ? <div data-testid="game-detail-modal" onClick={() => onOpenChange(false)}>Game Detail Modal</div> : null,
}))

function makeMatch(overrides: Partial<MoodMatch> = {}): MoodMatch {
  return {
    game_id: 1,
    name: "Stardew Valley",
    steam_appid: 413150,
    header_image: null,
    igdb_cover_url: null,
    in_backlog: true,
    similarity: 0.42,
    reason: "A relaxing farming sim with a slow, cozy pace.",
    game: makeGame({
      id: 1, name: "Stardew Valley", steam_appid: 413150, header_image: null,
      genres: ["Simulator", "Indie"], themes: [], game_modes: [], player_perspectives: [],
    }),
    ...overrides,
  }
}

describe("MoodResultCard", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockAddToWishlist.mockResolvedValue({ status: "added", game_id: 1 })
    mockRemoveFromWishlist.mockResolvedValue({ status: "removed", game_id: 1 })
  })

  it("renders the name, genres, and the model's reason", () => {
    render(<MoodResultCard match={makeMatch()} />)
    expect(screen.getByText("Stardew Valley")).toBeInTheDocument()
    expect(screen.getByText("Simulator, Indie")).toBeInTheDocument()
    expect(screen.getByText(/A relaxing farming sim/)).toBeInTheDocument()
  })

  it("shows a backlog badge and no wishlist button when already owned", () => {
    render(<MoodResultCard match={makeMatch({ in_backlog: true })} />)
    expect(screen.getByText("In your backlog")).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /add to wishlist/i })).not.toBeInTheDocument()
  })

  it("shows a wishlist button and no backlog badge when not owned", () => {
    render(<MoodResultCard match={makeMatch({ in_backlog: false })} />)
    expect(screen.queryByText("In your backlog")).not.toBeInTheDocument()
    expect(screen.getByRole("button", { name: /add to wishlist/i })).toBeInTheDocument()
  })

  it("toggles the wishlist without opening the detail modal", async () => {
    const user = userEvent.setup()
    const onWishlistChange = vi.fn()
    render(<MoodResultCard match={makeMatch({ in_backlog: false })} onWishlistChange={onWishlistChange} />)

    await user.click(screen.getByRole("button", { name: /add to wishlist/i }))

    await waitFor(() => {
      expect(mockAddToWishlist).toHaveBeenCalledWith(1)
    })
    expect(onWishlistChange).toHaveBeenCalled()
    expect(screen.queryByTestId("game-detail-modal")).not.toBeInTheDocument()
  })

  it("opens the detail modal when the card itself is clicked", async () => {
    const user = userEvent.setup()
    render(<MoodResultCard match={makeMatch()} />)

    await user.click(screen.getByText("Stardew Valley"))

    expect(await screen.findByTestId("game-detail-modal")).toBeInTheDocument()
  })

  it("does not open a modal for a match with no hydrated game", async () => {
    const user = userEvent.setup()
    render(<MoodResultCard match={makeMatch({ game: null })} />)

    await user.click(screen.getByText("Stardew Valley"))

    expect(screen.queryByTestId("game-detail-modal")).not.toBeInTheDocument()
  })
})
