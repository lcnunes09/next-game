/**
 * Unit tests for app/(app)/chat/page.tsx — the thread's prior turns go
 * back to the backend as history on every send, and a failed send's
 * synthetic "assistant unavailable" message never does.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"

const mockSendChat = vi.fn()
const mockGetLlmStatus = vi.fn()
const mockSendChatFeedback = vi.fn().mockResolvedValue(undefined)
const glossaryState = { enabled: true, entries: [{ id: 3, phrase: "binned", kind: "status", target_label: "abandoned", state: "ok" }], options: { genres: ["card battler"], statuses: ["abandoned"], platforms: ["xbox"] } }
const mockGetGlossary = vi.fn().mockResolvedValue(glossaryState)
const mockAddGlossaryEntry = vi.fn().mockResolvedValue(undefined)
const mockDeleteGlossaryEntry = vi.fn().mockResolvedValue(undefined)
vi.mock("@/lib/api", () => ({
  sendChat: (...args: unknown[]) => mockSendChat(...args),
  sendChatFeedback: (...args: unknown[]) => mockSendChatFeedback(...args),
  getGlossary: (...args: unknown[]) => mockGetGlossary(...args),
  addGlossaryEntry: (...args: unknown[]) => mockAddGlossaryEntry(...args),
  deleteGlossaryEntry: (...args: unknown[]) => mockDeleteGlossaryEntry(...args),
  loadChatSessions: vi.fn().mockResolvedValue([]),
  saveChatSession: vi.fn().mockResolvedValue({}),
  deleteChatSession: vi.fn().mockResolvedValue(undefined),
  getLlmStatus: (...args: unknown[]) => mockGetLlmStatus(...args),
}))
const mockWarmAssistantSoon = vi.fn()
vi.mock("@/lib/assistantWarmup", () => ({
  warmAssistantSoon: () => mockWarmAssistantSoon(),
}))
vi.mock("@/components/SessionProvider", () => ({
  useSession: () => ({ steamId: "76561198000000001" }),
}))

// jsdom has no layout, so the page's scroll-to-bottom effect needs a stub.
Element.prototype.scrollIntoView = vi.fn()

import { resetAiEnabledCache } from "@/lib/hooks/useAiEnabled"
const ChatPage = (await import("@/app/(app)/chat/page")).default
const { CHAT_TIMEOUT_MS, STILL_WORKING_MS } = await import("@/lib/chatErrors")

async function renderReady() {
  render(<ChatPage />)
  // The session is created asynchronously on mount; sending before it
  // exists is a silent no-op. The conversation title only renders once the
  // active session exists.
  await screen.findByRole("heading", { level: 2, name: "New chat" })
}

async function ask(text: string, expectedCalls: number) {
  const input = screen.getByPlaceholderText("Ask about any game…")
  await waitFor(() => expect(input).not.toBeDisabled())
  await userEvent.type(input, `${text}{enter}`)
  await waitFor(() => expect(mockSendChat).toHaveBeenCalledTimes(expectedCalls))
}

describe("ChatPage history", () => {
  beforeEach(() => {
    mockSendChat.mockReset()
    mockGetLlmStatus.mockReset().mockResolvedValue({ state: "unloaded", model: "m", expires_at: null })
    resetAiEnabledCache()
    localStorage.clear()
  })

  // The page saves the session on an 800 ms debounce; letting it fire here
  // keeps it from running against another file's mocks (isolate is off).
  afterEach(async () => {
    await new Promise((resolve) => setTimeout(resolve, 900))
  })

  it("sends the thread's prior turns as history", async () => {
    mockSendChat
      .mockResolvedValueOnce({ response: "Assassin's Creed Shadows, 225.7h." })
      .mockResolvedValueOnce({ response: "Not yet." })
    await renderReady()

    await ask("What's my most played game?", 1)
    await screen.findByText("Assassin's Creed Shadows, 225.7h.")
    await ask("Have I finished it?", 2)

    expect(mockSendChat.mock.calls[0]).toEqual(["What's my most played game?", { history: [], thread_id: expect.any(String), signal: expect.any(AbortSignal) }])
    expect(mockSendChat.mock.calls[1]).toEqual([
      "Have I finished it?",
      {
        history: [
          { role: "user", content: "What's my most played game?" },
          { role: "assistant", content: "Assassin's Creed Shadows, 225.7h." },
        ],
        thread_id: expect.any(String),
        signal: expect.any(AbortSignal),
      },
    ])
  })

  it("never sends a failed turn's synthetic message back as history", async () => {
    mockSendChat.mockRejectedValueOnce(new Error("down")).mockResolvedValueOnce({ response: "ok" })
    await renderReady()

    await ask("How many games do I own?", 1)
    await screen.findByText(/couldn't get an answer/)
    await ask("How many games do I own?", 2)

    expect(mockSendChat.mock.calls[1][1].history).toEqual([{ role: "user", content: "How many games do I own?" }])
  })
})

describe("ChatPage failures", () => {
  beforeEach(() => {
    mockSendChat.mockReset()
    mockGetLlmStatus.mockReset().mockResolvedValue({ state: "unloaded", model: "m", expires_at: null })
    resetAiEnabledCache()
    localStorage.clear()
  })

  afterEach(async () => {
    await new Promise((resolve) => setTimeout(resolve, 900))
  })

  function failure(status: number, code: string) {
    const err = new Error(`API error ${status}: ${JSON.stringify({ detail: { code, message: "x" } })}`) as Error & { status: number }
    err.status = status
    return err
  }

  it("shows a different message for a busy assistant and a timeout", async () => {
    mockSendChat
      .mockRejectedValueOnce(failure(503, "busy"))
      .mockRejectedValueOnce(failure(504, "timeout"))
    await renderReady()

    await ask("first", 1)
    await screen.findByText(/busy with another task/)
    await ask("second", 2)
    await screen.findByText(/took too long to answer/)
  })

  it("never sends a failed turn, or an empty one, back as history", async () => {
    mockSendChat
      .mockRejectedValueOnce(failure(503, "unreachable"))
      .mockResolvedValueOnce({ response: "" })
      .mockResolvedValueOnce({ response: "ok" })
    await renderReady()

    await ask("one", 1)
    await screen.findByText(/can't reach the assistant/)
    await ask("two", 2)
    await ask("three", 3)

    const history = mockSendChat.mock.calls[2][1].history
    expect(history.every((t: { content: string }) => t.content.trim() !== "")).toBe(true)
    expect(JSON.stringify(history)).not.toContain("can't reach")
  })

  it("stops a paste past the backend limit and shows how close the player is", async () => {
    await renderReady()
    const input = screen.getByPlaceholderText("Ask about any game…") as HTMLInputElement
    expect(input.maxLength).toBe(500)

    await userEvent.click(input)
    await userEvent.paste("x".repeat(450))
    expect(screen.getByText("450 / 500")).toBeInTheDocument()
  })
})

describe("ChatPage waiting", () => {
  beforeEach(() => {
    mockSendChat.mockReset()
    mockGetLlmStatus.mockReset().mockResolvedValue({ state: "unloaded", model: "m", expires_at: null })
    resetAiEnabledCache()
    localStorage.clear()
  })

  afterEach(async () => {
    vi.useRealTimers()
    await new Promise((resolve) => setTimeout(resolve, 900))
  })

  /** A request that only ends when the page aborts it. */
  function hangingRequest() {
    mockSendChat.mockImplementationOnce((_text: string, opts: { signal?: AbortSignal }) =>
      new Promise((_resolve, reject) => {
        opts.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")))
      }),
    )
  }

  it("lets the player stop a slow answer, and keeps the stop out of history", async () => {
    hangingRequest()
    mockSendChat.mockResolvedValueOnce({ response: "ok" })
    await renderReady()

    await ask("slow question", 1)
    await userEvent.click(await screen.findByRole("button", { name: "Stop answer" }))
    await screen.findByText(/You stopped this answer/)
    await ask("next", 2)

    expect(mockSendChat.mock.calls[1][1].history).toEqual([{ role: "user", content: "slow question" }])
  })

  it("gives up after the time limit instead of spinning forever", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    hangingRequest()
    await renderReady()

    await ask("slow question", 1)
    await vi.advanceTimersByTimeAsync(CHAT_TIMEOUT_MS + 1000)

    await screen.findByText(/took too long to answer/)
    expect(screen.queryByRole("button", { name: "Stop answer" })).toBeNull()
  })

  it("announces a stop politely and puts focus back on the input", async () => {
    hangingRequest()
    await renderReady()

    await ask("slow question", 1)
    await userEvent.click(await screen.findByRole("button", { name: "Stop answer" }))

    const live = screen.getByTestId("chat-live-status")
    expect(live).toHaveAttribute("aria-live", "polite")
    await waitFor(() => expect(live).toHaveTextContent(/stopped/i))
    await waitFor(() => expect(screen.getByPlaceholderText("Ask about any game…")).toHaveFocus())
  })

  it("announces a timeout", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    hangingRequest()
    await renderReady()

    await ask("slow question", 1)
    await vi.advanceTimersByTimeAsync(CHAT_TIMEOUT_MS + 1000)

    await waitFor(() => expect(screen.getByTestId("chat-live-status")).toHaveTextContent(/timed out/i))
  })

  it("says it is still working after a while, and announces the answer", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    let finish: (v: { response: string }) => void = () => {}
    mockSendChat.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve }))
    await renderReady()

    await ask("slow question", 1)
    await vi.advanceTimersByTimeAsync(STILL_WORKING_MS + 500)
    await waitFor(() => expect(screen.getByTestId("chat-live-status")).toHaveTextContent(/still working/i))

    finish({ response: "Done." })
    await screen.findByText("Done.")
    await waitFor(() => expect(screen.getByTestId("chat-live-status")).toHaveTextContent(/answer received/i))
    expect(screen.getByPlaceholderText("Ask about any game…")).toHaveFocus()
  })

  it("sends up to ten earlier turns so a pronoun can reach further back", async () => {
    for (let i = 0; i < 7; i++) mockSendChat.mockResolvedValueOnce({ response: `answer ${i}` })
    await renderReady()
    for (let i = 0; i < 7; i++) await ask(`question ${i}`, i + 1)

    expect(mockSendChat.mock.calls[6][1].history).toHaveLength(10)
  })
})

describe("ChatPage answer source", () => {
  beforeEach(() => {
    mockSendChat.mockReset()
    mockGetLlmStatus.mockReset().mockResolvedValue({ state: "unloaded", model: "m", expires_at: null })
    resetAiEnabledCache()
    localStorage.clear()
  })

  afterEach(async () => {
    await new Promise((resolve) => setTimeout(resolve, 900))
  })

  it("shows a badge on a corrected answer and none on a plain one", async () => {
    mockSendChat
      .mockResolvedValueOnce({ response: "You own 12 games.", source: "model_checked", dropped_sentences: 1 })
      .mockResolvedValueOnce({ response: "Hades.", source: "model", dropped_sentences: 0 })
    await renderReady()

    await ask("How many games do I own?", 1)
    await screen.findByText(/1 sentence was removed/)
    await ask("What should I play?", 2)
    await screen.findByText("Hades.")

    expect(screen.getAllByRole("note")).toHaveLength(1)
  })

  it("says no answer is shown, not plain facts, when nothing could be matched", async () => {
    mockSendChat.mockResolvedValueOnce({
      response: "I couldn't answer that reliably from your library data.", source: "unreliable", dropped_sentences: 1,
    })
    await renderReady()

    await ask("How many games do I own, and what should I play?", 1)
    await screen.findByText(/no answer is shown/)

    expect(screen.queryByText(/plain facts/)).toBeNull()
  })
})

describe("ChatPage cards and retry", () => {
  beforeEach(() => {
    mockSendChat.mockReset()
    mockGetLlmStatus.mockReset().mockResolvedValue({ state: "unloaded", model: "m", expires_at: null })
    resetAiEnabledCache()
    localStorage.clear()
  })

  afterEach(async () => {
    await new Promise((resolve) => setTimeout(resolve, 900))
  })

  it("shows a card for each game the answer names", async () => {
    mockSendChat.mockResolvedValueOnce({
      response: "Hades is your most played.", source: "model", dropped_sentences: 0,
      games: [{ game_id: 1, name: "Hades", status: "played", hours: 42.5, steam_appid: 1145360, header_image: null, igdb_cover_url: null }],
    })
    await renderReady()
    await ask("What is my most played game?", 1)
    await screen.findByRole("list", { name: /games in this answer/i })
    expect(screen.getByText("42.5 h")).toBeInTheDocument()
  })

  it("offers Try again after a failed answer and resends the same question once", async () => {
    mockSendChat
      .mockRejectedValueOnce({ status: 503, code: "unreachable" })
      .mockResolvedValueOnce({ response: "You own 12 games.", source: "model", dropped_sentences: 0 })
    await renderReady()
    await ask("How many games do I own?", 1)
    const retry = await screen.findByRole("button", { name: /try again/i })

    await userEvent.click(retry)
    await waitFor(() => expect(mockSendChat).toHaveBeenCalledTimes(2))
    expect(mockSendChat.mock.calls[1][0]).toBe("How many games do I own?")
    await screen.findByText("You own 12 games.")

    // the failed turn and its question were replaced, not repeated: nothing
    // from the failed attempt goes back as history
    expect(mockSendChat.mock.calls[1][1].history).toEqual([])
    expect(screen.queryByText(/couldn't reach|taking a break|isn't running/i)).toBeNull()
    expect(screen.queryByRole("button", { name: /try again/i })).toBeNull()
  })

  it("sends the thread id and shows thumbs only for an answer that was saved", async () => {
    mockSendChat.mockResolvedValueOnce({ response: "You own 12 games.", source: "direct", turn_id: 41 })
    await renderReady()
    await ask("How many games do I own?", 1)
    await screen.findByText("You own 12 games.")
    expect(mockSendChat.mock.calls[0][1].thread_id).toBeTruthy()
    await userEvent.click(screen.getByRole("button", { name: /good answer/i }))
    expect(mockSendChatFeedback).toHaveBeenCalledWith({ turn_id: 41, rating: 1 })
  })

  describe("clarifying question chips", () => {
    const chips = [
      { label: "PC", message: "I'll play it on PC" },
      { label: "More Action", message: "More Action" },
      { label: "Just pick for me", message: "Just pick for me" },
    ]

    it("shows the chips under the question and sends the chip's message when one is tapped", async () => {
      mockSendChat.mockResolvedValueOnce({ response: "Before I pick, one quick question so the list fits you:", source: "direct", chips })
      mockSendChat.mockResolvedValueOnce({ response: "1. Ember Courier (not in your library): fits.", source: "direct", chips: [] })
      await renderReady()
      await ask("gift ideas?", 1)
      await userEvent.click(await screen.findByRole("button", { name: "More Action" }))
      await waitFor(() => expect(mockSendChat).toHaveBeenCalledTimes(2))
      expect(mockSendChat.mock.calls[1][0]).toBe("More Action")
      // The second call carries the question as history, so the backend knows the round happened.
      expect(mockSendChat.mock.calls[1][1].history.at(-1).content).toMatch(/^Before I pick/)
      await screen.findByText(/Ember Courier/)
    })

    it("sends the chip's message, not its label, and puts it in the thread as the player's turn", async () => {
      mockSendChat.mockResolvedValueOnce({ response: "Before I pick, one quick question so the list fits you:", source: "direct", chips })
      mockSendChat.mockResolvedValueOnce({ response: "Here.", source: "direct" })
      await renderReady()
      await ask("gift ideas?", 1)
      await userEvent.click(await screen.findByRole("button", { name: "PC" }))
      await waitFor(() => expect(mockSendChat).toHaveBeenCalledTimes(2))
      expect(mockSendChat.mock.calls[1][0]).toBe("I'll play it on PC")
      expect(await screen.findByText("I'll play it on PC")).toBeInTheDocument()
    })

    it("hides the chips once the thread moves on", async () => {
      mockSendChat.mockResolvedValueOnce({ response: "Before I pick, one quick question so the list fits you:", source: "direct", chips })
      mockSendChat.mockResolvedValueOnce({ response: "Done.", source: "direct" })
      await renderReady()
      await ask("gift ideas?", 1)
      await screen.findByRole("button", { name: "Just pick for me" })
      await ask("no, something else entirely", 2)
      await screen.findByText("Done.")
      expect(screen.queryByRole("button", { name: "Just pick for me" })).not.toBeInTheDocument()
    })

    it("keeps a half-typed message when a chip is tapped", async () => {
      mockSendChat.mockResolvedValueOnce({ response: "Before I pick, one quick question so the list fits you:", source: "direct", chips })
      mockSendChat.mockResolvedValueOnce({ response: "Here.", source: "direct" })
      await renderReady()
      await ask("gift ideas?", 1)
      const input = screen.getByPlaceholderText("Ask about any game…")
      await userEvent.type(input, "also what about")
      await userEvent.click(await screen.findByRole("button", { name: "PC" }))
      await waitFor(() => expect(mockSendChat).toHaveBeenCalledTimes(2))
      expect(input).toHaveValue("also what about")
    })

    it("removes the chips while the answer to a tapped chip is loading", async () => {
      mockSendChat.mockResolvedValueOnce({ response: "Before I pick, one quick question so the list fits you:", source: "direct", chips })
      let finish: (v: unknown) => void = () => {}
      mockSendChat.mockReturnValueOnce(new Promise((resolve) => { finish = resolve }))
      await renderReady()
      await ask("gift ideas?", 1)
      await userEvent.click(await screen.findByRole("button", { name: "PC" }))
      await waitFor(() => expect(mockSendChat).toHaveBeenCalledTimes(2))
      expect(screen.queryByRole("button", { name: "PC" })).not.toBeInTheDocument()
      finish({ response: "Here.", source: "direct" })
      await screen.findByText("Here.")
    })

    it("lets a long label wrap instead of overflowing a narrow screen", async () => {
      const long = [{ label: "More " + "Superlongwordwithoutspaces".repeat(2), message: "More x" }]
      mockSendChat.mockResolvedValueOnce({ response: "Before I pick, one quick question so the list fits you:", source: "direct", chips: long })
      await renderReady()
      await ask("gift ideas?", 1)
      expect((await screen.findByRole("button", { name: /Superlong/ })).className).toMatch(/break-words/)
    })

    it("shows nothing extra for an ordinary answer", async () => {
      mockSendChat.mockResolvedValueOnce({ response: "You own 12 games.", source: "direct", chips: [] })
      await renderReady()
      await ask("How many games do I own?", 1)
      await screen.findByText("You own 12 games.")
      expect(screen.queryByRole("group", { name: /quick answers/i })).not.toBeInTheDocument()
    })

    it("groups the chips with a label for screen readers", async () => {
      mockSendChat.mockResolvedValueOnce({ response: "Before I pick, one quick question so the list fits you:", source: "direct", chips })
      await renderReady()
      await ask("gift ideas?", 1)
      expect(await screen.findByRole("group", { name: /quick answers/i })).toBeInTheDocument()
    })
  })

  it("offers to remember an unrecognised word and saves it only after the player picks a meaning", async () => {
    mockSendChat.mockResolvedValueOnce({ response: "I don't recognise 'deckbuilder'.", source: "direct", turn_id: 9, suggest_word: "deckbuilder" })
    await renderReady()
    await ask("which deckbuilder games have I finished?", 1)
    await screen.findByText(/didn.t recognise/i)
    expect(mockAddGlossaryEntry).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole("button", { name: /remember it/i }))
    await userEvent.selectOptions(await screen.findByLabelText(/means/i), "card battler")
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }))
    expect(mockAddGlossaryEntry).toHaveBeenCalledWith({ phrase: "deckbuilder", kind: "genre", target: "card battler" })
  })

  it("does not offer the word again once it was saved", async () => {
    mockSendChat.mockResolvedValueOnce({ response: "I don't recognise 'deckbuilder'.", source: "direct", turn_id: 9, suggest_word: "deckbuilder" })
    await renderReady()
    await ask("which deckbuilder games have I finished?", 1)
    await userEvent.click(await screen.findByRole("button", { name: /remember it/i }))
    await userEvent.selectOptions(await screen.findByLabelText(/means/i), "card battler")
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }))
    await screen.findByText(/^Remembered\./)
    const saved = JSON.parse(localStorage.getItem("ng_chat_sessions") ?? "[]")
    expect(JSON.stringify(saved)).not.toContain("suggestWord")
  })

  it("lets the player retry loading their words and drops a row that is already gone", async () => {
    mockGetGlossary.mockRejectedValueOnce(new Error("down"))
    await renderReady()
    await userEvent.click(screen.getByRole("button", { name: /my words/i }))
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not be loaded/i)
    expect(screen.getByRole("alert")).toHaveClass("text-danger-400")
    await userEvent.click(screen.getByRole("button", { name: /try again/i }))
    expect(await screen.findByText("binned")).toBeInTheDocument()
    mockDeleteGlossaryEntry.mockRejectedValueOnce(new Error("404"))
    mockGetGlossary.mockResolvedValueOnce({ ...glossaryState, entries: [] })
    await userEvent.click(screen.getByRole("button", { name: /remove binned/i }))
    await waitFor(() => expect(screen.queryByText("binned")).not.toBeInTheDocument())
  })

  it("shows the saved words and removes one", async () => {
    await renderReady()
    await userEvent.click(screen.getByRole("button", { name: /my words/i }))
    expect(await screen.findByText("binned")).toBeInTheDocument()
    await userEvent.click(screen.getByRole("button", { name: /remove binned/i }))
    expect(mockDeleteGlossaryEntry).toHaveBeenCalledWith(3)
    await waitFor(() => expect(screen.queryByText("binned")).not.toBeInTheDocument())
  })

  it("shows no thumbs when the answer was not saved", async () => {
    mockSendChat.mockResolvedValueOnce({ response: "You own 12 games.", source: "direct", turn_id: null })
    await renderReady()
    await ask("How many games do I own?", 1)
    await screen.findByText("You own 12 games.")
    expect(screen.queryByRole("button", { name: /good answer/i })).toBeNull()
  })

  it("does not offer Try again when sending the same message again cannot work", async () => {
    const err = Object.assign(new Error('API error 503: {"detail":{"code":"ai_off"}}'), { status: 503 })
    mockSendChat.mockRejectedValueOnce(err)
    await renderReady()
    await ask("How many games do I own?", 1)
    await screen.findByText(/turned off/i)
    expect(screen.queryByRole("button", { name: /try again/i })).toBeNull()
  })

  it("puts focus back in the message box after Try again", async () => {
    mockSendChat
      .mockRejectedValueOnce({ status: 503, code: "unreachable" })
      .mockResolvedValueOnce({ response: "You own 12 games.", source: "model", dropped_sentences: 0 })
    await renderReady()
    await ask("How many games do I own?", 1)
    await userEvent.click(await screen.findByRole("button", { name: /try again/i }))
    await screen.findByText("You own 12 games.")
    await waitFor(() => expect(screen.getByRole("textbox")).toHaveFocus())
  })

  it("does not offer Try again after the player stopped an answer", async () => {
    mockSendChat.mockRejectedValueOnce(Object.assign(new Error("aborted"), { name: "AbortError" }))
    await renderReady()
    await ask("How many games do I own?", 1)
    await screen.findByText(/You stopped this answer/)
    expect(screen.queryByRole("button", { name: /try again/i })).toBeNull()
  })
})

describe("ChatPage scrolling", () => {
  beforeEach(() => {
    mockSendChat.mockReset()
    vi.mocked(Element.prototype.scrollIntoView).mockClear()
    localStorage.clear()
  })

  afterEach(async () => {
    await new Promise((resolve) => setTimeout(resolve, 900))
  })

  it("leaves an empty thread's starter prompts at the top", async () => {
    await renderReady()
    expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled()
  })

  it("follows the latest turn once the thread has one", async () => {
    mockSendChat.mockResolvedValueOnce({ response: "Hades." })
    await renderReady()

    await ask("What should I play?", 1)
    await screen.findByText("Hades.")

    expect(Element.prototype.scrollIntoView).toHaveBeenCalled()
  })
})

describe("ChatPage touch targets", () => {
  beforeEach(() => {
    mockSendChat.mockReset()
    localStorage.clear()
  })

  afterEach(async () => {
    await new Promise((resolve) => setTimeout(resolve, 900))
  })

  it("makes New chat and the list toggles 44px tall on a phone", async () => {
    await renderReady()
    expect(screen.getByRole("button", { name: /New chat/ }).className).toContain("max-md:min-h-11")
    for (const name of ["Open chat list", "Close chat list"]) {
      const cls = screen.getByRole("button", { name }).className
      expect(cls, name).toContain("max-md:min-h-11")
      expect(cls, name).toContain("max-md:min-w-11")
    }
  })

  it("keeps the delete control reachable without hover and 44px on touch", async () => {
    await renderReady()
    const del = screen.getByRole("button", { name: "Delete chat" })
    expect(del.className).toContain("pointer-coarse:opacity-100")
    expect(del.className).toContain("focus-visible:opacity-100")
    expect(del.className).toContain("pointer-coarse:min-h-11")
    expect(del.className).toContain("pointer-coarse:min-w-11")
  })

  it("makes the suggested prompts at least 44px tall", async () => {
    await renderReady()
    expect(screen.getByRole("button", { name: "What's my most played game?" }).className).toContain("min-h-11")
  })

  it("gives the assistant its own icon instead of the For You sparkles", async () => {
    const { container } = render(<ChatPage />)
    await screen.findByRole("heading", { level: 2, name: "New chat" })
    expect(container.querySelector(".lucide-bot")).not.toBeNull()
    expect(container.querySelector(".lucide-sparkles")).toBeNull()
  })
})

describe("ChatPage model warm-up", () => {
  beforeEach(() => {
    mockWarmAssistantSoon.mockReset()
    localStorage.clear()
  })

  afterEach(async () => {
    await new Promise((resolve) => setTimeout(resolve, 900))
  })

  // specs/model-lifecycle.md Phase 2: opening chat starts loading the model,
  // so the first answer does not also pay the cold load.
  it("asks the assistant to warm up when the page opens", async () => {
    await renderReady()
    expect(mockWarmAssistantSoon).toHaveBeenCalledOnce()
  })
})


describe("ChatPage with the AI turned off", () => {
  beforeEach(() => {
    mockSendChat.mockReset()
    mockWarmAssistantSoon.mockReset()
    mockGetLlmStatus.mockReset().mockResolvedValue({ state: "disabled", model: "m", expires_at: null })
    resetAiEnabledCache()
    localStorage.clear()
  })

  afterEach(async () => {
    await new Promise((resolve) => setTimeout(resolve, 900))
  })

  it("shows a short notice instead of the chat box, and never warms the model", async () => {
    render(<ChatPage />)
    expect(await screen.findByText(/AI is turned off/i)).toBeInTheDocument()
    expect(screen.getByText(/next-game ai on/)).toBeInTheDocument()
    expect(screen.queryByPlaceholderText("Ask about any game…")).not.toBeInTheDocument()
    expect(mockWarmAssistantSoon).not.toHaveBeenCalled()
  })
})

describe("ChatPage waking-up note", () => {
  beforeEach(() => {
    mockSendChat.mockReset()
    resetAiEnabledCache()
    localStorage.clear()
  })
  afterEach(async () => {
    await new Promise((resolve) => setTimeout(resolve, 900))
  })

  it("shows the note while the model is unloaded", async () => {
    mockGetLlmStatus.mockReset().mockResolvedValue({ state: "unloaded", model: "m", expires_at: null })
    render(<ChatPage />)
    expect(await screen.findByText(/Waking up the assistant/)).toBeInTheDocument()
  })

  it("shows no note when the model is already loaded", async () => {
    mockGetLlmStatus.mockReset().mockResolvedValue({ state: "loaded", model: "m", expires_at: null })
    render(<ChatPage />)
    await screen.findByRole("heading", { level: 2, name: "New chat" })
    expect(screen.queryByText(/Waking up the assistant/)).not.toBeInTheDocument()
  })

  it("shows only the AI-off notice, not the waking note, when the AI is turned off", async () => {
    mockGetLlmStatus.mockReset().mockResolvedValue({ state: "disabled", model: "m", expires_at: null })
    render(<ChatPage />)
    expect(await screen.findByText(/AI is turned off/)).toBeInTheDocument()
    expect(screen.queryByText(/Waking up the assistant/)).not.toBeInTheDocument()
  })
})
