import { describe, it, expect, beforeAll, afterEach, afterAll } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { http, HttpResponse } from "msw"
import { setupServer } from "msw/node"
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

const server = setupServer(
  http.get("/api/proxy/profile/questionnaire", () => {
    return HttpResponse.json(mockQuestionnaire)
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
        steamId="76561198000000001"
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
        steamId="76561198000000001"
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
        steamId="76561198000000001"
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
        steamId="76561198000000001"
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
        steamId="76561198000000001"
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

  it("calls onClose when skip button is clicked", async () => {
    let closeCalled = false
    const user = userEvent.setup()

    render(
      <OnboardingModal
        isOpen={true}
        onClose={() => { closeCalled = true }}
        onComplete={() => {}}
        steamId="76561198000000001"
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
        steamId="76561198000000001"
        userGames={mockUserGames}
      />
    )

    expect(container.firstChild).toBeNull()
  })
})
