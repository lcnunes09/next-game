"use client"

import { useState, useRef, useEffect, useCallback } from "react"
import { Send, Bot, Plus, Trash2, MessageSquare, CloudOff, PanelLeft, X, Square } from "lucide-react"
import { PageHeader } from "@/components/layout/PageHeader"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { cn } from "@/lib/utils"
import { navIcon } from "@/lib/nav"
import { AnswerBadge } from "@/components/chat/AnswerBadge"
import { AnswerFeedback } from "@/components/chat/AnswerFeedback"
import { GlossaryPanel, type GlossaryEntryRow } from "@/components/chat/GlossaryPanel"
import { GlossarySuggestion } from "@/components/chat/GlossarySuggestion"
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog"
import { ChatGameCards } from "@/components/chat/ChatGameCards"
import type { ChatGameRef } from "@/types"
import {
  chatErrorMessage, isRetryableChatError, CHAT_TIMEOUT_MS, GENERIC_CHAT_ERROR, MAX_CHAT_MESSAGE_CHARS, STILL_WORKING_MS, STOPPED_CHAT_MESSAGE,
} from "@/lib/chatErrors"
import { sendChat, sendChatFeedback, getGlossary, addGlossaryEntry, deleteGlossaryEntry, loadChatSessions, saveChatSession, deleteChatSession, type ChatChip, type ChatTurn } from "@/lib/api"
import { useSession } from "@/components/SessionProvider"
import { warmAssistantSoon } from "@/lib/assistantWarmup"
import { useAiEnabled } from "@/lib/hooks/useAiEnabled"
import { AiOffNotice } from "@/components/AiOffNotice"
import { AssistantWakeNote } from "@/components/AssistantWakeNote"
import { QuestionChips } from "@/components/chat/QuestionChips"

interface Message {
  role: "user" | "assistant"
  content: string
  /** A synthetic "assistant is unavailable" message — shown in the thread
   *  and persisted, but never sent back to the backend as history. */
  error?: true
  /** How the backend made an assistant answer (see AnswerBadge). */
  source?: string
  dropped?: number
  /** Library games the answer names, shown as cards under it. */
  games?: ChatGameRef[]
  /** The saved turn this answer was kept as, for thumbs and notes. */
  turnId?: number
  /** A word the chat did not recognise, offered to the player to teach. */
  suggestWord?: string
  /** Tap-to-answer buttons, when this answer is a clarifying question. */
  chips?: ChatChip[]
  /** An error turn the player may send again (not one they stopped). */
  retryable?: true
}

//: How many prior turns go back with each message. The backend trims
//: further; this only bounds the request.
const HISTORY_TURNS = 10
/** The backend refuses a thread longer than this; the oldest turns drop first. */
const MAX_STORED_MESSAGES = 500

interface ChatSession {
  id: string
  title: string
  messages: Message[]
  createdAt: string
  updatedAt: string
}

// ── localStorage helpers (offline fallback) ───────────────────────────────────
const LS_KEY = "ng_chat_sessions"
const LS_ACTIVE = "ng_chat_active"

function lsLoad(): ChatSession[] {
  try { return JSON.parse(localStorage.getItem(LS_KEY) ?? "[]") } catch { return [] }
}
function lsSave(sessions: ChatSession[]) {
  try { localStorage.setItem(LS_KEY, JSON.stringify(sessions)) } catch {}
}

function makeId() {
  return `chat_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`
}

function newSession(): ChatSession {
  const now = new Date().toISOString()
  return { id: makeId(), title: "New chat", messages: [], createdAt: now, updatedAt: now }
}

// Mostly questions about the player's own library — the answers the
// assistant is actually grounded in — with one general one.
const SUGGESTED_PROMPTS = [
  "What's my most played game?",
  "How many games are in my backlog?",
  "What RPGs do I have in my backlog?",
  "What have I played recently?",
  "Which of my games are on Game Pass?",
  "What makes From Software games special?",
]

function ChatPageBody() {
  const { steamId } = useSession()
  const [chatSessions, setChatSessions] = useState<ChatSession[]>([])
  const [activeId, setActiveId] = useState<string>("")
  const [input, setInput] = useState("")
  const abortRef = useRef<AbortController | null>(null)
  const inputRef = useRef<HTMLInputElement | null>(null)
  // What a screen reader is told about the turn in progress.
  const [liveStatus, setLiveStatus] = useState("")
  const [loading, setLoading] = useState(false)
  const [wordsOpen, setWordsOpen] = useState(false)
  const [glossary, setGlossary] = useState<{ enabled: boolean; entries: GlossaryEntryRow[] } | null>(null)
  const [glossaryFailed, setGlossaryFailed] = useState(false)
  const [deleteConfirmId, setDeleteConfirmId] = useState<string | null>(null)
  const [syncing, setSyncing] = useState(false)
  const [offline, setOffline] = useState(false)
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const bottomRef = useRef<HTMLDivElement>(null)
  // Debounce timer for saving to DB after user activity
  const saveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  // The chat model unloads when idle; start loading it now so the cold load
  // overlaps typing the first question (specs/model-lifecycle.md, Phase 2).
  useEffect(() => { warmAssistantSoon() }, [])

  // The input is disabled while an answer is pending, which drops focus. Once
  // the turn ends, hand it back so the player can keep typing.
  const focusAfterTurn = useRef(false)
  useEffect(() => {
    if (!loading && focusAfterTurn.current) {
      focusAfterTurn.current = false
      inputRef.current?.focus()
    }
  }, [loading])

  // ── Load sessions on mount ──────────────────────────────────────────────────
  useEffect(() => {
    (async () => {
      // Try to load from DB first; fall back to localStorage
      setSyncing(true)
      try {
        const remote = await loadChatSessions()
        if (remote.length > 0) {
          const sessions: ChatSession[] = remote.map((r) => ({
            id: r.id,
            title: r.title,
            messages: r.messages as Message[],
            createdAt: r.created_at,
            updatedAt: r.updated_at,
          }))
          setChatSessions(sessions)
          lsSave(sessions)
          const lastActive = localStorage.getItem(LS_ACTIVE)
          setActiveId(sessions.find((s) => s.id === lastActive) ? lastActive! : sessions[0].id)
        } else {
          // No remote sessions — check localStorage
          const local = lsLoad()
          if (local.length > 0) {
            setChatSessions(local)
            setActiveId(local[0].id)
            // Upload local sessions to DB
            for (const sess of local) {
              await saveChatSession(sess).catch(() => null)
            }
          } else {
            const fresh = newSession()
            setChatSessions([fresh])
            lsSave([fresh])
            setActiveId(fresh.id)
          }
        }
        setOffline(false)
      } catch {
        // DB unreachable — use localStorage
        setOffline(true)
        const local = lsLoad()
        if (local.length > 0) {
          setChatSessions(local)
          const lastActive = localStorage.getItem(LS_ACTIVE)
          setActiveId(local.find((s) => s.id === lastActive) ? lastActive! : local[0].id)
        } else {
          const fresh = newSession()
          setChatSessions([fresh])
          lsSave([fresh])
          setActiveId(fresh.id)
        }
      } finally {
        setSyncing(false)
      }
    })()
  }, [])

  useEffect(() => {
    if (activeId) localStorage.setItem(LS_ACTIVE, activeId)
  }, [activeId])

  // ── Persist session to DB (debounced) ─────────────────────────────────────
  const persistSession = useCallback((session: ChatSession) => {
    if (!steamId || offline) return
    if (saveTimerRef.current) clearTimeout(saveTimerRef.current)
    saveTimerRef.current = setTimeout(() => {
      saveChatSession({ ...session, messages: session.messages.slice(-MAX_STORED_MESSAGES) }).catch(() => setOffline(true))
    }, 800)
  }, [steamId, offline])

  const activeSession = chatSessions.find((s) => s.id === activeId) ?? null
  const activeMessages = activeSession?.messages ?? []

  // An empty thread shows the starter prompts from the top; only a thread
  // with turns follows the latest one.
  const hasTurns = activeMessages.length > 0
  useEffect(() => {
    if (hasTurns || loading) bottomRef.current?.scrollIntoView({ behavior: "smooth" })
  }, [chatSessions, activeId, loading, hasTurns])

  // ── Mutations ──────────────────────────────────────────────────────────────
  function newChat() {
    const fresh = newSession()
    const updated = [fresh, ...chatSessions]
    setChatSessions(updated)
    lsSave(updated)
    setActiveId(fresh.id)
    setInput("")
    setSidebarOpen(false)
    if (steamId && !offline) {
      saveChatSession(fresh).catch(() => setOffline(true))
    }
  }

  function selectChat(id: string) {
    setActiveId(id)
    setInput("")
    setDeleteConfirmId(null)
    setSidebarOpen(false)
  }

  async function deleteChat(id: string) {
    const updated = chatSessions.filter((s) => s.id !== id)
    if (updated.length === 0) {
      const fresh = newSession()
      updated.push(fresh)
      if (steamId && !offline) saveChatSession(fresh).catch(() => null)
    }
    setChatSessions(updated)
    lsSave(updated)
    if (activeId === id) setActiveId(updated[0].id)
    setDeleteConfirmId(null)
    if (steamId && !offline) {
      deleteChatSession(id).catch(() => null)
    }
  }

  const updateSession = useCallback((id: string, messages: Message[], title?: string) => {
    setChatSessions((prev) => {
      const now = new Date().toISOString()
      const updated = prev.map((s) =>
        s.id === id
          ? { ...s, messages, title: title ?? s.title, updatedAt: now }
          : s
      )
      lsSave(updated)
      const changed = updated.find((s) => s.id === id)
      if (changed) persistSession(changed)
      return updated
    })
  }, [persistSession])

  // ── Send message ──────────────────────────────────────────────────────────
  async function send(text: string, base: Message[] = activeMessages, keepDraft = false) {
    if (!text.trim() || !steamId || loading || !activeId) return
    // A tapped chip must not wipe what the player was typing.
    if (!keepDraft) setInput("")

    const newMessages: Message[] = [...base, { role: "user", content: text }]
    const isFirst = base.length === 0
    const title = isFirst ? text.slice(0, 50) + (text.length > 50 ? "…" : "") : undefined
    updateSession(activeId, newMessages, title)
    setLoading(true)
    focusAfterTurn.current = true
    const controller = new AbortController()
    abortRef.current = controller
    let timedOut = false
    const timer = setTimeout(() => { timedOut = true; controller.abort() }, CHAT_TIMEOUT_MS)
    const stillWorking = setTimeout(() => setLiveStatus("Still working on your question…"), STILL_WORKING_MS)
    setLiveStatus("")
    let outcome = "Answer received."

    const history: ChatTurn[] = base
      .filter((m) => !m.error && m.content.trim() !== "")
      .slice(-HISTORY_TURNS)
      .map(({ role, content }) => ({ role, content }))

    try {
      const { response, source, dropped_sentences, games, turn_id, suggest_word, chips } = await sendChat(text, { history, thread_id: activeId, signal: controller.signal })
      // An empty answer is stored as a failed turn, never as a real one:
      // sent back later as history it would be refused by the backend.
      const answer = (response ?? "").trim()
      updateSession(
        activeId,
        [...newMessages, answer
          ? { role: "assistant", content: response, source, dropped: dropped_sentences, games, ...(turn_id != null ? { turnId: turn_id } : {}), ...(suggest_word ? { suggestWord: suggest_word } : {}), ...(chips?.length ? { chips } : {}) }
          : { role: "assistant", content: GENERIC_CHAT_ERROR, error: true, retryable: true }],
      )
    } catch (err) {
      const aborted = (err as { name?: string } | null)?.name === "AbortError"
      outcome = timedOut ? "The request timed out." : aborted ? "Answer stopped." : "The answer could not be sent."
      const content = timedOut
        ? chatErrorMessage({ status: 504 })
        : aborted ? STOPPED_CHAT_MESSAGE : chatErrorMessage(err)
      updateSession(activeId, [
        ...newMessages,
        { role: "assistant", content, error: true, ...(aborted && !timedOut || !isRetryableChatError(err) ? {} : { retryable: true as const }) },
      ])
    } finally {
      clearTimeout(timer)
      clearTimeout(stillWorking)
      abortRef.current = null
      setLiveStatus(outcome)
      setLoading(false)
    }
  }

  function clearSuggestion(index: number) {
    if (!activeId) return
    updateSession(activeId, activeMessages.map((m, j) => (j === index ? { ...m, suggestWord: undefined } : m)))
  }

  async function openWords() {
    setWordsOpen(true)
    setGlossaryFailed(false)
    try {
      setGlossary(await getGlossary())
    } catch {
      setGlossaryFailed(true)
    }
  }

  async function removeWord(id: number) {
    try {
      await deleteGlossaryEntry(id)
    } catch (err) {
      // The word may already be gone (another tab, the command line): show the real list.
      await openWords()
      throw err
    }
    setGlossary((g) => (g ? { ...g, entries: g.entries.filter((e) => e.id !== id) } : g))
  }

  /** Send the last question again: the failed turn and the question it was
   *  for are replaced, so the thread does not repeat the question. */
  function retryLast() {
    const last = activeMessages[activeMessages.length - 1]
    const asked = activeMessages[activeMessages.length - 2]
    if (!last?.retryable || asked?.role !== "user") return
    void send(asked.content, activeMessages.slice(0, -2))
  }

  return (
    <>
      <PageHeader
        title="AI Chat"
        icon={navIcon("/chat")}
        subtitle="Powered by local LLM — ask anything about games"
      />

      <AssistantWakeNote className="mb-3" />

      {sidebarOpen && (
        <div
          className="fixed inset-0 z-40 bg-black/50 md:hidden"
          aria-hidden="true"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      <div className="flex h-[calc(100dvh-var(--spacing-navbar)-10rem-var(--bottom-nav))] md:h-[calc(100dvh-var(--spacing-navbar)-8rem-var(--bottom-nav))] overflow-hidden rounded-xl border border-bg-border bg-bg-card">
        {/* ── Sidebar — a static column at md+, a slide-in drawer below it ── */}
        <aside
          className={cn(
            "fixed inset-y-0 left-0 z-50 flex w-72 flex-col border-r border-bg-border bg-bg-surface transition-transform duration-200 md:static md:z-auto md:w-64 md:translate-x-0",
            sidebarOpen ? "translate-x-0" : "-translate-x-full"
          )}
        >
          <div className="p-3 border-b border-bg-border flex items-center gap-2">
            <button
              onClick={newChat}
              className="flex-1 flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium max-md:min-h-11 bg-purple-600/15 border border-purple-600/25 text-purple-300 hover:bg-purple-600/25 transition-colors"
            >
              <Plus className="h-4 w-4" />
              New chat
            </button>
            {offline && (
              <div title="Chats saved locally — DB unreachable">
                <CloudOff className="h-4 w-4 text-warning-400 shrink-0" />
              </div>
            )}
            <button
              onClick={() => setSidebarOpen(false)}
              aria-label="Close chat list"
              className="inline-flex items-center justify-center shrink-0 text-text-muted hover:text-text-primary md:hidden max-md:min-h-11 max-md:min-w-11"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          <div className="flex-1 overflow-y-auto p-2 space-y-0.5">
            {syncing && (
              <p className="text-xs text-text-muted text-center mt-4 px-2 animate-pulse">Loading chats…</p>
            )}
            {!syncing && chatSessions.length === 0 && (
              <p className="text-xs text-text-muted text-center mt-6 px-2">No chats yet. Start one!</p>
            )}
            {chatSessions.map((cs) => (
              <div
                key={cs.id}
                className={cn(
                  "group relative flex items-center gap-2 rounded-lg px-3 py-2 cursor-pointer transition-colors",
                  cs.id === activeId
                    ? "bg-purple-600/15 text-text-primary"
                    : "text-text-muted hover:bg-bg-elevated hover:text-text-secondary"
                )}
                onClick={() => selectChat(cs.id)}
              >
                <MessageSquare className="h-3.5 w-3.5 shrink-0 opacity-60" />
                <span className="flex-1 text-xs truncate">{cs.title}</span>

                {deleteConfirmId === cs.id ? (
                  <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
                    <button
                      onClick={() => deleteChat(cs.id)}
                      className="text-2xs text-danger-400 hover:text-danger-300 font-medium pointer-coarse:min-h-11 pointer-coarse:px-2"
                    >
                      Delete
                    </button>
                    <button
                      onClick={() => setDeleteConfirmId(null)}
                      className="text-2xs text-text-muted hover:text-text-secondary pointer-coarse:min-h-11 pointer-coarse:px-2"
                    >
                      Cancel
                    </button>
                  </div>
                ) : (
                  <button
                    onClick={(e) => { e.stopPropagation(); setDeleteConfirmId(cs.id) }}
                    className="inline-flex items-center justify-center opacity-0 group-hover:opacity-100 focus-visible:opacity-100 pointer-coarse:opacity-100 pointer-coarse:min-h-11 pointer-coarse:min-w-11 text-text-muted hover:text-danger-400 transition-all"
                    title="Delete chat"
                    aria-label="Delete chat"
                  >
                    <Trash2 className="h-3 w-3" />
                  </button>
                )}
              </div>
            ))}
          </div>
        </aside>

        {/* ── Chat area ── */}
        <section aria-label="Conversation" className="flex-1 flex flex-col min-w-0">
          <div className="px-4 py-4 md:px-6 border-b border-bg-border flex items-center gap-3">
            <button
              onClick={() => setSidebarOpen(true)}
              aria-label="Open chat list"
              className="inline-flex items-center justify-center shrink-0 text-text-muted hover:text-text-primary md:hidden max-md:min-h-11 max-md:min-w-11"
            >
              <PanelLeft className="h-5 w-5" />
            </button>
            {activeSession && (
              <h2 className="min-w-0 truncate text-sm font-medium text-text-primary">{activeSession.title}</h2>
            )}
          </div>

          {/* Messages */}
          <div className="flex-1 overflow-y-auto px-6 py-4 space-y-4">
            {activeMessages.length === 0 && !loading && (
              <div className="flex flex-col items-center justify-center min-h-full text-center gap-6">
                <div className="h-16 w-16 rounded-xl bg-purple-600/15 border border-purple-600/25 flex items-center justify-center">
                  <Bot className="h-8 w-8 text-purple-400" />
                </div>
                <div>
                  <h3 className="font-orbitron text-base text-text-primary mb-1">Ask me anything</h3>
                  <p className="text-sm text-text-muted">Game recommendations, lore, tips, comparisons…</p>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 w-full max-w-lg">
                  {SUGGESTED_PROMPTS.map((p) => (
                    <button
                      key={p}
                      onClick={() => send(p)}
                      className="min-h-11 rounded-lg border border-bg-border bg-bg-card p-3 text-xs text-text-secondary hover:border-purple-600/30 hover:text-text-primary text-left transition-colors"
                    >
                      {p}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {activeMessages.map((msg, i) => (
              <div key={i} className={cn("flex gap-3", msg.role === "user" ? "justify-end" : "justify-start")}>
                {msg.role === "assistant" && (
                  <div className="h-8 w-8 flex-shrink-0 rounded-lg bg-purple-600/20 border border-purple-600/30 flex items-center justify-center">
                    <Bot className="h-4 w-4 text-purple-400" />
                  </div>
                )}
                <div
                  className={cn(
                    "max-w-[75%] rounded-xl px-4 py-3 text-sm leading-relaxed whitespace-pre-wrap",
                    msg.role === "user"
                      ? "bg-purple-600/20 text-text-primary border border-purple-600/25"
                      : "bg-bg-card border border-bg-border text-text-secondary"
                  )}
                >
                  {msg.content}
                  {msg.role === "assistant" && <AnswerBadge source={msg.source} dropped={msg.dropped} />}
                  {msg.role === "assistant" && <ChatGameCards games={msg.games} />}
                  {msg.role === "assistant" && !msg.error && i === activeMessages.length - 1 && (
                    <QuestionChips chips={msg.chips} disabled={loading} onPick={(message) => send(message, activeMessages, true)} />
                  )}
                  {msg.role === "assistant" && !msg.error && i === activeMessages.length - 1 && (
                    <GlossarySuggestion word={msg.suggestWord} games={msg.games} loadOptions={async () => (await getGlossary()).options} onSave={addGlossaryEntry} onDone={() => clearSuggestion(i)} />
                  )}
                  {msg.role === "assistant" && !msg.error && <AnswerFeedback turnId={msg.turnId} games={msg.games} onSend={sendChatFeedback} />}
                  {msg.retryable && i === activeMessages.length - 1 && !loading && (
                    <div className="mt-2">
                      <Button size="sm" variant="outline" onClick={retryLast}>Try again</Button>
                    </div>
                  )}
                </div>
              </div>
            ))}

            {loading && (
              <div className="flex gap-3">
                <div className="h-8 w-8 flex-shrink-0 rounded-lg bg-purple-600/20 border border-purple-600/30 flex items-center justify-center">
                  <Bot className="h-4 w-4 text-purple-400 animate-pulse" />
                </div>
                <div className="bg-bg-card border border-bg-border rounded-xl px-4 py-3 text-sm text-text-muted flex items-center gap-2">
                  <span className="h-1.5 w-1.5 rounded-full bg-purple-400 animate-bounce [animation-delay:0ms]" />
                  <span className="h-1.5 w-1.5 rounded-full bg-purple-400 animate-bounce [animation-delay:150ms]" />
                  <span className="h-1.5 w-1.5 rounded-full bg-purple-400 animate-bounce [animation-delay:300ms]" />
                </div>
              </div>
            )}

            <div ref={bottomRef} />
          </div>

          {/* Input */}
          <div className="flex gap-2 px-6 py-4 border-t border-bg-border">
            <div data-testid="chat-live-status" role="status" aria-live="polite" className="sr-only">
              {liveStatus}
            </div>
            <div className="flex flex-1 flex-col gap-1">
              <Input
                ref={inputRef}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && !e.shiftKey && send(input)}
                placeholder="Ask about any game…"
                disabled={loading}
                maxLength={MAX_CHAT_MESSAGE_CHARS}
                aria-describedby="chat-char-count"
              />
              {input.length >= CHAR_COUNT_FROM && (
                <span id="chat-char-count" className="self-end text-xs text-text-muted" aria-live="polite">
                  {input.length} / {MAX_CHAT_MESSAGE_CHARS}
                </span>
              )}
            </div>
            {loading ? (
              <Button onClick={() => abortRef.current?.abort()} size="icon" variant="outline" aria-label="Stop answer">
                <Square className="h-4 w-4" />
              </Button>
            ) : (
              <Button onClick={() => send(input)} disabled={!input.trim()} size="icon" aria-label="Send message">
                <Send className="h-4 w-4" />
              </Button>
            )}
          </div>
          <div className="mt-2 text-right">
            <Button size="sm" variant="ghost" onClick={openWords}>My words</Button>
          </div>
          <Dialog open={wordsOpen} onOpenChange={setWordsOpen}>
            <DialogContent>
              <DialogHeader>
                <DialogTitle>Words you taught the chat</DialogTitle>
                <DialogDescription>Saved on this computer only. They never change a figure; they only help the chat understand your wording.</DialogDescription>
              </DialogHeader>
              {glossaryFailed ? (
                <div role="alert" className="text-sm text-danger-400">
                  <p>Your words could not be loaded.</p>
                  <Button size="sm" variant="ghost" onClick={openWords}>Try again</Button>
                </div>
              ) : glossary ? (
                <GlossaryPanel enabled={glossary.enabled} entries={glossary.entries} onDelete={removeWord} />
              ) : (
                <p className="text-sm text-text-muted">Loading…</p>
              )}
            </DialogContent>
          </Dialog>
        </section>
      </div>
    </>
  )
}

/**
 * With the AI turned off (`next-game ai off`) there is nothing to chat with,
 * so the page says so instead of failing on the first message. The body only
 * mounts once the AI is known to be on, so a turned-off AI is never asked to
 * warm up.
 */
/** The counter appears once the message is close to the limit. */
const CHAR_COUNT_FROM = 400

export default function ChatPage() {
  const aiEnabled = useAiEnabled()
  if (aiEnabled === false) {
    return (
      <>
        <PageHeader title="AI Chat" icon={navIcon("/chat")} subtitle="Ask anything about games" />
        <AiOffNotice feature="chat" />
      </>
    )
  }
  if (aiEnabled === null) return null
  return <ChatPageBody />
}
