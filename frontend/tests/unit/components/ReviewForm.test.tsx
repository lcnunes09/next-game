import { describe, it, expect, vi, afterEach, beforeEach } from "vitest"
import { render, screen, waitFor, cleanup } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { HttpResponse } from "msw"
import { server } from "../../mocks/server"
import { ReviewForm } from "@/components/ReviewForm"
import { mswGet, mswPost, mswPatch } from "../../mocks/msw-handlers"
import { resetAiEnabledCache } from "@/lib/hooks/useAiEnabled"

const GAME_ID = 570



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

  describe("tips and AI check", () => {
    it("shows guiding tips above the textarea by default", async () => {
      server.use(
        mswGet(`reviews/game/${GAME_ID}`, () => new HttpResponse(null, { status: 404 }))
      )

      render(<ReviewForm gameId={GAME_ID} gameName="Dota 2" />)
      await waitFor(() => expect(screen.getByText("Review for Dota 2")).toBeInTheDocument())

      expect(screen.getByText(/How does it compare to other games/)).toBeInTheDocument()
    })

    it("hides the tips when the Tips toggle is clicked", async () => {
      server.use(
        mswGet(`reviews/game/${GAME_ID}`, () => new HttpResponse(null, { status: 404 }))
      )
      const user = userEvent.setup()

      render(<ReviewForm gameId={GAME_ID} gameName="Dota 2" />)
      await waitFor(() => expect(screen.getByText("Review for Dota 2")).toBeInTheDocument())

      await user.click(screen.getByRole("button", { name: /tips/i }))

      expect(screen.queryByText(/How does it compare to other games/)).not.toBeInTheDocument()
    })

    it("disables the Check my writing button when there's no review text yet", async () => {
      server.use(
        mswGet(`reviews/game/${GAME_ID}`, () => new HttpResponse(null, { status: 404 }))
      )

      render(<ReviewForm gameId={GAME_ID} gameName="Dota 2" />)
      await waitFor(() => expect(screen.getByText("Review for Dota 2")).toBeInTheDocument())

      expect(screen.getByRole("button", { name: /check my writing/i })).toBeDisabled()
    })

    // The remaining tests type into the textarea, which arms the 1200ms
    // auto-save debounce from the "auto-save" block above — fake timers
    // (never advanced past 1200ms here) keep that debounce from firing
    // mid-test and issuing an unmocked POST /api/reviews.
    describe("with typed text", () => {
      beforeEach(() => {
        vi.useFakeTimers({ shouldAdvanceTime: true })
      })

      afterEach(() => {
        cleanup()
        vi.useRealTimers()
      })

      it("shows a suggested rewrite and applies it on Use this", async () => {
        server.use(
          mswGet(`reviews/game/${GAME_ID}`, () => new HttpResponse(null, { status: 404 })),
          mswPost("reviews/improve", () =>
            HttpResponse.json({ improved_text: "This game has great combat and a gripping story." })
          ),
          // Accepting the suggestion saves immediately, like a would-recommend click.
          mswPost("reviews", () => HttpResponse.json({ id: 1 })),
        )
        const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })

        render(<ReviewForm gameId={GAME_ID} gameName="Dota 2" />)
        await waitFor(() => expect(screen.getByText("Review for Dota 2")).toBeInTheDocument())

        const textarea = screen.getByPlaceholderText(/What did you think/)
        await user.type(textarea, "this game have great combat and gripping story")
        await user.click(screen.getByRole("button", { name: /check my writing/i }))

        await waitFor(() => {
          expect(screen.getByText("This game has great combat and a gripping story.")).toBeInTheDocument()
        })

        await user.click(screen.getByRole("button", { name: /use this/i }))

        expect(textarea).toHaveValue("This game has great combat and a gripping story.")
        expect(screen.queryByText("Suggested rewrite")).not.toBeInTheDocument()
      })

      it("dismisses the suggestion without changing the review text", async () => {
        let capturedBody: unknown = null
        server.use(
          mswGet(`reviews/game/${GAME_ID}`, () => new HttpResponse(null, { status: 404 })),
          mswPost("reviews/improve", () => HttpResponse.json({ improved_text: "A polished version." })),
          // Dismissing leaves the typed text unsaved — explicitly unmounting
          // below exercises the flush-on-close effect, same as the
          // "flushes an unsaved change" test above; awaited here (still
          // under fake timers) so the request settles before this test's
          // afterEach switches back to real timers mid-flight.
          mswPost("reviews", async ({ request }) => {
            capturedBody = await request.json()
            return HttpResponse.json({ id: 1 })
          }),
        )
        const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })

        const { unmount } = render(<ReviewForm gameId={GAME_ID} gameName="Dota 2" />)
        await waitFor(() => expect(screen.getByText("Review for Dota 2")).toBeInTheDocument())

        const textarea = screen.getByPlaceholderText(/What did you think/)
        await user.type(textarea, "original draft text")
        await user.click(screen.getByRole("button", { name: /check my writing/i }))

        await waitFor(() => {
          expect(screen.getByText("A polished version.")).toBeInTheDocument()
        })

        await user.click(screen.getByRole("button", { name: /dismiss/i }))

        expect(screen.queryByText("A polished version.")).not.toBeInTheDocument()
        expect(textarea).toHaveValue("original draft text")

        unmount()
        await waitFor(() => {
          expect(capturedBody).toMatchObject({ game_id: GAME_ID, review_text: "original draft text" })
        })
      })

      it("shows an error message when the check request fails", async () => {
        let capturedBody: unknown = null
        server.use(
          mswGet(`reviews/game/${GAME_ID}`, () => new HttpResponse(null, { status: 404 })),
          mswPost("reviews/improve", () => new HttpResponse(null, { status: 503 })),
          // Same unsaved-text-on-close flush as above.
          mswPost("reviews", async ({ request }) => {
            capturedBody = await request.json()
            return HttpResponse.json({ id: 1 })
          }),
        )
        const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })

        const { unmount } = render(<ReviewForm gameId={GAME_ID} gameName="Dota 2" />)
        await waitFor(() => expect(screen.getByText("Review for Dota 2")).toBeInTheDocument())

        await user.type(screen.getByPlaceholderText(/What did you think/), "some text")
        await user.click(screen.getByRole("button", { name: /check my writing/i }))

        await waitFor(() => {
          expect(screen.getByText("Couldn't check your review right now.")).toBeInTheDocument()
        })

        unmount()
        await waitFor(() => {
          expect(capturedBody).toMatchObject({ game_id: GAME_ID, review_text: "some text" })
        })
      })
    })
  })
})


describe("ReviewForm with the AI turned off", () => {
  it("hides the writing check but keeps the review box", async () => {
    resetAiEnabledCache()
    server.use(
      mswGet(`reviews/game/${GAME_ID}`, () => new HttpResponse(null, { status: 404 })),
      mswGet(`llm/status`, () => HttpResponse.json({ state: "disabled", model: "m", expires_at: null })),
    )
    render(<ReviewForm gameId={GAME_ID} gameName="Dota 2" />)
    await waitFor(() => expect(screen.getByText("Review for Dota 2")).toBeInTheDocument())
    await waitFor(() => expect(screen.queryByText("Check my writing")).not.toBeInTheDocument())
    expect(screen.getByRole("textbox")).toBeInTheDocument()
    resetAiEnabledCache()
  })
})
