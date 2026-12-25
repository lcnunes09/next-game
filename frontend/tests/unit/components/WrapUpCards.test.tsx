import { describe, it, expect } from "vitest"
import { render, screen, within } from "@testing-library/react"
import { WrapUpCardFrame } from "@/components/wrap-up/WrapUpCardFrame"
import type { WrapUpCard } from "@/types"
import { wrapUpFixture } from "../../fixtures/wrapUp"

const cardById = (id: string) => wrapUpFixture().cards.find((c) => c.id === id)!
const renderCard = (id: string) =>
  render(<WrapUpCardFrame card={cardById(id)} position={1} year={2026} />)

describe("WrapUpCardFrame", () => {
  it.each([
    ["available", "games_played", "Complete"],
    ["partial", "top_game", "Partial"],
    ["no_data", "ratings", "No data yet"],
    ["needs_data", "total_hours", "Needs new data"],
  ])("labels a %s card", (_status, id, label) => {
    renderCard(id)
    expect(screen.getByText(label)).toBeInTheDocument()
  })

  it("never shows fake year hours when hours need snapshots", () => {
    renderCard("total_hours")
    expect(screen.getByText(/not counted yet/)).toBeInTheDocument()
    expect(screen.getByText(/120 hours over their whole lifetime/)).toBeInTheDocument()
  })

  it("shows the note instead of numbers for a card with no data", () => {
    renderCard("ratings")
    expect(screen.getByText("No ratings on the games played this year.")).toBeInTheDocument()
  })

  it("explains partial cards under the content", () => {
    renderCard("top_game")
    expect(screen.getByText("Lifetime hours.", { selector: "p" })).toBeInTheDocument()
    expect(screen.getByText("Hades")).toBeInTheDocument()
    expect(screen.getByText("20/40")).toBeInTheDocument()
  })

  it("says Mythic is not counted yet and shows no number", () => {
    renderCard("completion")
    expect(screen.getByText("Xbox Mythic")).toBeInTheDocument()
    expect(screen.getByText(/Not counted yet: Xbox.s Mythic figures/)).toBeInTheDocument()
    expect(screen.queryByLabelText("Not counted yet")).not.toBeInTheDocument()
    expect(screen.getByText("Platinum Game")).toBeInTheDocument()
  })

  it("says Nintendo hours are known for only some titles", () => {
    renderCard("games_played")
    expect(screen.getByText(/Hours are known for 1 of 2/)).toBeInTheDocument()
  })

  it("draws the calendar and streak", () => {
    renderCard("calendar")
    expect(screen.getByRole("img", { name: /2 days with dated play in 2026/ })).toBeInTheDocument()
    expect(screen.getByText(/Longest streak: 2 days, ending 2026-03-02/)).toBeInTheDocument()
  })

  it("says '1 day' for a single play day", () => {
    const card = cardById("calendar")
    if (card.id !== "calendar") throw new Error("fixture changed")
    const one = { ...card, data: { ...card.data, days: { "2026-03-01": 1 }, play_days: 1, longest_streak: 1 } } as WrapUpCard
    render(<WrapUpCardFrame card={one} position={1} year={2026} />)
    expect(screen.getByRole("heading", { name: "1 day of play" })).toBeInTheDocument()
    expect(screen.getByRole("img", { name: /Calendar of 1 day with dated play/ })).toBeInTheDocument()
  })

  it("lists the top ten, the word cloud and the comebacks", () => {
    renderCard("top_ten")
    expect(screen.getAllByRole("listitem")).toHaveLength(2)
    renderCard("taste")
    expect(screen.getByText(/Roguelike led, then Platformer and Indie/)).toBeInTheDocument()
    renderCard("comebacks")
    expect(screen.getByText("Old Favourite")).toBeInTheDocument()
  })

  it("explains the player type and what is waiting for data", () => {
    renderCard("player_type")
    expect(screen.getByRole("heading", { name: "The Deep Diver" })).toBeInTheDocument()
    expect(screen.getByText(/your top game took 50% of hours/)).toBeInTheDocument()
    expect(within(screen.getByRole("article")).getByText("The Night Owl")).toBeInTheDocument()
  })

  it("renders the remaining chart cards without error", () => {
    for (const id of ["rhythm", "new_vs_classic"]) {
      const { unmount } = renderCard(id)
      expect(screen.getByRole("article")).toBeInTheDocument()
      unmount()
    }
  })

  it("shows counted hours by month when snapshots exist", () => {
    const card: WrapUpCard = {
      id: "total_hours", status: "partial", note: "Counted from snapshots.",
      data: { hours: 12.5, lifetime_hours: 120, tracked_since: "2026-03-02", by_month: [null, null, 5, 7.5, null, null, null, null, null, null, null, null] },
    }
    render(<WrapUpCardFrame card={card} position={1} year={2026} />)
    expect(screen.getByText("12.5")).toBeInTheDocument()
    expect(screen.getByText(/hours counted since 2026-03-02/)).toBeInTheDocument()
    expect(screen.getByRole("list", { name: "Hours counted per month" })).toBeInTheDocument()
    expect(screen.getByText("Jan: not counted")).toBeInTheDocument()
    expect(screen.getByText("Mar: 5 hours")).toBeInTheDocument()
  })
})
