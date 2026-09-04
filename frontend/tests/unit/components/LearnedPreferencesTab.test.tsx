/**
 * Unit tests for LearnedPreferencesTab — the Insights "What I've Learned"
 * tab. Covers every inferred-signal section (play history, questionnaire),
 * each section's independent sparse-data note, and the loading/error/retry
 * discipline shared with the other Insights tabs. Explicit feedback
 * (likes/dislikes) and personal ratings/reviews both live on Feedback
 * History instead — see FeedbackHistoryTab.test.tsx.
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
        { name: "RPG", example_games: ["Elden Ring", "Disco Elysium"] },
        { name: "Strategy", example_games: ["Into the Breach"] },
      ],
      top_themes: [{ name: "Fantasy", example_games: ["Elden Ring"] }],
      games_considered: 12,
      note: "Based on 12 game(s) you've played, weighted by playtime, rating, and status.",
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
    expect(screen.getByText("From Your Questionnaire")).toBeInTheDocument()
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
    it("renders ranked genres and themes with the real games behind each one", async () => {
      render(<LearnedPreferencesTab />)
      await waitFor(() => {
        expect(screen.getByText("RPG")).toBeInTheDocument()
      })
      expect(screen.getByText("Elden Ring, Disco Elysium")).toBeInTheDocument()
      expect(screen.getByText("Strategy")).toBeInTheDocument()
      expect(screen.getByText("Into the Breach")).toBeInTheDocument()
      expect(screen.getByText("Fantasy")).toBeInTheDocument()
    })

    it("never shows a bare number or percentage as the reason for a ranking", async () => {
      render(<LearnedPreferencesTab />)
      await waitFor(() => {
        expect(screen.getByText("RPG")).toBeInTheDocument()
      })
      expect(screen.queryByRole("progressbar")).not.toBeInTheDocument()
      expect(screen.queryByText(/%/)).not.toBeInTheDocument()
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

    it("carries the full example-games list via title so it's never lost to truncation", async () => {
      const examples = ["A Very Long Game Title Indeed", "Another Fairly Long One Too", "Third Game Also Long"]
      mockGetTasteProfile.mockResolvedValue(makeTasteProfile({
        play_history: {
          top_genres: [{ name: "Hack and slash/Beat 'em up", example_games: examples }],
          top_themes: [],
          games_considered: 3,
          note: "Based on 3 game(s) you've played, weighted by playtime, rating, and status.",
        },
      }))
      render(<LearnedPreferencesTab />)
      await waitFor(() => {
        expect(screen.getByText("Hack and slash/Beat 'em up")).toBeInTheDocument()
      })
      expect(screen.getByText(examples.join(", "))).toHaveAttribute("title", examples.join(", "))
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

  it("shows a distinct error state on a genuine fetch failure, not the empty-data copy", async () => {
    mockGetTasteProfile.mockRejectedValue(new Error("API Error"))
    render(<LearnedPreferencesTab />)

    await waitFor(() => {
      expect(screen.getByText("Couldn't load your learned preferences")).toBeInTheDocument()
    })
    expect(screen.queryByText(/play some games/i)).not.toBeInTheDocument()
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
