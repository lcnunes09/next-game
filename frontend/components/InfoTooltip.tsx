"use client"

import { useEffect, useRef, useState } from "react"
import { Info } from "lucide-react"

/** Small (i) button that reveals a popover on click and closes on outside click. */
export function InfoTooltip({
  children,
  ariaLabel = "More information",
}: {
  children: React.ReactNode
  ariaLabel?: string
}) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    function close(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener("mousedown", close)
    return () => document.removeEventListener("mousedown", close)
  }, [open])

  return (
    <div className="relative inline-flex" ref={ref}>
      <button
        type="button"
        aria-label={ariaLabel}
        onClick={() => setOpen((v) => !v)}
        className="text-text-muted hover:text-purple-400 transition-colors"
      >
        <Info className="h-3 w-3" />
      </button>
      {open && (
        <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-2 w-56 rounded-lg border border-bg-border bg-bg-elevated p-2.5 text-xs text-text-secondary shadow-xl z-200">
          {children}
          <div className="absolute top-full left-1/2 -translate-x-1/2 -mt-px border-4 border-transparent border-t-bg-border" />
        </div>
      )}
    </div>
  )
}
