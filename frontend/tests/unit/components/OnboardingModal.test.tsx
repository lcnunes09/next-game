import { describe, it, expect, vi, beforeAll, afterEach, afterAll } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { HttpResponse } from "msw"
import { setupServer } from "msw/node"
import { mswGet } from "../../mocks/msw-handlers"
import { OnboardingModal } from "@/components/OnboardingModal"
import type { UserGame } from "@/types"

const mockUserGames: UserGame[] = [
  {
    id: 1,
    playtime_minutes: 300,
    playtime_2weeks: 60,
    achievement_count: 10,
    achievement_unlocked: 5,
    achievement_score: 0.5,
    status: "playing",
    status_locked: false,
    is_favorite: false,
    hidden: false,
    personal_rating: null,
    notes: null,
    last_played: null,
    game: {
      id: 1,
      steam_appid: 570,
      igdb_id: null,
      name: "Dota 2",
      header_image: "https://example.com/dota2.jpg",
      capsule_image: null,
      genres: ["MOBA"],
      themes: [],
      game_modes: [],
      player_perspectives: [],
      igdb_rating: 85,
      igdb_rating_count: 1000,
      igdb_aggregated_rating: null,
      developer: "Valve",
      publisher: null,
      release_year: 2013,
      description: "A MOBA game",
      igdb_enriched_at: "2024-01-01T00:00:00Z",
      hltb_enriched_at: null,
      hltb_main: null,
      hltb_extra: null,
      hltb_completionist: null,
      steam_tags: null,
    },
  },
]

const mockQuestionnaire = {
  questions: [
    {
      id: "q1_gameplay_preference",
      text: "What type of gameplay do you prefer?",
      type: "single_choice",
      options: ["Story-driven", "Action-focused", "Strategy-focused"],
    },
    {
      id: "q2_genres",
      text: "What genres do you enjoy?",
      type: "multiple_choice",
      options: ["Action", "RPG", "Strategy"],
    },
    {
      id: "q3_graphics",
      text: "How important are graphics?",
      type: "scale",
      min_value: 1,
      max_value: 5,
    },
  ],
}

const emptyTastePreview = { genres: [], themes: [], has_play_history: false }

const server = setupServer(
  mswGet("profile/questionnaire", () => {
    return HttpResponse.json(mockQuestionnaire)
  }),
  mswGet("profile/taste-preview", () => {
    return HttpResponse.json(emptyTastePreview)
  })
)

beforeAll(() => server.listen())
afterEach(() => server.resetHandlers())
afterAll(() => server.close())

describe("OnboardingModal", () => {

  it("renders modal when open", async () => {
    render(
      <OnboardingModal
        isOpen={true}
        onClose={() => {}}
        onComplete={() => {}}
        userGames={mockUserGames}
      />
    )

    await waitFor(() => {
      expect(screen.getByText("Welcome to NextGame")).toBeInTheDocument()
    })
  })

  it("fetches questionnaire on mount", async () => {
    render(
      <OnboardingModal
        isOpen={true}
        onClose={() => {}}
        onComplete={() => {}}
        userGames={mockUserGames}
      />
    )

    await waitFor(() => {
      expect(screen.getByText(/Step 1: Taste Questionnaire/)).toBeInTheDocument()
    })
  })

  it("shows step 1 questionnaire by default", async () => {
    render(
      <OnboardingModal
        isOpen={true}
        onClose={() => {}}
        onComplete={() => {}}
        userGames={mockUserGames}
      />
    )

    await waitFor(() => {
      expect(screen.getByText(/Step 1: Taste Questionnaire/)).toBeInTheDocument()
    })
  })

  it("allows selecting single choice option", async () => {
    const user = userEvent.setup()
    render(
      <OnboardingModal
        isOpen={true}
        onClose={() => {}}
        onComplete={() => {}}
        userGames={mockUserGames}
      />
    )

    await waitFor(() => {
      expect(screen.getByText("Story-driven")).toBeInTheDocument()
    })

    const option = screen.getByText("Story-driven")
    await user.click(option)

    expect(option.closest("button")).toHaveClass("border-purple-500")
  })

  it("allows selecting multiple choice options", async () => {
    const user = userEvent.setup()
    render(
      <OnboardingModal
        isOpen={true}
        onClose={() => {}}
        onComplete={() => {}}
        userGames={mockUserGames}
      />
    )

    await waitFor(() => {
      expect(screen.getByText("Action")).toBeInTheDocument()
    })

    const action = screen.getByText("Action")
    const rpg = screen.getByText("RPG")

    await user.click(action)
    await user.click(rpg)

    expect(action.closest("button")).toHaveClass("border-purple-500")
    expect(rpg.closest("button")).toHaveClass("border-purple-500")
  })

  it("pre-checks inferred genres and shows the confirm copy for q5_genres", async () => {
    server.use(
      mswGet("profile/questionnaire", () =>
        HttpResponse.json({
          questions: [
            {
              id: "q5_genres",
              text: "Which genres do you enjoy?",
              type: "multiple_choice",
              options: ["Action", "RPG", "Strategy"],
            },
          ],
        })
      ),
      mswGet("profile/taste-preview", () =>
        HttpResponse.json({
          genres: [
            { name: "Role-playing (RPG)", score: 8.4, suggested: true },
            { name: "Shooter", score: -1.2, suggested: false },
          ],
          themes: [],
          has_play_history: true,
        })
      )
    )

    render(
      <OnboardingModal
        isOpen={true}
        onClose={() => {}}
        onComplete={() => {}}
        userGames={mockUserGames}
      />
    )

    await waitFor(() => {
      expect(screen.getByText(/Based on what you've played/)).toBeInTheDocument()
    })

    // Pre-checking happens in a separate effect (after both the questions
    // and taste-preview fetches resolve), one render tick after the confirm
    // copy itself appears — wait for the checked class, not just the copy.
    await waitFor(() => {
      expect(screen.getByText("Role-playing (RPG)").closest("button")).toHaveClass("border-purple-500")
    })
    expect(screen.getByText("Shooter").closest("button")).not.toHaveClass("border-purple-500")
  })

  it("calls onClose when skip button is clicked", async () => {
    let closeCalled = false
    const user = userEvent.setup()

    render(
      <OnboardingModal
        isOpen={true}
        onClose={() => { closeCalled = true }}
        onComplete={() => {}}
        userGames={mockUserGames}
      />
    )

    await waitFor(() => {
      expect(screen.getByText("Skip for now")).toBeInTheDocument()
    })

    await user.click(screen.getByText("Skip for now"))
    expect(closeCalled).toBe(true)
  })

  it("does not render when isOpen is false", () => {
    const { container } = render(
      <OnboardingModal
        isOpen={false}
        onClose={() => {}}
        onComplete={() => {}}
        userGames={mockUserGames}
      />
    )

    expect(container.firstChild).toBeNull()
  })

  it("advances to step 2 when all questions answered and Next clicked", async () => {
    const user = userEvent.setup()
    render(
      <OnboardingModal
        isOpen={true}
        onClose={() => {}}
        onComplete={() => {}}
        userGames={mockUserGames}
      />
    )

    await waitFor(() => {
      expect(screen.getByText("Story-driven")).toBeInTheDocument()
    })

    await user.click(screen.getByText("Story-driven"))
    await user.click(screen.getByText("Action"))
    await user.click(screen.getByRole("button", { name: "1" })) // scale

    await user.click(screen.getByRole("button", { name: /next/i }))

    await waitFor(() => {
      expect(screen.getByText(/Step 2: Pick Your Favorites/)).toBeInTheDocument()
    })
  })

  it("advances to step 3 when game selected and Next clicked", async () => {
    const user = userEvent.setup()
    render(
      <OnboardingModal
        isOpen={true}
        onClose={() => {}}
        onComplete={() => {}}
        userGames={mockUserGames}
      />
    )

    await waitFor(() => expect(screen.getByText("Story-driven")).toBeInTheDocument())
    await user.click(screen.getByText("Story-driven"))
    await user.click(screen.getByText("Action"))
    await user.click(screen.getByRole("button", { name: "1" }))
    await user.click(screen.getByRole("button", { name: /next/i }))

    await waitFor(() => expect(screen.getByText("Dota 2")).toBeInTheDocument())
    await user.click(screen.getByText("Dota 2"))
    await user.click(screen.getByRole("button", { name: /next/i }))

    await waitFor(() => {
      expect(screen.getByText(/Step 3: Describe Your Taste/)).toBeInTheDocument()
    })
  })

  it("calls onComplete with data when Complete clicked", async () => {
    const user = userEvent.setup()
    const onComplete = vi.fn()
    render(
      <OnboardingModal
        isOpen={true}
        onClose={() => {}}
        onComplete={onComplete}
        userGames={mockUserGames}
      />
    )

    await waitFor(() => expect(screen.getByText("Story-driven")).toBeInTheDocument())
    await user.click(screen.getByText("Story-driven"))
    await user.click(screen.getByText("Action"))
    await user.click(screen.getByRole("button", { name: "1" }))
    await user.click(screen.getByRole("button", { name: /next/i }))

    await waitFor(() => expect(screen.getByText("Dota 2")).toBeInTheDocument())
    await user.click(screen.getByText("Dota 2"))
    await user.click(screen.getByRole("button", { name: /next/i }))

    await waitFor(() => expect(screen.getByText(/Step 3: Describe Your Taste/)).toBeInTheDocument())
    await user.click(screen.getByRole("button", { name: /complete/i }))

    expect(onComplete).toHaveBeenCalledWith(
      expect.objectContaining({
        questionnaireResponses: expect.any(Object),
        selectedGames: [1],
        tasteDescription: "",
      })
    )
  })

  it("handleBack returns to previous step", async () => {
    const user = userEvent.setup()
    render(
      <OnboardingModal
        isOpen={true}
        onClose={() => {}}
        onComplete={() => {}}
        userGames={mockUserGames}
      />
    )

    await waitFor(() => expect(screen.getByText("Story-driven")).toBeInTheDocument())
    await user.click(screen.getByText("Story-driven"))
    await user.click(screen.getByText("Action"))
    await user.click(screen.getByRole("button", { name: "1" }))
    await user.click(screen.getByRole("button", { name: /next/i }))

    await waitFor(() => expect(screen.getByText(/Step 2: Pick Your Favorites/)).toBeInTheDocument())
    await user.click(screen.getByRole("button", { name: /back/i }))

    await waitFor(() => {
      expect(screen.getByText(/Step 1: Taste Questionnaire/)).toBeInTheDocument()
    })
  })
})
