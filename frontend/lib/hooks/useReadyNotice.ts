"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import type { SyncStatus } from "@/lib/api"
import { loadReadyNoticeDismissed, readyNoticeFor, saveReadyNoticeDismissed } from "@/lib/syncSources"

/**
 * The one-time "library ready" notice. Dismissing it is remembered in this
 * browser, and focus then moves to `focusTarget()` (read after the page has
 * re-rendered, so it can depend on whether the sources card is still shown).
 */
export function useReadyNotice(status: SyncStatus | null, focusTarget: () => HTMLElement | null) {
  // The notice needs a status, which only arrives after hydration, so reading
  // localStorage here cannot change the server's HTML.
  const [dismissed, setDismissed] = useState(loadReadyNoticeDismissed)
  // Set by dismiss() only, so a dismissal remembered from an earlier visit never steals focus.
  const moveFocus = useRef(false)

  useEffect(() => {
    if (!dismissed || !moveFocus.current) return
    moveFocus.current = false
    focusTarget()?.focus()
  }, [dismissed, focusTarget])

  const dismiss = useCallback(() => {
    saveReadyNoticeDismissed()
    moveFocus.current = true
    setDismissed(true)
  }, [])

  return { notice: dismissed ? null : readyNoticeFor(status), dismiss }
}
