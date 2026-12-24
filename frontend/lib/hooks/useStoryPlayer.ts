"use client"

import { useCallback, useEffect, useRef, useState } from "react"

const TICK_MS = 100

/**
 * Drives a tap-through story: which card is showing, how far through it the
 * timer is (0 to 1), and whether it is paused. Moving by hand restarts the
 * timer; the last card stays on screen instead of looping.
 */
export function useStoryPlayer({
  count,
  durationMs,
  autoplay,
}: {
  count: number
  durationMs: number
  autoplay: boolean
}) {
  const [index, setIndex] = useState(0)
  const [progress, setProgress] = useState(0)
  const [paused, setPaused] = useState(!autoplay)
  // The elapsed time lives in a ref so a re-render never restarts the timer.
  const elapsed = useRef(0)

  const indexRef = useRef(0)
  const go = useCallback(
    (to: number) => {
      elapsed.current = 0
      setProgress(0)
      indexRef.current = Math.max(0, Math.min(count - 1, to))
      setIndex(indexRef.current)
    },
    [count]
  )
  const next = useCallback(() => go(indexRef.current + 1), [go])
  const previous = useCallback(() => go(indexRef.current - 1), [go])
  const togglePause = useCallback(() => setPaused((p) => !p), [])

  const onLast = index >= count - 1
  useEffect(() => {
    if (paused || onLast) return
    const timer = setInterval(() => {
      elapsed.current += TICK_MS
      if (elapsed.current >= durationMs) {
        go(indexRef.current + 1)
      } else {
        setProgress(elapsed.current / durationMs)
      }
    }, TICK_MS)
    return () => clearInterval(timer)
  }, [paused, onLast, durationMs, go])

  return { index, progress, paused, go, next, previous, togglePause }
}
