"use client"

import { useEffect, useState } from "react"
import { getLlmStatus } from "@/lib/api"

/**
 * Where the chat model is on its way up (specs/model-lifecycle.md, Phase 2).
 *
 * - `checking`    first answer not back yet (show nothing)
 * - `waking`      the model is not loaded yet; a first answer can take a minute
 * - `ready`       loaded, or the status could not be read (show nothing)
 * - `slow`        still not loaded after `giveUpMs`; polling stops
 * - `unavailable` the model server cannot be reached; polling stops
 *
 * A failed status call counts as `ready`: the note is a courtesy and must
 * never get in the way of a feature that may well work.
 */
export type AssistantReadiness = "checking" | "waking" | "ready" | "slow" | "unavailable"

export interface ReadinessOptions {
  pollMs?: number
  giveUpMs?: number
}

export function useAssistantReadiness({ pollMs = 3000, giveUpMs = 120_000 }: ReadinessOptions = {}): AssistantReadiness {
  const [readiness, setReadiness] = useState<AssistantReadiness>("checking")

  useEffect(() => {
    let active = true
    let timer: ReturnType<typeof setTimeout> | undefined
    const startedAt = Date.now()

    const check = async () => {
      let next: AssistantReadiness
      try {
        const { state } = await getLlmStatus()
        if (state === "unavailable") next = "unavailable"
        else if (state === "unloaded") next = Date.now() - startedAt >= giveUpMs ? "slow" : "waking"
        else next = "ready" // loaded; "disabled" is handled by the AI-off notice
      } catch {
        next = "ready"
      }
      if (!active) return
      setReadiness(next)
      if (next === "waking") timer = setTimeout(check, pollMs)
    }
    check()

    return () => {
      active = false
      if (timer) clearTimeout(timer)
    }
  }, [pollMs, giveUpMs])

  return readiness
}
