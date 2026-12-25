import { describe, it, expect } from "vitest"
import { cleanup, render, screen, within } from "@testing-library/react"
import { WrapUpCardFrame } from "@/components/wrap-up/WrapUpCardFrame"
import type { WrapUpCard } from "@/types"
import { wrapUpFixture } from "../../fixtures/wrapUp"

const cardById = (id: string) => wrapUpFixture().cards.find((c) => c.id === id)!
const renderCard = (id: string) =>
  render(<WrapUpCardFrame card={cardById(id)} position={1} year={2026} />)

describe("WrapUpCardFrame", () => {
  it.each([
    ["available", "new_vs_classic", "Complete · 5 of 5 games have a release year"],
    ["partial", "games_played", "Partial"],
    ["partial", "top_game", "Partial"],
    ["no_data", "ratings", "No data yet"],
    ["needs_data", "total_hours", "Needs new data"],
  ])("labels a %s card", (_status, id, label) => {
    renderCard(id)
    expect(screen.getByText(label)).toBeInTheDocument()
  })

  it("shows how every card is counted, one line under it, even when it is complete", () => {
    renderCard("new_vs_classic")
    expect(screen.getByText(/How new_vs_classic is counted\./)).toBeInTheDocument()
  })

  it("shows the how-counted line on a card with no data too", () => {
    renderCard("ratings")
    expect(screen.getByText(/How ratings is counted\./)).toBeInTheDocument()
  })

  it("shows no empty line when the backend sent no how-counted text", () => {
    const card = { ...cardById("games_played"), how_counted: undefined } as WrapUpCard
    const { container } = render(<WrapUpCardFrame card={card} position={1} year={2026} />)
    expect(container.querySelectorAll("p[data-how-counted]")).toHaveLength(0)
  })

  it("never shows fake year hours when hours need snapshots", () => {
    renderCard("total_hours")
    expect(screen.getByText(/not counted yet/)).toBeInTheDocument()
    expect(screen.getByText(/120 all-time hours/)).toBeInTheDocument()
  })

  it("shows the note instead of numbers for a card with no data", () => {
    renderCard("ratings")
    expect(screen.getByText("No ratings on the games played this year.")).toBeInTheDocument()
  })

  it("explains partial cards under the content", () => {
    renderCard("top_game")
    expect(screen.getByText("All-time hours.", { selector: "p" })).toBeInTheDocument()
    expect(screen.getByText("Hades")).toBeInTheDocument()
    expect(screen.getByText("20/40")).toBeInTheDocument()
  })

  it("shows no Mythic slot and calls the achievement totals all-time", () => {
    renderCard("completion")
    expect(screen.queryByText(/Mythic/)).not.toBeInTheDocument()
    expect(screen.getByText("Platinum Game")).toBeInTheDocument()
    expect(screen.getByText(/30 of 60 achievements and trophies are unlocked, counted over all time/)).toBeInTheDocument()
  })

  it("labels the top game and top ten hours as all-time, or as this year's when counted", () => {
    renderCard("top_game")
    expect(screen.getByText(/all-time hours · 50%/)).toBeInTheDocument()
    cleanup()
    renderCard("top_ten")
    expect(screen.getByText("All-time hours")).toBeInTheDocument()
    cleanup()
    const card = cardById("top_game")
    if (card.id !== "top_game") throw new Error("fixture changed")
    const year = { ...card, data: { ...card.data, hours: 12, hours_basis: "year" } } as WrapUpCard
    render(<WrapUpCardFrame card={year} position={1} year={2026} />)
    expect(screen.getByText(/hours counted this year · 50%/)).toBeInTheDocument()
  })

  it("names the day tracking began and shows all-time hours only as context", () => {
    const card: WrapUpCard = {
      id: "total_hours", status: "needs_data", note: "Weekly playtime checks have run since the week of 2026-12-21.",
      data: { hours: null, lifetime_hours: 120, tracked_since: "2026-12-21" },
    }
    render(<WrapUpCardFrame card={card} position={1} year={2026} />)
    expect(screen.getAllByText(/Weekly playtime checks have run since the week of 2026-12-21/).length).toBeGreaterThan(0)
    expect(screen.getByText(/120 all-time hours/)).toBeInTheDocument()
    expect(screen.queryByText(/lifetime/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/began on/)).not.toBeInTheDocument()
  })

  it("says no single day stands out when there is no leading weekday", () => {
    const card = cardById("rhythm")
    if (card.id !== "rhythm") throw new Error("fixture changed")
    const flat = { ...card, data: { ...card.data, best_weekday: null } } as WrapUpCard
    render(<WrapUpCardFrame card={flat} position={1} year={2026} />)
    expect(screen.getByRole("heading", { name: "No single day stands out" })).toBeInTheDocument()
  })

  it("says Nintendo hours are known for only some titles", () => {
    renderCard("games_played")
    expect(screen.getByText(/Hours are known for 1 of 2/)).toBeInTheDocument()
  })

  it("draws the calendar and streak", () => {
    renderCard("calendar")
    expect(screen.getByRole("img", { name: /22 days with a sign of play in 2026/ })).toBeInTheDocument()
    expect(screen.getByText(/Longest streak: 2 days, ending 2026-03-02/)).toBeInTheDocument()
  })

  it("says '1 day' for a single play day", () => {
    const card = cardById("calendar")
    if (card.id !== "calendar") throw new Error("fixture changed")
    const one = { ...card, data: { ...card.data, days: { "2026-03-01": 1 }, play_days: 1, longest_streak: 1 } } as WrapUpCard
    render(<WrapUpCardFrame card={one} position={1} year={2026} />)
    expect(screen.getByRole("heading", { name: "1 day with a sign of play" })).toBeInTheDocument()
    expect(screen.getByRole("img", { name: /Calendar of 1 day with a sign of play/ })).toBeInTheDocument()
  })

  it("does not list player types that are locked", () => {
    renderCard("player_type")
    expect(screen.queryByText(/waiting for more data/i)).not.toBeInTheDocument()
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
    expect(within(screen.getByRole("article")).queryByText("The Night Owl")).not.toBeInTheDocument()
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
      data: { hours: 12.5, at_least: true, lifetime_hours: 120, tracked_since: "2026-03-02", by_month: [null, null, 5, 7.5, null, null, null, null, null, null, null, null] },
    }
    render(<WrapUpCardFrame card={card} position={1} year={2026} />)
    expect(screen.getByText("12.5")).toBeInTheDocument()
    expect(screen.getByText(/hours at least, counted since the week of 2026-03-02/)).toBeInTheDocument()
    expect(screen.getByRole("list", { name: "Hours counted per month" })).toBeInTheDocument()
    expect(screen.getByText("Jan: not counted")).toBeInTheDocument()
    expect(screen.getByText("Mar: 5 hours")).toBeInTheDocument()
  })

  it("shows measured months without a year total when only part of the year is tracked", () => {
    const card: WrapUpCard = {
      id: "total_hours", status: "needs_data", note: "Not counted for the year.",
      data: {
        hours: null, lifetime_hours: 120, tracked_since: "2026-12-21", log_since: "2026-12-24", unplaced_hours: 0,
        by_month: [null, null, null, null, null, null, null, null, null, null, null, 2],
      },
    }
    render(<WrapUpCardFrame card={card} position={1} year={2026} />)
    expect(screen.getByRole("heading", { name: "Your 2026 hours are not counted for the whole year" })).toBeInTheDocument()
    expect(screen.getByText(/Months with a bar are counted from the play log and weekly checks, the log starting 2026-12-24/)).toBeInTheDocument()
    expect(screen.getByRole("list", { name: "Hours counted per month" })).toBeInTheDocument()
    expect(screen.getByText("Dec: 2 hours")).toBeInTheDocument()
    expect(screen.getByText("Jan: not counted")).toBeInTheDocument()
  })

  it("mentions hours that could not be placed in a month", () => {
    const card: WrapUpCard = {
      id: "total_hours", status: "needs_data", note: "n",
      data: { hours: null, lifetime_hours: 1, log_since: "2026-05-01", unplaced_hours: 3.5,
        by_month: [null, null, null, null, 1, null, null, null, null, null, null, null] },
    }
    render(<WrapUpCardFrame card={card} position={1} year={2026} />)
    expect(screen.getByText(/3.5 more hours cannot be placed in one month/)).toBeInTheDocument()
  })
})
