import { describe, it, expect, vi } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { HttpResponse } from "msw"
import { server, withFileHandlers } from "../../mocks/server"
import { mswGet } from "../../mocks/msw-handlers"
import { OnboardingModal, paginateQuestions } from "@/components/OnboardingModal"
import type { UserGame } from "@/types"

function makeUserGame(id: number, name: string, isFavorite = false): UserGame {
  return {
    id,
    playtime_minutes: 300 - id, // distinct, descending so ordering is deterministic
    playtime_2weeks: 60,
    achievement_count: 10,
    achievement_unlocked: 5,
    achievement_score: 0.5,
    status: "playing",
    status_locked: false,
    is_favorite: isFavorite,
    hidden: false,
    personal_rating: null,
    notes: null,
    last_played: null,
    game: {
      id,
      steam_appid: 570 + id,
      igdb_id: null,
      name,
      header_image: `https://example.com/${id}.jpg`,
      capsule_image: null,
      igdb_cover_url: null,
      igdb_artwork_url: null,
      igdb_artwork_width: null,
      igdb_artwork_height: null,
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
  }
}

// 5 games, none favorited — the minimum needed to advance past step 2.
const mockUserGames: UserGame[] = [
  makeUserGame(1, "Dota 2"),
  makeUserGame(2, "Half-Life 2"),
  makeUserGame(3, "Portal 2"),
  makeUserGame(4, "Team Fortress 2"),
  makeUserGame(5, "Left 4 Dead 2"),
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

type UserEvent = ReturnType<typeof userEvent.setup>

// The mock questionnaire pages as [q1, q2] then [q3]; this answers both pages
// and lands on the favourites step.
async function answerQuestionnaire(user: UserEvent) {
  await user.click(screen.getByText("Story-driven"))
  await user.click(screen.getByText("Action"))
  await user.click(screen.getByRole("button", { name: /next/i }))
  await user.click(await screen.findByRole("button", { name: "1" }))
  await user.click(screen.getByRole("button", { name: /next/i }))
}

const emptyTastePreview = { genres: [], themes: [], has_play_history: false }

withFileHandlers(
  mswGet("profile/questionnaire", () => {
    return HttpResponse.json(mockQuestionnaire)
  }),
  mswGet("profile/taste-preview", () => {
    return HttpResponse.json(emptyTastePreview)
  })
)


describe("OnboardingModal header icon", () => {
  it("uses the taste palette, not the sparkles that mean For You", async () => {
    render(<OnboardingModal isOpen onClose={vi.fn()} onComplete={vi.fn()} userGames={mockUserGames} />)
    await screen.findByText("Welcome to NextGame")
    const dialog = screen.getByRole("dialog")
    expect(dialog.querySelector(".lucide-palette")).not.toBeNull()
    expect(dialog.querySelector(".lucide-sparkles")).toBeNull()
  })
})

describe("OnboardingModal close target", () => {
  it("is a 44px target on touch", async () => {
    render(<OnboardingModal isOpen onClose={vi.fn()} onComplete={vi.fn()} userGames={mockUserGames} />)
    const x = await screen.findByRole("button", { name: "Skip onboarding" })
    expect(x.className).toContain("pointer-coarse:min-h-11")
  })
})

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
      expect(screen.getByText(/Taste Questionnaire/)).toBeInTheDocument()
    })
  })

  it("opens on the first questionnaire page", async () => {
    render(
      <OnboardingModal
        isOpen={true}
        onClose={() => {}}
        onComplete={() => {}}
        userGames={mockUserGames}
      />
    )

    await waitFor(() => {
      expect(screen.getByText(/Taste Questionnaire/)).toBeInTheDocument()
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

  it("shows only the first page of questions, not the whole questionnaire", async () => {
    render(<OnboardingModal isOpen={true} onClose={() => {}} onComplete={() => {}} userGames={mockUserGames} />)
    await waitFor(() => expect(screen.getByText("Story-driven")).toBeInTheDocument())
    expect(screen.getByText("Action")).toBeInTheDocument()
    expect(screen.queryByText(/How important are graphics/)).toBeNull()
  })

  it("blocks Next until every question on the page is answered, with an inline message", async () => {
    const user = userEvent.setup()
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {})
    render(<OnboardingModal isOpen={true} onClose={() => {}} onComplete={() => {}} userGames={mockUserGames} />)
    await waitFor(() => expect(screen.getByText("Story-driven")).toBeInTheDocument())
    await user.click(screen.getByText("Story-driven"))
    await user.click(screen.getByRole("button", { name: /next/i }))

    expect(screen.getByRole("alert")).toHaveTextContent(/answer all questions/i)
    expect(alertSpy).not.toHaveBeenCalled()
    expect(screen.queryByText(/How important are graphics/)).toBeNull()

    // Answering the missing question clears the message.
    await user.click(screen.getByText("Action"))
    expect(screen.queryByRole("alert")).toBeNull()
    alertSpy.mockRestore()
  })

  it("reports progress across every page plus the favourites and description steps", async () => {
    const user = userEvent.setup()
    render(<OnboardingModal isOpen={true} onClose={() => {}} onComplete={() => {}} userGames={mockUserGames} />)
    await waitFor(() => expect(screen.getByText("Story-driven")).toBeInTheDocument())
    const bar = screen.getByRole("progressbar", { name: /onboarding progress/i })
    expect(bar).toHaveAttribute("aria-valuemax", "4")
    expect(bar).toHaveAttribute("aria-valuenow", "1")

    await user.click(screen.getByText("Story-driven"))
    await user.click(screen.getByText("Action"))
    await user.click(screen.getByRole("button", { name: /next/i }))
    await waitFor(() => expect(bar).toHaveAttribute("aria-valuenow", "2"))
  })

  it("Back from the second page keeps the first page's answers", async () => {
    const user = userEvent.setup()
    render(<OnboardingModal isOpen={true} onClose={() => {}} onComplete={() => {}} userGames={mockUserGames} />)
    await waitFor(() => expect(screen.getByText("Story-driven")).toBeInTheDocument())
    await user.click(screen.getByText("Story-driven"))
    await user.click(screen.getByText("Action"))
    await user.click(screen.getByRole("button", { name: /next/i }))
    await user.click(await screen.findByRole("button", { name: /back/i }))

    await waitFor(() => expect(screen.getByText("Story-driven")).toBeInTheDocument())
    expect(screen.getByText("Story-driven").closest("button")).toHaveClass("border-purple-500")
  })

  it("falls through to the favourites step when the questionnaire fails to load", async () => {
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {})
    server.use(mswGet("profile/questionnaire", () => HttpResponse.json({ detail: "boom" }, { status: 500 })))
    render(<OnboardingModal isOpen={true} onClose={() => {}} onComplete={() => {}} userGames={mockUserGames} />)

    await waitFor(() => expect(screen.getByText(/Pick Your Favorites/)).toBeInTheDocument())
    expect(screen.queryByText(/Loading questionnaire/)).toBeNull()
    errorSpy.mockRestore()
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

  it("advances to favorites once every questionnaire page is answered", async () => {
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

    await answerQuestionnaire(user)

    await waitFor(() => {
      expect(screen.getByText(/Pick Your Favorites/)).toBeInTheDocument()
    })
  })

  it("advances to the description step when enough games are selected", async () => {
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
    await answerQuestionnaire(user)

    await waitFor(() => expect(screen.getByText("Dota 2")).toBeInTheDocument())
    for (const name of ["Dota 2", "Half-Life 2", "Portal 2", "Team Fortress 2", "Left 4 Dead 2"]) {
      await user.click(screen.getByText(name))
    }
    await user.click(screen.getByRole("button", { name: /next/i }))

    await waitFor(() => {
      expect(screen.getByText(/Describe Your Taste/)).toBeInTheDocument()
    })
  })

  it("blocks advancing past favourites until the minimum number of games is selected", async () => {
    const user = userEvent.setup()
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {})
    render(
      <OnboardingModal
        isOpen={true}
        onClose={() => {}}
        onComplete={() => {}}
        userGames={mockUserGames}
      />
    )

    await waitFor(() => expect(screen.getByText("Story-driven")).toBeInTheDocument())
    await answerQuestionnaire(user)

    await waitFor(() => expect(screen.getByText("Dota 2")).toBeInTheDocument())
    await user.click(screen.getByText("Dota 2"))
    await user.click(screen.getByText("Half-Life 2"))
    await user.click(screen.getByRole("button", { name: /next/i }))

    expect(screen.getByRole("alert")).toHaveTextContent(/at least 5/)
    expect(alertSpy).not.toHaveBeenCalled()
    // Still on the favourites step — the message blocked the transition.
    expect(screen.getByText(/Pick Your Favorites/)).toBeInTheDocument()

    alertSpy.mockRestore()
  })

  it("carries forward already-favorited games and reports an add/remove diff on complete", async () => {
    const user = userEvent.setup()
    const onComplete = vi.fn()
    const gamesWithExistingFavorites: UserGame[] = [
      makeUserGame(1, "Dota 2", true),
      makeUserGame(2, "Half-Life 2", true),
      makeUserGame(3, "Portal 2", true),
      makeUserGame(4, "Team Fortress 2", true),
      makeUserGame(5, "Left 4 Dead 2", true),
      makeUserGame(6, "Counter-Strike 2", false),
    ]

    render(
      <OnboardingModal
        isOpen={true}
        onClose={() => {}}
        onComplete={onComplete}
        userGames={gamesWithExistingFavorites}
      />
    )

    await waitFor(() => expect(screen.getByText("Story-driven")).toBeInTheDocument())
    await answerQuestionnaire(user)

    // Already-favorited games are pre-checked without any click.
    await waitFor(() => expect(screen.getByText("Dota 2")).toBeInTheDocument())
    expect(screen.getByText("Dota 2").closest("button")).toHaveClass("border-purple-500")
    expect(screen.getByText("Counter-Strike 2").closest("button")).not.toHaveClass("border-purple-500")

    // Add a new one, remove a pre-seeded one — still 5 total, satisfies the minimum.
    await user.click(screen.getByText("Counter-Strike 2"))
    await user.click(screen.getByText("Dota 2"))
    await user.click(screen.getByRole("button", { name: /next/i }))

    await waitFor(() => expect(screen.getByText(/Describe Your Taste/)).toBeInTheDocument())
    await user.click(screen.getByRole("button", { name: /complete/i }))

    expect(onComplete).toHaveBeenCalledWith(
      expect.objectContaining({
        favoritesToAdd: [6],
        favoritesToRemove: [1],
      })
    )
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
    await answerQuestionnaire(user)

    await waitFor(() => expect(screen.getByText("Dota 2")).toBeInTheDocument())
    for (const name of ["Dota 2", "Half-Life 2", "Portal 2", "Team Fortress 2", "Left 4 Dead 2"]) {
      await user.click(screen.getByText(name))
    }
    await user.click(screen.getByRole("button", { name: /next/i }))

    await waitFor(() => expect(screen.getByText(/Describe Your Taste/)).toBeInTheDocument())
    await user.click(screen.getByRole("button", { name: /complete/i }))

    expect(onComplete).toHaveBeenCalledWith(
      expect.objectContaining({
        questionnaireResponses: expect.any(Object),
        favoritesToAdd: [1, 2, 3, 4, 5],
        favoritesToRemove: [],
        tasteDescription: "",
      })
    )
  })

  it("Back returns to the previous step", async () => {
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
    await answerQuestionnaire(user)

    await waitFor(() => expect(screen.getByText(/Pick Your Favorites/)).toBeInTheDocument())
    await user.click(screen.getByRole("button", { name: /back/i }))

    await waitFor(() => {
      expect(screen.getByText(/Taste Questionnaire/)).toBeInTheDocument()
    })
  })
})

describe("paginateQuestions", () => {
  const q = (id: string, type: "single_choice" | "multiple_choice" | "scale" = "single_choice") => ({ id, text: id, type })
  const options = (n: number) => Array.from({ length: n }, (_, i) => `o${i}`)

  it("fits at most two questions on a page", () => {
    const pages = paginateQuestions([q("a"), q("b"), q("c"), q("d"), q("e")], () => options(3))
    expect(pages.map(p => p.map(x => x.id))).toEqual([["a", "b"], ["c", "d"], ["e"]])
  })

  it("puts a long multiple-choice list on a page of its own", () => {
    const long = q("genres", "multiple_choice")
    const pages = paginateQuestions(
      [q("a"), long, q("b"), q("c")],
      (x) => (x.id === "genres" ? options(12) : options(3))
    )
    expect(pages.map(p => p.map(x => x.id))).toEqual([["a"], ["genres"], ["b", "c"]])
  })

  it("returns no pages for an empty questionnaire", () => {
    expect(paginateQuestions([], () => [])).toEqual([])
  })
})
