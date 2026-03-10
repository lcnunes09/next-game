"use client"

import { useState, useRef, useEffect } from "react"
import { Send, Gamepad2, Sparkles } from "lucide-react"
import { NavBar } from "@/components/NavBar"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { cn } from "@/lib/utils"
import { sendChat } from "@/lib/api"

interface Message {
  role: "user" | "assistant"
  content: string
}

const SUGGESTED_PROMPTS = [
  "What games are similar to Hollow Knight?",
  "Recommend a short RPG I can finish in a weekend",
  "What's special about From Software games?",
  "Best co-op games to play with a friend?",
]

export default function ChatPage() {
  const [session, setSession] = useState<{ steamId: string; name: string; avatar: string } | null>(null)
  const [steamId, setSteamId] = useState("")
  const [messages, setMessages] = useState<Message[]>([])
  const [input, setInput] = useState("")
  const [loading, setLoading] = useState(false)
  const bottomRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    fetch("/api/session")
      .then((r) => r.json())
      .then((s) => {
        if (s?.steamId) { setSession(s); setSteamId(s.steamId) }
      })
  }, [])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" })
  }, [messages])

  async function send(text: string) {
    if (!text.trim() || !steamId || loading) return
    setInput("")
    setMessages((m) => [...m, { role: "user", content: text }])
    setLoading(true)
    try {
      const { response } = await sendChat(steamId, text)
      setMessages((m) => [...m, { role: "assistant", content: response }])
    } catch {
      setMessages((m) => [...m, { role: "assistant", content: "Sorry, couldn't connect to the AI. Is Ollama running?" }])
    } finally {
      setLoading(false)
    }
  }

  return (
    <>
      {session && <NavBar session={session} />}

      <main className="mx-auto max-w-3xl px-4 md:px-6 py-6 flex flex-col" style={{ height: "calc(100vh - 56px)" }}>
        <div className="mb-4">
          <h1 className="font-orbitron text-xl font-bold">
            <span className="gaming-gradient">AI Gaming Assistant</span>
          </h1>
          <p className="text-sm text-text-muted">Powered by local LLM — ask anything about games</p>
        </div>

        {/* Messages */}
        <div className="flex-1 overflow-y-auto space-y-4 pb-4">
          {messages.length === 0 && (
            <div className="flex flex-col items-center justify-center h-full text-center gap-6">
              <div className="h-16 w-16 rounded-2xl bg-purple-600/15 border border-purple-600/25 flex items-center justify-center">
                <Sparkles className="h-8 w-8 text-purple-400" />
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
                    className="rounded-lg border border-bg-border bg-bg-card p-3 text-xs text-text-secondary hover:border-purple-600/30 hover:text-text-primary text-left transition-colors"
                  >
                    {p}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((msg, i) => (
            <div key={i} className={cn("flex gap-3", msg.role === "user" ? "justify-end" : "justify-start")}>
              {msg.role === "assistant" && (
                <div className="h-8 w-8 flex-shrink-0 rounded-lg bg-purple-600/20 border border-purple-600/30 flex items-center justify-center">
                  <Sparkles className="h-4 w-4 text-purple-400" />
                </div>
              )}
              <div
                className={cn(
                  "max-w-[75%] rounded-xl px-4 py-3 text-sm leading-relaxed",
                  msg.role === "user"
                    ? "bg-purple-600/20 text-text-primary border border-purple-600/25"
                    : "bg-bg-card border border-bg-border text-text-secondary"
                )}
              >
                {msg.content}
              </div>
            </div>
          ))}

          {loading && (
            <div className="flex gap-3">
              <div className="h-8 w-8 flex-shrink-0 rounded-lg bg-purple-600/20 border border-purple-600/30 flex items-center justify-center">
                <Sparkles className="h-4 w-4 text-purple-400 animate-pulse" />
              </div>
              <div className="bg-bg-card border border-bg-border rounded-xl px-4 py-3 text-sm text-text-muted flex items-center gap-2">
                <span className="h-1.5 w-1.5 rounded-full bg-purple-400 animate-bounce" style={{ animationDelay: "0ms" }} />
                <span className="h-1.5 w-1.5 rounded-full bg-purple-400 animate-bounce" style={{ animationDelay: "150ms" }} />
                <span className="h-1.5 w-1.5 rounded-full bg-purple-400 animate-bounce" style={{ animationDelay: "300ms" }} />
              </div>
            </div>
          )}

          <div ref={bottomRef} />
        </div>

        {/* Input */}
        <div className="flex gap-2 pt-2 border-t border-bg-border">
          <Input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && !e.shiftKey && send(input)}
            placeholder="Ask about any game…"
            disabled={loading}
            className="flex-1"
          />
          <Button onClick={() => send(input)} disabled={loading || !input.trim()} size="icon">
            <Send className="h-4 w-4" />
          </Button>
        </div>
      </main>
    </>
  )
}
