"use client"

import { useState } from "react"
import { Info } from "lucide-react"
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip"

/**
 * Small (i) button with an explanatory tooltip. Opens on hover and keyboard
 * focus like any tooltip; a tap/click toggles it so touch users can read it
 * too. Built on `ui/tooltip` — StatCard and the recommendation cards used to
 * carry two hand-rolled popovers for the same job.
 */
export function InfoTooltip({
  children,
  ariaLabel = "More information",
  side = "top",
}: {
  children: React.ReactNode
  ariaLabel?: string
  side?: "top" | "bottom" | "left" | "right"
}) {
  const [open, setOpen] = useState(false)

  return (
    <TooltipProvider delayDuration={150}>
      <Tooltip open={open} onOpenChange={setOpen}>
        <TooltipTrigger asChild>
          <button
            type="button"
            aria-label={ariaLabel}
            onClick={() => setOpen((v) => !v)}
            className="relative -m-1.5 inline-flex shrink-0 p-1.5 text-text-muted transition-colors hover:text-purple-400 pointer-coarse:before:absolute pointer-coarse:before:-inset-2.5 pointer-coarse:before:content-['']"
          >
            <Info className="h-3 w-3" />
          </button>
        </TooltipTrigger>
        <TooltipContent side={side}>{children}</TooltipContent>
      </Tooltip>
    </TooltipProvider>
  )
}
