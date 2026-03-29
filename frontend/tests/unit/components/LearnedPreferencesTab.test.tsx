/**
 * Unit tests for LearnedPreferencesTab component
 */
import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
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

  it("shows loading state initially", () => {
    render(<LearnedPreferencesTab steamId="76561198000000001" />)
    expect(screen.getByText(/Loading preferences/i)).toBeInTheDocument()
  })

  it("loads and displays feedback stats", async () => {
    render(<LearnedPreferencesTab steamId="76561198000000001" />)
    
    await waitFor(() => {
      expect(mockGetFeedbackStats).toHaveBeenCalledWith("76561198000000001")
    })
    
    await waitFor(() => {
      expect(screen.getByText("10")).toBeInTheDocument()
      expect(screen.getByText("5")).toBeInTheDocument()
      expect(screen.getByText("Games Liked")).toBeInTheDocument()
      expect(screen.getByText("Games Disliked")).toBeInTheDocument()
    })
  })

  it("displays top liked genres", async () => {
    render(<LearnedPreferencesTab steamId="76561198000000001" />)
    
    await waitFor(() => {
      expect(screen.getByText("RPG")).toBeInTheDocument()
      expect(screen.getByText("Action")).toBeInTheDocument()
    })
  })

  it("displays top disliked genres", async () => {
    render(<LearnedPreferencesTab steamId="76561198000000001" />)
    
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
    
    render(<LearnedPreferencesTab steamId="76561198000000001" />)
    
    await waitFor(() => {
      expect(screen.getByText(/No feedback data yet/i)).toBeInTheDocument()
    })
  })

  it("handles API error gracefully", async () => {
    mockGetFeedbackStats.mockRejectedValue(new Error("API Error"))
    render(<LearnedPreferencesTab steamId="76561198000000001" />)
    
    await waitFor(() => {
      expect(mockGetFeedbackStats).toHaveBeenCalled()
    })
  })
})
