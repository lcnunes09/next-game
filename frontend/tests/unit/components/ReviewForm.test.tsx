import { describe, it, expect, beforeAll, afterEach, afterAll } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { http, HttpResponse } from "msw"
import { setupServer } from "msw/node"
import { ReviewForm } from "@/components/ReviewForm"

const STEAM_ID = "76561198000000001"
const GAME_ID = 570

const server = setupServer()

beforeAll(() => server.listen())
afterEach(() => server.resetHandlers())
afterAll(() => server.close())

describe("ReviewForm", () => {
  it("renders form for new review", async () => {
    server.use(
      http.get(`/api/proxy/reviews/${STEAM_ID}/game/${GAME_ID}`, () => {
        return new HttpResponse(null, { status: 404 })
      })
    )

    render(
      <ReviewForm
        steamId={STEAM_ID}
        gameId={GAME_ID}
        gameName="Dota 2"
      />
    )

    await waitFor(() => {
      expect(screen.getByText("Write Review for Dota 2")).toBeInTheDocument()
    })
  })

  it("loads existing review and shows edit mode", async () => {
    const existingReview = {
      id: 1,
      user_id: 1,
      game_id: GAME_ID,
      review_text: "Great game!",
      rating: 9,
      would_recommend: true,
      created_at: "2024-01-01T00:00:00Z",
      updated_at: "2024-01-01T00:00:00Z",
    }

    server.use(
      http.get(`/api/proxy/reviews/${STEAM_ID}/game/${GAME_ID}`, () => {
        return HttpResponse.json(existingReview)
      })
    )

    render(
      <ReviewForm
        steamId={STEAM_ID}
        gameId={GAME_ID}
        gameName="Dota 2"
      />
    )

    await waitFor(() => {
      expect(screen.getByText("Edit Review for Dota 2")).toBeInTheDocument()
    })

    expect(screen.getByDisplayValue("Great game!")).toBeInTheDocument()
  })

  it("allows selecting rating", async () => {
    server.use(
      http.get(`/api/proxy/reviews/${STEAM_ID}/game/${GAME_ID}`, () => {
        return new HttpResponse(null, { status: 404 })
      })
    )

    const user = userEvent.setup()
    render(
      <ReviewForm
        steamId={STEAM_ID}
        gameId={GAME_ID}
        gameName="Dota 2"
      />
    )

    await waitFor(() => {
      expect(screen.getByText("Rating (1-10)")).toBeInTheDocument()
    })

    const rating8 = screen.getByRole("button", { name: "8" })
    await user.click(rating8)

    expect(rating8).toHaveClass("border-purple-500")
  })

  it("allows selecting would recommend", async () => {
    server.use(
      http.get(`/api/proxy/reviews/${STEAM_ID}/game/${GAME_ID}`, () => {
        return new HttpResponse(null, { status: 404 })
      })
    )

    const user = userEvent.setup()
    render(
      <ReviewForm
        steamId={STEAM_ID}
        gameId={GAME_ID}
        gameName="Dota 2"
      />
    )

    await waitFor(() => {
      expect(screen.getByText("Would you recommend this game?")).toBeInTheDocument()
    })

    const yesButton = screen.getByText("Yes").closest("button")!
    await user.click(yesButton)

    expect(yesButton).toHaveClass("border-green-500")
  })

  it("submits new review", async () => {
    server.use(
      http.get(`/api/proxy/reviews/${STEAM_ID}/game/${GAME_ID}`, () => {
        return new HttpResponse(null, { status: 404 })
      }),
      http.post(`/api/proxy/reviews/${STEAM_ID}`, () => {
        return HttpResponse.json({ id: 1, review_text: "Amazing game!", rating: 10 })
      })
    )

    let successCalled = false
    const user = userEvent.setup()

    render(
      <ReviewForm
        steamId={STEAM_ID}
        gameId={GAME_ID}
        gameName="Dota 2"
        onSuccess={() => { successCalled = true }}
      />
    )

    await waitFor(() => {
      expect(screen.getByPlaceholderText(/What did you think/)).toBeInTheDocument()
    })

    const textarea = screen.getByPlaceholderText(/What did you think/)
    await user.type(textarea, "Amazing game!")

    const saveButton = screen.getByText("Save Review")
    await user.click(saveButton)

    await waitFor(() => {
      expect(successCalled).toBe(true)
    })
  })

  it("calls onCancel when cancel button is clicked", async () => {
    server.use(
      http.get(`/api/proxy/reviews/${STEAM_ID}/game/${GAME_ID}`, () => {
        return new HttpResponse(null, { status: 404 })
      })
    )

    let cancelCalled = false
    const user = userEvent.setup()

    render(
      <ReviewForm
        steamId={STEAM_ID}
        gameId={GAME_ID}
        gameName="Dota 2"
        onCancel={() => { cancelCalled = true }}
      />
    )

    await waitFor(() => {
      expect(screen.getByText("Cancel")).toBeInTheDocument()
    })

    await user.click(screen.getByText("Cancel"))
    expect(cancelCalled).toBe(true)
  })
})
