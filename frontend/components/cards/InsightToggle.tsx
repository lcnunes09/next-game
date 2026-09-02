"use client"

import { ChevronDown, RefreshCw, Sparkles } from "lucide-react"
import { cn } from "@/lib/utils"
import { SimpleMarkdown } from "@/components/SimpleMarkdown"

/**
 * The expand/collapse AI-insight panel shared by Recommendation, Discover,
 * and Continue Playing cards — generated lazily on first expand so opening
 * the tab doesn't fire a model call per card. Labels differ per caller
 * ("Why you'd like this" vs "Why pick this back up"), the copy doesn't.
 */
export function InsightToggle({
  expanded,
  onToggle,
  loading,
  loadingLabel,
  explanation,
  onRegenerate,
  collapsedLabel,
  expandedLabel = "Hide AI insight",
  /** Discover's expanded panel also offers a "More Details" shortcut. */
  extraAction,
}: {
  expanded: boolean
  onToggle: () => void
  loading: boolean
  loadingLabel: string
  explanation: string
  onRegenerate: () => void
  collapsedLabel: string
  expandedLabel?: string
  extraAction?: React.ReactNode
}) {
  return (
    <div className="border-t border-bg-border">
      <button
        onClick={onToggle}
        className="flex w-full items-center justify-between px-4 py-2 text-xs text-text-muted hover:text-text-secondary transition-colors"
      >
        <span className="flex items-center gap-1.5">
          <Sparkles className="h-3 w-3 text-purple-500" />
          {expanded ? expandedLabel : collapsedLabel}
        </span>
        <ChevronDown className={cn("h-3.5 w-3.5 transition-transform", expanded && "rotate-180")} />
      </button>

      {expanded && (
        <div className="px-4 pb-4 space-y-2">
          {loading ? (
            <div className="flex items-center gap-2 text-xs text-text-muted">
              <span className="inline-block h-3 w-3 rounded-full border-2 border-purple-500 border-t-transparent animate-spin" />
              {loadingLabel}
            </div>
          ) : (
            <>
              <SimpleMarkdown text={explanation} />
              <div className="flex items-center gap-2">
                <button
                  onClick={onRegenerate}
                  className="text-xs text-text-muted hover:text-purple-400 transition-colors flex items-center gap-1"
                >
                  <RefreshCw className="h-2.5 w-2.5" />
                  Regenerate
                </button>
                {extraAction}
              </div>
            </>
          )}
        </div>
      )}
    </div>
  )
}
