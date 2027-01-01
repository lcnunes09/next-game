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
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { FilterBar, type FilterState } from "@/components/FilterBar"
import { PLATFORM_CONFIG, type PlatformConfig } from "@/lib/platforms"

const defaultFilters: FilterState = {
  search: "",
  status: "",
  sort_by: "last_played",
  favorites_only: false,
  trophy_hunt_only: false,
  platform: "",
}

function renderFilterBar(
  overrides: Partial<FilterState> = {},
  onChange = vi.fn(),
  total = 42,
  platforms: PlatformConfig[] = [],
) {
  const filters = { ...defaultFilters, ...overrides }
  return {
    onChange,
    ...render(
      <FilterBar
        filters={filters}
        onChange={onChange}
        totalCount={total}
        availablePlatforms={platforms}
      />,
    ),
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

  it("puts the game count on its own line on narrow screens instead of wedging it between the status pills", () => {
    renderFilterBar({}, vi.fn(), 123)
    expect(screen.getByText("123 games").parentElement).toHaveClass("flex-col", "sm:flex-row")
  })

  it("makes the search, sort and favourites controls 44px touch targets below md", () => {
    renderFilterBar()
    expect(screen.getByRole("button", { name: /Favorites/ })).toHaveClass("max-md:min-h-11")
    const sort = screen.getByRole("combobox", { name: "Sort games" })
    expect(sort).toHaveClass("max-md:self-stretch")
    expect(sort.parentElement).toHaveClass("max-md:min-h-11", "max-md:py-0")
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
    expect(screen.getByRole("button", { name: /clear/i })).toBeInTheDocument()
  })

  it("clears search when X button clicked", async () => {
    const onChange = vi.fn()
    render(<FilterBar filters={{ ...defaultFilters, search: "Witcher" }} onChange={onChange} totalCount={5} />)
    const clearBtn = screen.getByRole("button", { name: /clear/i })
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

  describe("the platform filter", () => {
    const steamAndXbox = PLATFORM_CONFIG.filter((p) => p.value !== "playstation")

    it("is hidden when only one platform is linked", () => {
      // A row with a single choice is not a choice.
      renderFilterBar({}, vi.fn(), 42, [PLATFORM_CONFIG[0]])

      expect(screen.queryByText("Platform")).not.toBeInTheDocument()
    })

    it("is hidden when no platforms are known", () => {
      renderFilterBar()

      expect(screen.queryByText("Platform")).not.toBeInTheDocument()
    })

    it("offers each linked platform once two exist", () => {
      renderFilterBar({}, vi.fn(), 42, steamAndXbox)

      expect(screen.getByText("Platform")).toBeInTheDocument()
      expect(screen.getByRole("button", { name: "Steam" })).toBeInTheDocument()
      expect(screen.getByRole("button", { name: "Xbox" })).toBeInTheDocument()
    })

    it("puts the logo before the label on each platform tab", () => {
      renderFilterBar({}, vi.fn(), 42, steamAndXbox)

      const tab = screen.getByRole("button", { name: "Xbox" })
      expect(tab.querySelector("svg path")?.getAttribute("d")).toBe(PLATFORM_CONFIG.find((p) => p.value === "xbox")?.icon)
      expect(tab).toHaveTextContent("Xbox")
    })

    it("leaves a tab without a logo, such as a subscription, as text", () => {
      const sub = { value: "gamepass", label: "Game Pass", activeClass: "x" }
      renderFilterBar({}, vi.fn(), 42, [...steamAndXbox, sub] as PlatformConfig[])

      expect(screen.getByRole("button", { name: "Game Pass" }).querySelector("svg")).toBeNull()
    })

    it("reports the chosen platform", async () => {
      const user = userEvent.setup()
      const { onChange } = renderFilterBar({}, vi.fn(), 42, steamAndXbox)

      await user.click(screen.getByRole("button", { name: "Xbox" }))

      expect(onChange).toHaveBeenCalledWith(
        expect.objectContaining({ platform: "xbox" }),
      )
    })

    it("clears back to every platform", async () => {
      const user = userEvent.setup()
      const { onChange } = renderFilterBar({ platform: "xbox" }, vi.fn(), 42, steamAndXbox)

      await user.click(screen.getByRole("button", { name: "All platforms" }))

      expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ platform: "" }))
    })

    it("marks the active platform for assistive tech", () => {
      renderFilterBar({ platform: "xbox" }, vi.fn(), 42, steamAndXbox)

      expect(screen.getByRole("button", { name: "Xbox" })).toHaveAttribute(
        "aria-pressed",
        "true",
      )
      expect(screen.getByRole("button", { name: "Steam" })).toHaveAttribute(
        "aria-pressed",
        "false",
      )
    })

    it("does not collide with the status row's All button", () => {
      renderFilterBar({}, vi.fn(), 42, steamAndXbox)

      expect(screen.getByRole("button", { name: "All platforms" })).toBeInTheDocument()
      expect(screen.getByRole("button", { name: "All" })).toBeInTheDocument()
    })
  })

  describe("Actively Playing tab", () => {
    it("renders Actively Playing with its count and emits status='active'", async () => {
      const onChange = vi.fn()
      render(
        <FilterBar
          filters={defaultFilters}
          onChange={onChange}
          totalCount={42}
          activeCount={5}
        />,
      )
      const tab = screen.getByRole("button", { name: /Actively Playing/i })
      expect(tab).toHaveTextContent("5")
      await userEvent.click(tab)
      expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ status: "active" }))
    })

    it("hides Actively Playing when excluded from visibleStatuses", () => {
      render(
        <FilterBar
          filters={defaultFilters}
          onChange={vi.fn()}
          totalCount={42}
          visibleStatuses={["playing", "backlog"]}
        />,
      )
      expect(screen.queryByRole("button", { name: /Actively Playing/i })).not.toBeInTheDocument()
      expect(screen.getByRole("button", { name: "Playing" })).toBeInTheDocument()
    })
  })

  describe("Trophy Hunt filter pill", () => {
    it("renders Trophy Hunt pill beside Favorites with count and toggles trophy_hunt_only", async () => {
      const user = userEvent.setup()
      const onChange = vi.fn()
      render(
        <FilterBar
          filters={defaultFilters}
          onChange={onChange}
          totalCount={42}
          trophyHuntCount={3}
        />,
      )
      const favBtn = screen.getByRole("button", { name: /Favorites/i })
      const huntBtn = screen.getByRole("button", { name: /Trophy Hunt/i })
      expect(huntBtn).toHaveTextContent("3")
      expect(huntBtn).toHaveAttribute("aria-pressed", "false")
      expect(favBtn.compareDocumentPosition(huntBtn) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()

      await user.click(huntBtn)
      expect(onChange).toHaveBeenCalledWith(
        expect.objectContaining({ trophy_hunt_only: true, status: "" }),
      )
    })

    it("hides status tabs and marks aria-pressed when trophy_hunt_only is active", () => {
      render(
        <FilterBar
          filters={{ ...defaultFilters, trophy_hunt_only: true }}
          onChange={vi.fn()}
          totalCount={3}
          trophyHuntCount={3}
        />,
      )
      expect(screen.getByRole("button", { name: /Trophy Hunt/i })).toHaveAttribute(
        "aria-pressed",
        "true",
      )
      expect(screen.queryByText("Backlog")).not.toBeInTheDocument()
    })
  })
})
