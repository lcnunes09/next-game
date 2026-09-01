"use client"

import { useState } from "react"
import { Info, X } from "lucide-react"
import { cn } from "@/lib/utils"

export function StatCard({
  icon: Icon,
  label,
  value,
  sub,
  color = "purple",
  infoText,
}: {
  icon: React.ElementType
  label: string
  value: string | number
  sub?: string
  color?: "purple" | "green" | "yellow" | "amber" | "red" | "muted"
  infoText?: string
}) {
  const [showInfo, setShowInfo] = useState(false)
  const bg: Record<string, string> = {
    purple: "bg-purple-600/15 border-purple-600/20",
    green:  "bg-green-500/15  border-green-500/20",
    yellow: "bg-yellow-500/15 border-yellow-500/20",
    amber:  "bg-amber-500/15  border-amber-500/20",
    red:    "bg-red-600/15    border-red-600/20",
    muted:  "bg-bg-elevated   border-bg-border",
  }
  const fg: Record<string, string> = {
    purple: "text-purple-400",
    green:  "text-green-400",
    yellow: "text-yellow-400",
    amber:  "text-amber-400",
    red:    "text-red-400",
    muted:  "text-text-muted",
  }
  return (
    <div className="rounded-xl border border-bg-border bg-bg-card p-4 flex items-start gap-3 relative">
      <div className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border", bg[color])}>
        <Icon className={cn("h-4 w-4", fg[color])} />
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1">
          <p className="text-xs text-text-muted truncate">{label}</p>
          {infoText && (
            <button
              aria-label="Show more information"
              onClick={() => setShowInfo(!showInfo)}
              className="text-text-muted hover:text-text-secondary transition-colors shrink-0"
            >
              <Info className="h-3 w-3" />
            </button>
          )}
        </div>
        <p className="text-xl font-orbitron font-bold text-text-primary">{value}</p>
        {sub && <p className="text-xs text-text-muted mt-0.5">{sub}</p>}
      </div>
      {showInfo && infoText && (
        <div className="absolute top-full left-0 right-0 mt-1 z-20 rounded-lg border border-bg-border bg-bg-card shadow-lg p-3">
          <div className="flex items-start justify-between gap-2">
            <p className="text-xs text-text-secondary leading-relaxed">{infoText}</p>
            <button aria-label="Close" onClick={() => setShowInfo(false)} className="text-text-muted hover:text-text-secondary shrink-0">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      )}
    </div>
  )
}

export function SectionHeader({ icon: Icon, title }: { icon: React.ElementType; title: string }) {
  return (
    <div className="flex items-center gap-2 mb-4">
      <Icon className="h-4 w-4 text-purple-400" />
      <h2 className="font-orbitron text-sm font-semibold uppercase tracking-widest text-text-secondary">
        {title}
      </h2>
    </div>
  )
}
