/**
 * Unit tests for HowItWorksTab component
 */
import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import HowItWorksTab from "@/components/HowItWorksTab"

describe("HowItWorksTab", () => {
  it("renders the main heading", () => {
    render(<HowItWorksTab />)
    expect(screen.getByText("How Your Recommendations Work")).toBeInTheDocument()
  })

  it("shows technical details toggle button", () => {
    render(<HowItWorksTab />)
    expect(screen.getByRole("button", { name: /show technical details/i })).toBeInTheDocument()
  })

  it("toggles technical details when button is clicked", async () => {
    const user = userEvent.setup()
    render(<HowItWorksTab />)
    
    const toggleButton = screen.getByRole("button", { name: /show technical details/i })
    
    // Initially hidden - check for specific technical content
    expect(screen.queryByText(/StandardScaler/i)).not.toBeInTheDocument()
    
    // Click to show
    await user.click(toggleButton)
    expect(screen.getByText(/StandardScaler/i)).toBeInTheDocument()
    expect(screen.getByRole("button", { name: /hide technical details/i })).toBeInTheDocument()
    
    // Click to hide
    const hideButton = screen.getByRole("button", { name: /hide technical details/i })
    await user.click(hideButton)
    expect(screen.queryByText(/StandardScaler/i)).not.toBeInTheDocument()
  })

  it("displays taste fit explanation", () => {
    render(<HowItWorksTab />)
    expect(screen.getAllByText(/Taste fit/i).length).toBeGreaterThan(0)
    expect(screen.getByText(/How close is this to games I actually play/i)).toBeInTheDocument()
  })

  it("displays strength score explanation", () => {
    render(<HowItWorksTab />)
    expect(screen.getByText(/Strength Score/i)).toBeInTheDocument()
    expect(screen.getByText(/How confident are we this is good/i)).toBeInTheDocument()
  })

  it("displays diversity badges information", () => {
    render(<HowItWorksTab />)
    expect(screen.getByText(/Diversity Badges/i)).toBeInTheDocument()
    const familiarElements = screen.getAllByText(/Familiar/i)
    const newTerritoryElements = screen.getAllByText(/New territory/i)
    const hiddenGemElements = screen.getAllByText(/Hidden gem/i)
    expect(familiarElements.length).toBeGreaterThan(0)
    expect(newTerritoryElements.length).toBeGreaterThan(0)
    expect(hiddenGemElements.length).toBeGreaterThan(0)
  })

  it("displays action impact table exactly once, with no fabricated point weights", () => {
    render(<HowItWorksTab />)
    expect(screen.getAllByText(/^Like a recommendation$/i).length).toBe(1)
    expect(screen.queryByText(/\+5/)).not.toBeInTheDocument()
    expect(screen.getByText(/These aren't fixed point values/i)).toBeInTheDocument()
  })

  it("lists the real 11 learned-ranker features, not the old wrong count of 7", async () => {
    const user = userEvent.setup()
    render(<HowItWorksTab />)

    await user.click(screen.getByRole("button", { name: /show technical details/i }))

    expect(screen.getByText(/Features \(11\):/i)).toBeInTheDocument()
    expect(
      screen.getByText(
        /genre_match, theme_match, questionnaire_match, liked_genre_overlap, disliked_genre_overlap, liked_same_dev, disliked_same_dev, popularity, sentiment, igdb_rating, hltb_main/
      )
    ).toBeInTheDocument()
  })
})
