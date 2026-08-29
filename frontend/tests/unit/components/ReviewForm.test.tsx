import { describe, it, expect, vi, beforeAll, afterEach, afterAll, beforeEach } from "vitest"
import { render, screen, waitFor, cleanup } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { HttpResponse } from "msw"
import { setupServer } from "msw/node"
import { ReviewForm } from "@/components/ReviewForm"
import { mswGet, mswPost, mswPatch } from "../../mocks/msw-handlers"

const GAME_ID = 570

const server = setupServer()

beforeAll(() => server.listen())
afterEach(() => server.resetHandlers())
afterAll(() => server.close())

describe("ReviewForm", () => {
  it("renders form for new review", async () => {
    server.use(
      mswGet(`reviews/game/${GAME_ID}`, () => {
        return new HttpResponse(null, { status: 404 })
      })
    )

    render(<ReviewForm gameId={GAME_ID} gameName="Dota 2" />)

    await waitFor(() => {
      expect(screen.getByText("Review for Dota 2")).toBeInTheDocument()
    })
  })

  it("does not show a separate rating input — the star rating above already covers it", async () => {
    server.use(
      mswGet(`reviews/game/${GAME_ID}`, () => {
        return new HttpResponse(null, { status: 404 })
      })
    )

    render(<ReviewForm gameId={GAME_ID} gameName="Dota 2" />)

    await waitFor(() => {
      expect(screen.getByText("Review for Dota 2")).toBeInTheDocument()
    })
    expect(screen.queryByText("Rating (1-10)")).not.toBeInTheDocument()
  })

  it("does not show a Save button — saving is automatic", async () => {
    server.use(
      mswGet(`reviews/game/${GAME_ID}`, () => {
        return new HttpResponse(null, { status: 404 })
      })
    )

    render(<ReviewForm gameId={GAME_ID} gameName="Dota 2" />)

    await waitFor(() => {
      expect(screen.getByText("Review for Dota 2")).toBeInTheDocument()
    })
    expect(screen.queryByRole("button", { name: /save/i })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /cancel/i })).not.toBeInTheDocument()
  })

  it("loads an existing review and pre-fills it", async () => {
    const existingReview = {
      id: 1,
      user_id: 1,
      game_id: GAME_ID,
      review_text: "Great game!",
      rating: null,
      would_recommend: true,
      created_at: "2024-01-01T00:00:00Z",
      updated_at: "2024-01-01T00:00:00Z",
    }

    server.use(
      mswGet(`reviews/game/${GAME_ID}`, () => {
        return HttpResponse.json(existingReview)
      })
    )

    render(<ReviewForm gameId={GAME_ID} gameName="Dota 2" />)

    await waitFor(() => {
      expect(screen.getByDisplayValue("Great game!")).toBeInTheDocument()
    })
    expect(screen.getByText("Yes").closest("button")).toHaveClass("border-green-500")
  })

  it("allows selecting would recommend", async () => {
    server.use(
      mswGet(`reviews/game/${GAME_ID}`, () => {
        return new HttpResponse(null, { status: 404 })
      }),
      mswPost("reviews", () => HttpResponse.json({ id: 1 })),
    )
    const user = userEvent.setup()

    render(<ReviewForm gameId={GAME_ID} gameName="Dota 2" />)

    await waitFor(() => {
      expect(screen.getByText("Would you recommend this game?")).toBeInTheDocument()
    })

    const yesButton = screen.getByText("Yes").closest("button")!
    await user.click(yesButton)

    expect(yesButton).toHaveClass("border-green-500")
  })

  describe("auto-save", () => {
    beforeEach(() => {
      vi.useFakeTimers({ shouldAdvanceTime: true })
    })

    afterEach(() => {
      cleanup()
      vi.useRealTimers()
    })

    it("saves automatically after the user stops typing, with no button click", async () => {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
      let capturedBody: unknown = null
      server.use(
        mswGet(`reviews/game/${GAME_ID}`, () => new HttpResponse(null, { status: 404 })),
        mswPost("reviews", async ({ request }) => {
          capturedBody = await request.json()
          return HttpResponse.json({ id: 1 })
        }),
      )

      render(<ReviewForm gameId={GAME_ID} gameName="Dota 2" />)
      await waitFor(() => expect(screen.getByText("Review for Dota 2")).toBeInTheDocument())

      const textarea = screen.getByPlaceholderText(/What did you think/)
      await user.type(textarea, "Amazing game!")

      expect(capturedBody).toBeNull() // not yet — still within the debounce window

      await vi.advanceTimersByTimeAsync(1300)

      await waitFor(() => {
        expect(capturedBody).toMatchObject({ game_id: GAME_ID, review_text: "Amazing game!" })
      })
      expect(screen.getByText("Saved")).toBeInTheDocument()
    })

    it("saves immediately on a would_recommend click when review text already exists, without waiting for the debounce", async () => {
      let capturedBody: unknown = null
      server.use(
        mswGet(`reviews/game/${GAME_ID}`, () =>
          HttpResponse.json({
            id: 1, user_id: 1, game_id: GAME_ID, review_text: "Solid game.",
            rating: null, would_recommend: null,
            created_at: "2024-01-01T00:00:00Z", updated_at: "2024-01-01T00:00:00Z",
          })
        ),
        mswPatch(`reviews/game/${GAME_ID}`, async ({ request }) => {
          capturedBody = await request.json()
          return HttpResponse.json({ id: 1 })
        }),
      )
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })

      render(<ReviewForm gameId={GAME_ID} gameName="Dota 2" />)
      await waitFor(() => expect(screen.getByDisplayValue("Solid game.")).toBeInTheDocument())

      await user.click(screen.getByText("Yes").closest("button")!)

      await waitFor(() => {
        expect(capturedBody).toMatchObject({ would_recommend: true })
      })
    })

    it("flushes an unsaved change when the form unmounts (card closed) before the debounce fires", async () => {
      let capturedBody: unknown = null
      server.use(
        mswGet(`reviews/game/${GAME_ID}`, () => new HttpResponse(null, { status: 404 })),
        mswPost("reviews", async ({ request }) => {
          capturedBody = await request.json()
          return HttpResponse.json({ id: 1 })
        }),
      )
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })

      const { unmount } = render(<ReviewForm gameId={GAME_ID} gameName="Dota 2" />)
      await waitFor(() => expect(screen.getByText("Review for Dota 2")).toBeInTheDocument())

      const textarea = screen.getByPlaceholderText(/What did you think/)
      await user.type(textarea, "Great!")

      // Close the card immediately — well within the debounce window.
      unmount()

      await waitFor(() => {
        expect(capturedBody).toMatchObject({ game_id: GAME_ID, review_text: "Great!" })
      })
    })

    it("shows an error state, and retries on unmount rather than silently dropping the change, when saving fails", async () => {
      // A failed attempt never updates lastSavedRef (only a successful one
      // does), so the flush-on-unmount effect still sees the change as
      // unsaved and tries again when the card closes — verified explicitly
      // here rather than left as an unasserted side effect.
      let attempts = 0
      server.use(
        mswGet(`reviews/game/${GAME_ID}`, () => new HttpResponse(null, { status: 404 })),
        mswPost("reviews", () => {
          attempts += 1
          return HttpResponse.json({ detail: "Server error" }, { status: 500 })
        }),
      )
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime, delay: null })

      const { unmount } = render(<ReviewForm gameId={GAME_ID} gameName="Dota 2" />)
      await waitFor(() => expect(screen.getByText("Review for Dota 2")).toBeInTheDocument())

      await user.type(screen.getByPlaceholderText(/What did you think/), "Broken save test")
      await vi.advanceTimersByTimeAsync(1300)

      await waitFor(() => {
        expect(screen.getByText("Failed to save")).toBeInTheDocument()
      })
      expect(attempts).toBe(1)

      unmount()
      await waitFor(() => expect(attempts).toBe(2))
    })
  })
})
