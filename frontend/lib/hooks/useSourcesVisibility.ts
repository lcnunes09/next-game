"use client"

import { useCallback, useState } from "react"
import type { SyncStatus } from "@/lib/api"
import {
  attentionDotFor,
  errorSignature,
  isCardVisible,
  loadSourcesHidden,
  saveSourcesHidden,
} from "@/lib/syncSources"

/**
 * Whether the library sources card shows, shared by the card and its header toggle.
 * `readyNoticeUp` keeps a card with no remembered choice open until the ready notice is dismissed.
 */
export function useSourcesVisibility(status: SyncStatus | null, now: number, readyNoticeUp: boolean = false) {
  // The card only renders once a status arrives, after hydration, so reading
  // localStorage in the initial state cannot differ from the server's HTML.
  const [hidden, setHidden] = useState<boolean | null>(loadSourcesHidden)
  // The error set the owner hid the card over; see isCardVisible.
  const [acknowledged, setAcknowledged] = useState<string | null>(null)

  if (acknowledged !== null && errorSignature(status) === null) setAcknowledged(null)

  const visible = isCardVisible(hidden, status, now, acknowledged, readyNoticeUp)

  const toggle = useCallback(() => {
    setHidden(visible)
    setAcknowledged(visible ? errorSignature(status) : null)
    saveSourcesHidden(visible)
  }, [visible, status])

  return { visible, toggle, dot: attentionDotFor(status, now) }
}
