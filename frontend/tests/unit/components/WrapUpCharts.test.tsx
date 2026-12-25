import { describe, it, expect } from "vitest"
import { render, screen, within } from "@testing-library/react"
import { WrapUpCardFrame } from "@/components/wrap-up/WrapUpCardFrame"
import type { WrapUpCard } from "@/types"

// Realistic counts, so a chart whose bars collapse to nothing is caught.
// (The shared fixture only holds two or three games, which hid the bug.)
const rhythm = {
  id: "rhythm", status: "partial", note: "Weekdays.",
  data: { weekday_days: [8, 6, 7, 14, 9, 10, 5], weekend_share: 0.3, best_weekday: 3 },
} as unknown as WrapUpCard
const newVsClassic = {
  id: "new_vs_classic", status: "partial", note: "Release year.",
  data: {
    buckets: [
      { label: "Earlier", count: 9 }, { label: "2019", count: 4 }, { label: "2020", count: 3 },
      { label: "2021", count: 5 }, { label: "2022", count: 4 }, { label: "2023", count: 3 },
      { label: "2024", count: 3 }, { label: "2025", count: 0 }, { label: "2026", count: 12 },
    ],
    new_count: 12, classic_count: 31, unknown_count: 19,
  },
} as unknown as WrapUpCard
const ratings = {
  id: "ratings", status: "available", note: "Ratings.",
  data: { rated_count: 20, average: 7.4, histogram: [0, 0, 1, 1, 2, 3, 5, 4, 3, 1], top: [] },
} as unknown as WrapUpCard
const totalHours = {
  id: "total_hours", status: "available", note: "Hours.",
  data: { hours: 100, lifetime_hours: 900, tracked_since: "2026-01-05", by_month: [10, 20, 30, 0, 5, null, 8, 9, 10, 4, 3, 1] },
} as unknown as WrapUpCard

function bars(chartLabel: string): HTMLElement[] {
  const chart = screen.getByRole("list", { name: chartLabel })
  return within(chart).getAllByTestId("bar")
}

// jsdom has no layout, so a percentage height (which needs a parent with a set
// height, and the item's parent has none) cannot be told apart from a working
// one. Bars must therefore carry an absolute pixel height.
const px = (el: HTMLElement) => {
  const match = /^(\d+(?:\.\d+)?)px$/.exec(el.style.height)
  return match ? Number(match[1]) : NaN
}

describe.each([
  ["rhythm", rhythm, "Days with a sign of play by weekday", [8, 6, 7, 14, 9, 10, 5]],
  ["new_vs_classic", newVsClassic, "Games played by release year", [9, 4, 3, 5, 4, 3, 3, 0, 12]],
  ["ratings", ratings, "Number of games per rating", [0, 0, 1, 1, 2, 3, 5, 4, 3, 1]],
  ["total_hours", totalHours, "Hours counted per month", [10, 20, 30, 0, 5, 8, 9, 10, 4, 3, 1]],
])("%s chart", (_id, card, label, counts) => {
  it("draws every bar with a real height that follows its count", () => {
    render(<WrapUpCardFrame card={card} position={1} year={2026} />)
    const heights = bars(label).map(px)
    expect(heights.every((h) => Number.isFinite(h))).toBe(true)
    expect(heights.some((h) => h > 0)).toBe(true)
    expect(heights).toHaveLength(counts.length)
    const max = Math.max(...counts)
    counts.forEach((n, i) => {
      if (n === 0) expect(heights[i]).toBe(0)
      else expect(heights[i]).toBeGreaterThanOrEqual(4)
      if (n === max) expect(heights[i]).toBe(Math.max(...heights))
    })
  })

  it("prints each count above its bar so nothing needs hovering", () => {
    render(<WrapUpCardFrame card={card} position={1} year={2026} />)
    const chart = screen.getByRole("list", { name: label })
    const printed = within(chart).getAllByTestId("bar-count").map((el) => el.textContent)
    expect(printed).toEqual(counts.map(String))
  })
})

describe("new_vs_classic badge", () => {
  it("is not marked Complete while some games have no release year", () => {
    render(<WrapUpCardFrame card={newVsClassic} position={1} year={2026} />)
    expect(screen.queryByText("Complete")).not.toBeInTheDocument()
    expect(screen.getByText("Partial")).toBeInTheDocument()
  })
})

describe("chart text", () => {
  it("prints whole hours above month bars and keeps the exact figure for screen readers", () => {
    const card = {
      ...totalHours,
      data: { ...(totalHours as { data: object }).data, by_month: [12.5, 1, null, null, null, null, null, null, null, null, null, null] },
    } as unknown as WrapUpCard
    render(<WrapUpCardFrame card={card} position={1} year={2026} />)
    const printed = within(screen.getByRole("list", { name: "Hours counted per month" })).getAllByTestId("bar-count")
    expect(printed.map((el) => el.textContent)).toEqual(["13", "1"])
    expect(screen.getByText("Jan: 12.5 hours")).toBeInTheDocument()
    expect(screen.getByText("Feb: 1 hour")).toBeInTheDocument()
  })

  it("says the games without a release year once, in the note", () => {
    render(<WrapUpCardFrame card={{ ...newVsClassic, note: "19 games have no release year yet." } as WrapUpCard} position={1} year={2026} />)
    expect(screen.getAllByText(/no release year/)).toHaveLength(1)
  })

  it("does not add its own rating prompt on top of the note", () => {
    render(<WrapUpCardFrame card={{ ...ratings, status: "partial", note: "Rate more games to see your pattern." } as WrapUpCard} position={1} year={2026} />)
    expect(screen.getAllByText(/Rate more games/)).toHaveLength(1)
  })
})
