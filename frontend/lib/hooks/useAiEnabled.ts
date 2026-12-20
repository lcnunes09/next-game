"use client"

import { useEffect, useState } from "react"
import { getLlmStatus } from "@/lib/api"

/**
 * Whether the AI (the local Ollama model) is turned on, from the backend's
 * `GET /api/llm/status` (specs/model-lifecycle.md, Phase 4).
 *
 * Returns `null` while unknown, `false` only when the backend says the AI is
 * disabled (`next-game ai off`), and `true` otherwise. A failed status call
 * counts as on, so a hiccup never hides a feature that works.
 *
 * The answer is fetched once and shared by every component on the page; the
 * setting only changes when the owner runs a command and the app restarts, so
 * a reload picks it up.
 */
let cached: Promise<boolean> | null = null

function fetchAiEnabled(): Promise<boolean> {
  if (!cached) {
    cached = getLlmStatus().then(
      (status) => status.state !== "disabled",
      () => true
    )
  }
  return cached
}

/** For tests: forget the shared answer. */
export function resetAiEnabledCache(): void {
  cached = null
}

export function useAiEnabled(): boolean | null {
  const [enabled, setEnabled] = useState<boolean | null>(null)
  useEffect(() => {
    let active = true
    fetchAiEnabled().then((value) => {
      if (active) setEnabled(value)
    })
    return () => {
      active = false
    }
  }, [])
  return enabled
}
