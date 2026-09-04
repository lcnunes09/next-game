/**
 * Unit tests for LearnedPreferencesTab — the Insights "What I've Learned"
 * tab. Covers every real signal section (play history, ratings, questionnaire,
 * feedback), each section's independent sparse-data note, and the
 * loading/error/retry discipline shared with the other Insights tabs.
 */
import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import LearnedPreferencesTab from "@/components/LearnedPreferencesTab"
import type { TasteProfileRead } from "@/types"

const mockGetTasteProfile = vi.fn()

vi.mock("@/lib/api", () => ({
  getTasteProfile: (...args: unknown[]) => mockGetTasteProfile(...args),
}))

function makeTasteProfile(overrides: Partial<TasteProfileRead> = {}): TasteProfileRead {
  return {
    play_history: {
      top_genres: [
        { name: "RPG", weight: 0.8 },
        { name: "Strategy", weight: 0.4 },
      ],
      top_themes: [{ name: "Fantasy", weight: 0.6 }],
      games_considered: 12,
      note: "Based on 12 game(s) you've played, weighted by playtime, rating, and status.",
    },
    ratings: {
      rated_count: 4,
      avg_rating: 7.5,
      reviews_written: 2,
      would_recommend_count: 1,
      would_not_recommend_count: 1,
      note: "From 4 rating(s) and 2 review(s).",
    },
    questionnaire: {
      completed: true,
      completed_at: "2026-01-01T00:00:00Z",
      answers: [
        {
          question_id: "q2_game_length",
          question_text: "How long do you typically like your games to be?",
          answer_display: "Long (20-50 hours) - I want depth",
          used_in_matching: true,
        },
        {
          question_id: "q1_gameplay_preference",
          question_text: "What type of gameplay do you prefer? (Select all that apply)",
          answer_display: "Exploration and discovery",
          used_in_matching: false,
        },
      ],
      note: "From your questionnaire, answered 2 question(s).",
    },
    feedback: {
      total_likes: 10,
      total_dislikes: 5,
      liked_genres: [
        { genre: "RPG", count: 5 },
        { genre: "Action", count: 3 },
      ],
      disliked_genres: [{ genre: "Sports", count: 2 }],
      liked_developers: [{ developer: "FromSoftware", count: 3 }],
      disliked_developers: [],
      avg_liked_length: 30.5,
    },
    taste_description: "story-driven RPGs with a strong sense of place",
    ...overrides,
  }
}

describe("LearnedPreferencesTab", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockGetTasteProfile.mockResolvedValue(makeTasteProfile())
  })

  it("shows loading skeletons initially", () => {
    mockGetTasteProfile.mockReturnValue(new Promise(() => {}))
    const { container } = render(<LearnedPreferencesTab />)
    expect(container.querySelectorAll(".skeleton-shimmer").length).toBeGreaterThan(0)
  })

  it("renders every section with real data once loaded", async () => {
    render(<LearnedPreferencesTab />)

    await waitFor(() => {
      expect(screen.getByText("From Your Play History")).toBeInTheDocument()
    })
    expect(screen.getByText("From Your Ratings & Reviews")).toBeInTheDocument()
    expect(screen.getByText("From Your Questionnaire")).toBeInTheDocument()
    expect(screen.getByText("From Your Likes & Dislikes")).toBeInTheDocument()
  })

  it("shows the taste_description quote block when set", async () => {
    render(<LearnedPreferencesTab />)
    await waitFor(() => {
      expect(screen.getByText("story-driven RPGs with a strong sense of place")).toBeInTheDocument()
    })
  })

  it("omits the taste_description block when not set", async () => {
    mockGetTasteProfile.mockResolvedValue(makeTasteProfile({ taste_description: null }))
    render(<LearnedPreferencesTab />)
    await waitFor(() => {
      expect(screen.getByText("From Your Play History")).toBeInTheDocument()
    })
    expect(screen.queryByText("Your stated taste")).not.toBeInTheDocument()
  })

  describe("play history section", () => {
    it("renders genre and theme bars from real weights", async () => {
      render(<LearnedPreferencesTab />)
      await waitFor(() => {
        // "RPG" also appears in the feedback section's liked-genres list —
        // this fixture deliberately overlaps both, so assert presence, not uniqueness.
        expect(screen.getAllByText("RPG").length).toBeGreaterThan(0)
      })
      expect(screen.getByText("Strategy")).toBeInTheDocument()
      expect(screen.getByText("Fantasy")).toBeInTheDocument()
    })

    it("shows a call-to-action note when no games have been played", async () => {
      mockGetTasteProfile.mockResolvedValue(makeTasteProfile({
        play_history: { top_genres: [], top_themes: [], games_considered: 0, note: "Play some games to build this up." },
      }))
      render(<LearnedPreferencesTab />)
      await waitFor(() => {
        expect(screen.getByText("Play some games to build this up.")).toBeInTheDocument()
      })
    })

    it("carries the full name via title so a long genre/theme name is never lost to truncation", async () => {
      mockGetTasteProfile.mockResolvedValue(makeTasteProfile({
        play_history: {
          top_genres: [{ name: "Hack and slash/Beat 'em up", weight: 0.8 }],
          top_themes: [],
          games_considered: 3,
          note: "Based on 3 game(s) you've played, weighted by playtime, rating, and status.",
        },
      }))
      render(<LearnedPreferencesTab />)
      await waitFor(() => {
        expect(screen.getByText("Hack and slash/Beat 'em up")).toHaveAttribute("title", "Hack and slash/Beat 'em up")
      })
    })
  })

  describe("ratings section", () => {
    it("renders rated count, avg rating, and review counts", async () => {
      render(<LearnedPreferencesTab />)
      await waitFor(() => {
        expect(screen.getByText("Games Rated")).toBeInTheDocument()
      })
      expect(screen.getByText("avg 7.5/10")).toBeInTheDocument()
      expect(screen.getByText("Reviews Written")).toBeInTheDocument()
      expect(screen.getByText("1/2")).toBeInTheDocument()
    })

    it("shows a call-to-action note when nothing rated or reviewed", async () => {
      mockGetTasteProfile.mockResolvedValue(makeTasteProfile({
        ratings: {
          rated_count: 0, avg_rating: null, reviews_written: 0,
          would_recommend_count: 0, would_not_recommend_count: 0,
          note: "Rate a few games or write a review to add this signal.",
        },
      }))
      render(<LearnedPreferencesTab />)
      await waitFor(() => {
        expect(screen.getByText("Rate a few games or write a review to add this signal.")).toBeInTheDocument()
      })
    })
  })

  describe("questionnaire section", () => {
    it("renders each answered question with its display text", async () => {
      render(<LearnedPreferencesTab />)
      await waitFor(() => {
        expect(screen.getByText("How long do you typically like your games to be?")).toBeInTheDocument()
      })
      expect(screen.getByText("Long (20-50 hours) - I want depth")).toBeInTheDocument()
    })

    it("marks a not-used-in-matching answer with an honest inline note", async () => {
      render(<LearnedPreferencesTab />)
      await waitFor(() => {
        expect(screen.getByText("What type of gameplay do you prefer? (Select all that apply)")).toBeInTheDocument()
      })
      expect(screen.getByText("Not yet factored into recommendations")).toBeInTheDocument()
    })

    it("does not show the not-used note on an answer that is used in matching", async () => {
      render(<LearnedPreferencesTab />)
      await waitFor(() => {
        expect(screen.getByText("How long do you typically like your games to be?")).toBeInTheDocument()
      })
      // Only one of the two fixture answers is unused — exactly one note should render.
      expect(screen.getAllByText("Not yet factored into recommendations")).toHaveLength(1)
    })

    it("shows an incomplete-state note linking to Settings", async () => {
      mockGetTasteProfile.mockResolvedValue(makeTasteProfile({
        questionnaire: { completed: false, completed_at: null, answers: [], note: "Complete the taste questionnaire in Settings to add this signal." },
      }))
      render(<LearnedPreferencesTab />)
      await waitFor(() => {
        expect(screen.getByText("Complete the taste questionnaire in Settings to add this signal.")).toBeInTheDocument()
      })
      expect(screen.getByRole("link", { name: /edit in settings/i })).toHaveAttribute("href", "/settings?tab=profile")
    })
  })

  describe("feedback section (existing likes/dislikes content)", () => {
    it("displays top liked and disliked genres", async () => {
      render(<LearnedPreferencesTab />)
      await waitFor(() => {
        expect(screen.getByText("Genres You Like")).toBeInTheDocument()
      })
      expect(screen.getByText("Sports")).toBeInTheDocument()
    })

    it("shows a call-to-action note when there is no feedback at all", async () => {
      mockGetTasteProfile.mockResolvedValue(makeTasteProfile({
        feedback: {
          total_likes: 0, total_dislikes: 0, liked_genres: [], disliked_genres: [],
          liked_developers: [], disliked_developers: [],
        },
      }))
      render(<LearnedPreferencesTab />)
      await waitFor(() => {
        expect(screen.getByText(/No feedback data yet/i)).toBeInTheDocument()
      })
    })
  })

  it("shows a distinct error state on a genuine fetch failure, not the empty-data copy", async () => {
    mockGetTasteProfile.mockRejectedValue(new Error("API Error"))
    render(<LearnedPreferencesTab />)

    await waitFor(() => {
      expect(screen.getByText("Couldn't load your learned preferences")).toBeInTheDocument()
    })
    expect(screen.queryByText(/no feedback data yet/i)).not.toBeInTheDocument()
  })

  it("retries the fetch when Try again is clicked on the error state", async () => {
    mockGetTasteProfile.mockRejectedValueOnce(new Error("API Error"))
    const user = userEvent.setup()
    render(<LearnedPreferencesTab />)

    await waitFor(() => {
      expect(screen.getByText("Couldn't load your learned preferences")).toBeInTheDocument()
    })

    mockGetTasteProfile.mockResolvedValueOnce(makeTasteProfile())
    await user.click(screen.getByRole("button", { name: /try again/i }))

    await waitFor(() => {
      expect(screen.getByText("From Your Play History")).toBeInTheDocument()
    })
  })
})
