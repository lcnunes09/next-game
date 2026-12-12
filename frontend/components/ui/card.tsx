import * as React from "react"
import { cn } from "@/lib/utils"

export interface CardProps extends React.HTMLAttributes<HTMLDivElement> {
  /** `false` for media cards that bleed a cover image to the edge. */
  padded?: boolean
  /** Hover affordance for cards that open something. */
  interactive?: boolean
  /** Outcome tint (border plus a wash over the card surface). */
  tone?: CardTone
}

export type CardTone = "success" | "danger"

// The tint is a gradient image so the `bg-bg-card` colour stays underneath.
const TONE_CLASS: Record<CardTone, string> = {
  success: "border-green-500/50 bg-linear-to-b from-green-500/6 to-green-500/6",
  danger: "border-danger-500/55 bg-linear-to-b from-danger-950/45 to-danger-950/45",
}

/**
 * The one card surface: `bg-bg-card` on a `bg-border` hairline, `rounded-xl`.
 * Settings panels used to sit on the surface colour and login on a larger radius;
 * both were the same idea drawn twice. Surface is chrome (header, menus,
 * bottom nav) — content sits on card.
 */
const Card = React.forwardRef<HTMLDivElement, CardProps>(
  ({ className, padded = true, interactive = false, tone, ...props }, ref) => (
    <div
      ref={ref}
      data-tone={tone}
      className={cn(
        "rounded-xl border border-bg-border bg-bg-card",
        padded && "p-4",
        tone && TONE_CLASS[tone],
        interactive &&
          "transition-colors duration-200 hover:border-purple-600/40 hover:shadow-card-hover",
        className
      )}
      {...props}
    />
  )
)
Card.displayName = "Card"

export { Card }
