"use client"

import * as React from "react"
import * as ProgressPrimitive from "@radix-ui/react-progress"
import { cn } from "@/lib/utils"

export type ProgressColor = "purple" | "success" | "warning" | "info" | "danger" | "catalog"
export type ProgressSize = "sm" | "md" | "lg"

const SIZE_CLASS: Record<ProgressSize, string> = { sm: "h-1", md: "h-1.5", lg: "h-2" }
const COLOR_CLASS: Record<ProgressColor, string> = {
  purple: "bg-purple-500",
  success: "bg-green-500",
  warning: "bg-warning-500",
  info: "bg-info-500",
  danger: "bg-danger-500",
  catalog: "bg-catalog-500",
}

/**
 * The one progress bar. Three heights (`h-0.5`/`h-1.5`/`h-2`, two of them
 * hand-rolled with inline styles) became `sm | md | lg`.
 */
const Progress = React.forwardRef<
  React.ElementRef<typeof ProgressPrimitive.Root>,
  React.ComponentPropsWithoutRef<typeof ProgressPrimitive.Root> & {
    color?: ProgressColor
    size?: ProgressSize
    /** Unknown amount of work: no value is exposed, the bar slides (static under reduced motion). */
    indeterminate?: boolean
  }
>(({ className, value, color = "purple", size = "md", indeterminate = false, ...props }, ref) => {
  const pct = Math.max(0, Math.min(100, value ?? 0))
  return (
    <ProgressPrimitive.Root
      ref={ref}
      value={indeterminate ? null : pct}
      className={cn(
        "relative w-full overflow-hidden rounded-full bg-bg-elevated",
        SIZE_CLASS[size],
        className
      )}
      {...props}
    >
      {indeterminate ? (
        <ProgressPrimitive.Indicator
          className={cn(
            "h-full w-2/5 animate-slide-bar rounded-full motion-reduce:w-full motion-reduce:animate-none motion-reduce:opacity-50",
            COLOR_CLASS[color]
          )}
        />
      ) : (
        <ProgressPrimitive.Indicator
          className={cn("h-full w-full flex-1 transition-all duration-500", COLOR_CLASS[color])}
          style={{ transform: `translateX(-${100 - pct}%)` }}
        />
      )}
    </ProgressPrimitive.Root>
  )
})
Progress.displayName = ProgressPrimitive.Root.displayName

export { Progress }
