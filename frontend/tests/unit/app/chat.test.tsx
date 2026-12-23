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
vi.mock("@/lib/api", () => ({
  sendChat: (...args: unknown[]) => mockSendChat(...args),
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

    expect(mockSendChat.mock.calls[0]).toEqual(["What's my most played game?", { history: [] }])
    expect(mockSendChat.mock.calls[1]).toEqual([
      "Have I finished it?",
      {
        history: [
          { role: "user", content: "What's my most played game?" },
          { role: "assistant", content: "Assassin's Creed Shadows, 225.7h." },
        ],
      },
    ])
  })

  it("never sends a failed turn's synthetic message back as history", async () => {
    mockSendChat.mockRejectedValueOnce(new Error("down")).mockResolvedValueOnce({ response: "ok" })
    await renderReady()

    await ask("How many games do I own?", 1)
    await screen.findByText(/couldn't get an answer/)
    await ask("How many games do I own?", 2)

    expect(mockSendChat.mock.calls[1][1]).toEqual({
      history: [{ role: "user", content: "How many games do I own?" }],
    })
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

  function failure(status: number, detail: string) {
    const err = new Error(`API error ${status}: ${JSON.stringify({ detail })}`) as Error & { status: number }
    err.status = status
    return err
  }

  it("shows a different message for a busy assistant and a timeout", async () => {
    mockSendChat
      .mockRejectedValueOnce(failure(503, "The AI assistant is busy right now"))
      .mockRejectedValueOnce(failure(504, "took too long"))
    await renderReady()

    await ask("first", 1)
    await screen.findByText(/busy with another task/)
    await ask("second", 2)
    await screen.findByText(/took too long to answer/)
  })

  it("never sends a failed turn, or an empty one, back as history", async () => {
    mockSendChat
      .mockRejectedValueOnce(failure(503, "down"))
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
    expect(await screen.findByRole("status")).toHaveTextContent("Waking up the assistant")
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
