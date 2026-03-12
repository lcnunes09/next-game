/**
 * Unit tests for components/FilterBar.tsx
 *
 * Covers:
 * - Rendering search input and sort selector
 * - Status tab rendering and active state
 * - Favorites toggle behavior
 * - onChange callback fires with correct state on each interaction
 * - visibleStatuses prop filtering
 * - Total count display
 * - Clear search button appears/disappears
 */
import { describe, it, expect, vi } from "vitest"
import { render, screen, fireEvent } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { FilterBar, type FilterState } from "@/components/FilterBar"

const defaultFilters: FilterState = {
  search: "",
  status: "",
  sort_by: "last_played",
  favorites_only: false,
}

function renderFilterBar(overrides: Partial<FilterState> = {}, onChange = vi.fn(), total = 42) {
  const filters = { ...defaultFilters, ...overrides }
  return {
    onChange,
    ...render(<FilterBar filters={filters} onChange={onChange} totalCount={total} />),
  }
}

describe("FilterBar", () => {
  it("renders search input with placeholder", () => {
    renderFilterBar()
    expect(screen.getByPlaceholderText("Search your library…")).toBeInTheDocument()
  })

  it("shows total game count", () => {
    renderFilterBar({}, vi.fn(), 123)
    expect(screen.getByText("123 games")).toBeInTheDocument()
  })

  it("calls onChange with updated search when user types", async () => {
    const onChange = vi.fn()
    render(<FilterBar filters={defaultFilters} onChange={onChange} totalCount={10} />)
    const input = screen.getByPlaceholderText("Search your library…")
    await userEvent.type(input, "W")
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ search: "W" }))
  })

  it("shows clear button when search has text", () => {
    renderFilterBar({ search: "Witcher" })
    expect(document.querySelector('button[class*="absolute"]')).toBeInTheDocument()
  })

  it("clears search when X button clicked", async () => {
    const onChange = vi.fn()
    render(<FilterBar filters={{ ...defaultFilters, search: "Witcher" }} onChange={onChange} totalCount={5} />)
    const clearBtn = document.querySelector('button[class*="absolute"]') as HTMLButtonElement
    await userEvent.click(clearBtn)
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ search: "" }))
  })

  it("renders all status tabs: All, Backlog, Playing, Played, Paused, Abandoned", () => {
    renderFilterBar()
    expect(screen.getByText("All")).toBeInTheDocument()
    expect(screen.getByText("Backlog")).toBeInTheDocument()
    expect(screen.getByText("Playing")).toBeInTheDocument()
    expect(screen.getByText("Played")).toBeInTheDocument()
    expect(screen.getByText("Paused")).toBeInTheDocument()
    expect(screen.getByText("Abandoned")).toBeInTheDocument()
  })

  it("calls onChange with selected status when tab clicked", async () => {
    const onChange = vi.fn()
    render(<FilterBar filters={defaultFilters} onChange={onChange} totalCount={10} />)
    await userEvent.click(screen.getByText("Backlog"))
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ status: "backlog" }))
  })

  it("calls onChange when Favorites toggle clicked", async () => {
    const onChange = vi.fn()
    render(<FilterBar filters={defaultFilters} onChange={onChange} totalCount={10} />)
    await userEvent.click(screen.getByText("Favorites"))
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({ favorites_only: true, status: "" })
    )
  })

  it("hides status tabs when favorites_only is active", () => {
    renderFilterBar({ favorites_only: true })
    expect(screen.queryByText("Backlog")).not.toBeInTheDocument()
  })

  it("respects visibleStatuses prop to filter tabs", () => {
    render(
      <FilterBar
        filters={defaultFilters}
        onChange={vi.fn()}
        totalCount={10}
        visibleStatuses={["playing", "played"]}
      />
    )
    expect(screen.getByText("Playing")).toBeInTheDocument()
    expect(screen.getByText("Played")).toBeInTheDocument()
    expect(screen.queryByText("Backlog")).not.toBeInTheDocument()
    expect(screen.queryByText("Paused")).not.toBeInTheDocument()
  })

  it("calls onChange with sort_by when sort changed", async () => {
    const onChange = vi.fn()
    render(<FilterBar filters={defaultFilters} onChange={onChange} totalCount={10} />)
    const select = screen.getByRole("combobox")
    await userEvent.selectOptions(select, "name")
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ sort_by: "name" }))
  })
})
