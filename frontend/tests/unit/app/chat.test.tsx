/**
 * Unit tests for app/(app)/chat/page.tsx — the thread's prior turns go
 * back to the backend as history on every send, and a failed send's
 * synthetic "assistant unavailable" message never does.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"

const mockSendChat = vi.fn()
vi.mock("@/lib/api", () => ({
  sendChat: (...args: unknown[]) => mockSendChat(...args),
  loadChatSessions: vi.fn().mockResolvedValue([]),
  saveChatSession: vi.fn().mockResolvedValue({}),
  deleteChatSession: vi.fn().mockResolvedValue(undefined),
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
    await screen.findByText(/taking a break/)
    await ask("How many games do I own?", 2)

    expect(mockSendChat.mock.calls[1][1]).toEqual({
      history: [{ role: "user", content: "How many games do I own?" }],
    })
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
