/**
 * Unit tests for DiscoverCard component
 */
import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { DiscoverCard } from "@/components/DiscoverCard"
import type { DiscoverItem } from "@/types"

vi.mock("framer-motion", () => ({
  motion: {
    div: ({ children, ...props }: React.HTMLAttributes<HTMLDivElement>) => (
      <div {...props}>{children}</div>
    ),
  },
}))

const mockAddToWishlist = vi.fn()
const mockRemoveFromWishlist = vi.fn()
vi.mock("@/lib/api", () => ({
  addToWishlist: (...args: unknown[]) => mockAddToWishlist(...args),
  removeFromWishlist: (...args: unknown[]) => mockRemoveFromWishlist(...args),
}))

const mockItem: DiscoverItem = {
  game_id: 10,
  steam_appid: 1245620,
  name: "Elden Ring",
  header_image: null,
  score: 0.85,
  als_score: 0,
  content_score: 0.85,
  learned_score: null,
  using_learned_ranker: null,
  diversity_badge: null,
  diversity_score: null,
}

const mockItemNoSteam: DiscoverItem = {
  ...mockItem,
  game_id: 11,
  steam_appid: null,
  name: "Catalog-only Game",
}

describe("DiscoverCard", () => {
  beforeEach(() => {
    mockAddToWishlist.mockResolvedValue({ status: "added", game_id: 10 })
    mockRemoveFromWishlist.mockResolvedValue({ status: "removed", game_id: 10 })
  })

  it("renders game name and match percentage", () => {
    render(<DiscoverCard item={mockItem} steamId="76561198000000001" index={0} />)
    expect(screen.getByText("Elden Ring")).toBeInTheDocument()
    expect(screen.getByText("85%")).toBeInTheDocument()
  })

  it("does not show Not on Steam when steam_appid is null (shows platform icons instead)", () => {
    render(<DiscoverCard item={mockItemNoSteam} steamId="76561198000000001" />)
    expect(screen.queryByText("Not on Steam")).not.toBeInTheDocument()
  })

  it("renders Steam link when steam_appid is set", () => {
    render(<DiscoverCard item={mockItem} steamId="76561198000000001" />)
    const link = screen.getByRole("link", { name: /view elden ring on steam/i })
    expect(link).toHaveAttribute("href", "https://store.steampowered.com/app/1245620")
  })

  it("calls onWishlistChange after add to wishlist", async () => {
    const user = userEvent.setup()
    const onWishlistChange = vi.fn()
    render(
      <DiscoverCard
        item={mockItem}
        steamId="76561198000000001"
        isInWishlist={false}
        onWishlistChange={onWishlistChange}
      />
    )
    const addBtn = screen.getByRole("button", { name: /add to wishlist/i })
    await user.click(addBtn)
    await waitFor(() => expect(mockAddToWishlist).toHaveBeenCalledWith("76561198000000001", 10))
    expect(onWishlistChange).toHaveBeenCalled()
  })

  it("shows 'Basic' badge when using_learned_ranker is false", () => {
    render(
      <DiscoverCard
        item={{ ...mockItem, using_learned_ranker: false }}
        steamId="76561198000000001"
      />
    )
    expect(screen.getByText("Basic")).toBeInTheDocument()
  })

  it("shows 'Basic' badge when using_learned_ranker is null", () => {
    render(
      <DiscoverCard
        item={{ ...mockItem, using_learned_ranker: null }}
        steamId="76561198000000001"
      />
    )
    expect(screen.getByText("Basic")).toBeInTheDocument()
  })

  it("does not show 'Basic' badge when using_learned_ranker is true", () => {
    render(
      <DiscoverCard
        item={{ ...mockItem, using_learned_ranker: true, learned_score: 0.75 }}
        steamId="76561198000000001"
      />
    )
    expect(screen.queryByText("Basic")).not.toBeInTheDocument()
  })
})
