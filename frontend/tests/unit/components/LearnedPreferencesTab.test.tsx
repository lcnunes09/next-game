/**
 * Unit tests for LearnedPreferencesTab component
 */
import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import LearnedPreferencesTab from "@/components/LearnedPreferencesTab"
import type { FeedbackStats } from "@/lib/api"

const mockGetFeedbackStats = vi.fn()

vi.mock("@/lib/api", () => ({
  getFeedbackStats: (...args: unknown[]) => mockGetFeedbackStats(...args),
}))

const mockStats: FeedbackStats = {
  total_likes: 10,
  total_dislikes: 5,
  liked_genres: [
    { genre: "RPG", count: 5 },
    { genre: "Action", count: 3 },
  ],
  disliked_genres: [
    { genre: "Sports", count: 2 },
  ],
  liked_developers: [
    { developer: "FromSoftware", count: 3 },
  ],
  disliked_developers: [],
  avg_liked_length: 30.5,
}

describe("LearnedPreferencesTab", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockGetFeedbackStats.mockResolvedValue(mockStats)
  })

  it("shows loading skeletons initially", () => {
    mockGetFeedbackStats.mockReturnValue(new Promise(() => {}))
    const { container } = render(<LearnedPreferencesTab />)
    expect(container.querySelectorAll(".skeleton-shimmer").length).toBeGreaterThan(0)
  })

  it("loads and displays feedback stats", async () => {
    render(<LearnedPreferencesTab />)
    
    await waitFor(() => {
      expect(mockGetFeedbackStats).toHaveBeenCalledWith()
    })
    
    await waitFor(() => {
      expect(screen.getByText("10")).toBeInTheDocument()
      expect(screen.getByText("5")).toBeInTheDocument()
      expect(screen.getByText("Games Liked")).toBeInTheDocument()
      expect(screen.getByText("Games Disliked")).toBeInTheDocument()
    })
  })

  it("displays top liked genres", async () => {
    render(<LearnedPreferencesTab />)
    
    await waitFor(() => {
      expect(screen.getByText("RPG")).toBeInTheDocument()
      expect(screen.getByText("Action")).toBeInTheDocument()
    })
  })

  it("displays top disliked genres", async () => {
    render(<LearnedPreferencesTab />)
    
    await waitFor(() => {
      expect(screen.getByText("Sports")).toBeInTheDocument()
    })
  })

  it("shows empty state when no feedback exists", async () => {
    mockGetFeedbackStats.mockResolvedValue({
      total_likes: 0,
      total_dislikes: 0,
      liked_genres: [],
      disliked_genres: [],
      liked_developers: [],
      disliked_developers: [],
    })
    
    render(<LearnedPreferencesTab />)
    
    await waitFor(() => {
      expect(screen.getByText(/No feedback data yet/i)).toBeInTheDocument()
    })
  })

  it("shows a distinct error state on a genuine fetch failure, not the empty-data copy", async () => {
    mockGetFeedbackStats.mockRejectedValue(new Error("API Error"))
    render(<LearnedPreferencesTab />)

    await waitFor(() => {
      expect(screen.getByText("Couldn't load your learned preferences")).toBeInTheDocument()
    })
    expect(screen.queryByText(/no feedback data yet/i)).not.toBeInTheDocument()
  })

  it("retries the fetch when Try again is clicked on the error state", async () => {
    mockGetFeedbackStats.mockRejectedValueOnce(new Error("API Error"))
    const user = userEvent.setup()
    render(<LearnedPreferencesTab />)

    await waitFor(() => {
      expect(screen.getByText("Couldn't load your learned preferences")).toBeInTheDocument()
    })

    mockGetFeedbackStats.mockResolvedValueOnce(mockStats)
    await user.click(screen.getByRole("button", { name: /try again/i }))

    await waitFor(() => {
      expect(screen.getByText("Games Liked")).toBeInTheDocument()
    })
  })
})
