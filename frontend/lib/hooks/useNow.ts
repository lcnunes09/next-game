"use client"

import { useEffect, useState } from "react"

/** The current time in ms, refreshed on an interval so "7h ago" and "outdated" stay true on a long-open page. */
export function useNow(intervalMs: number = 60_000): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), intervalMs)
    return () => clearInterval(id)
  }, [intervalMs])
  return now
}
