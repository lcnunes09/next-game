"use client"

import { ChevronDown, ChevronUp } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip"
import type { AttentionDot } from "@/lib/syncSources"
import { cn } from "@/lib/utils"

interface SourcesToggleProps {
  visible: boolean
  /** Id of the card this button shows and hides. */
  controls: string
  dot: AttentionDot | null
  onToggle: () => void
  ref?: React.Ref<HTMLButtonElement>
}

/** Icon-only show/hide control for the library sources card, with a dot when a hidden card has news. */
export function SourcesToggle({ visible, controls, dot, onToggle, ref }: SourcesToggleProps) {
  const action = visible ? "Hide sync details" : "Show sync details"
  return (
    <TooltipProvider delayDuration={150}>
      <Tooltip>
        <TooltipTrigger asChild>
          <Button
            ref={ref}
            type="button"
            variant="secondary"
            size="icon"
            className="relative h-8 w-8 md:h-8 md:w-8 max-md:h-10 max-md:w-10"
            aria-label="Sync details"
            aria-expanded={visible}
            aria-controls={controls}
            onClick={onToggle}
          >
            {visible ? (
              <ChevronUp className="h-4 w-4" aria-hidden="true" />
            ) : (
              <ChevronDown className="h-4 w-4" aria-hidden="true" />
            )}
            {dot && (
              <>
                <span
                  aria-hidden="true"
                  data-dot={dot.level}
                  className={cn(
                    "absolute -right-1 -top-1 h-2.5 w-2.5 rounded-full ring-2 ring-bg-base",
                    dot.level === "danger" ? "bg-danger-500" : "bg-warning-500"
                  )}
                />
                <span className="sr-only">{dot.reason}</span>
              </>
            )}
          </Button>
        </TooltipTrigger>
        <TooltipContent side="bottom">{dot ? `${action} · ${dot.reason}` : action}</TooltipContent>
      </Tooltip>
    </TooltipProvider>
  )
}
