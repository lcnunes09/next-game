import * as React from "react"
import { cn } from "@/lib/utils"

export type SliderAccent = "purple" | "teal"

// Tailwind only generates classes it can read whole, so each accent spells
// its thumb classes out rather than interpolating a colour name.
const ACCENT: Record<SliderAccent, string> = {
  purple:
    "[&::-webkit-slider-thumb]:bg-purple-500 [&::-webkit-slider-thumb]:hover:bg-purple-400 [&::-moz-range-thumb]:bg-purple-500 [&::-moz-range-thumb]:hover:bg-purple-400",
  teal:
    "[&::-webkit-slider-thumb]:bg-teal-500 [&::-webkit-slider-thumb]:hover:bg-teal-400 [&::-moz-range-thumb]:bg-teal-500 [&::-moz-range-thumb]:hover:bg-teal-400",
}

export interface SliderProps extends Omit<React.InputHTMLAttributes<HTMLInputElement>, "type"> {
  accent?: SliderAccent
}

/**
 * A native range input. The input itself is the touch target (24px on any
 * pointer, 44px on touch) and the 8px track is drawn inside it, so the thin
 * track is not the thing a finger has to hit.
 */
export const Slider = React.forwardRef<HTMLInputElement, SliderProps>(
  ({ accent = "purple", className, min = 0, max = 100, step = 5, ...props }, ref) => (
    <input
      ref={ref}
      type="range"
      min={min}
      max={max}
      step={step}
      className={cn(
        "h-6 w-full cursor-pointer appearance-none rounded-lg bg-transparent pointer-coarse:h-11",
        "[&::-webkit-slider-runnable-track]:h-2 [&::-webkit-slider-runnable-track]:rounded-lg [&::-webkit-slider-runnable-track]:bg-bg-base",
        "[&::-moz-range-track]:h-2 [&::-moz-range-track]:rounded-lg [&::-moz-range-track]:bg-bg-base",
        "[&::-webkit-slider-thumb]:-mt-1 [&::-webkit-slider-thumb]:h-4 [&::-webkit-slider-thumb]:w-4 [&::-webkit-slider-thumb]:appearance-none",
        "[&::-webkit-slider-thumb]:cursor-pointer [&::-webkit-slider-thumb]:rounded-full [&::-webkit-slider-thumb]:transition-all [&::-webkit-slider-thumb]:hover:scale-110",
        "[&::-moz-range-thumb]:h-4 [&::-moz-range-thumb]:w-4 [&::-moz-range-thumb]:cursor-pointer [&::-moz-range-thumb]:rounded-full",
        "[&::-moz-range-thumb]:border-0 [&::-moz-range-thumb]:transition-all [&::-moz-range-thumb]:hover:scale-110",
        ACCENT[accent],
        "disabled:cursor-not-allowed disabled:opacity-50",
        className
      )}
      {...props}
    />
  )
)
Slider.displayName = "Slider"
