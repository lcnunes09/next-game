import * as React from "react"
import { cn } from "@/lib/utils"

export interface CardProps extends React.HTMLAttributes<HTMLDivElement> {
  /** `false` for media cards that bleed a cover image to the edge. */
  padded?: boolean
  /** Hover affordance for cards that open something. */
  interactive?: boolean
}

/**
 * The one card surface: `bg-bg-card` on a `bg-border` hairline, `rounded-xl`.
 * Settings panels used to sit on the surface colour and login on a larger radius;
 * both were the same idea drawn twice. Surface is chrome (header, menus,
 * bottom nav) — content sits on card.
 */
const Card = React.forwardRef<HTMLDivElement, CardProps>(
  ({ className, padded = true, interactive = false, ...props }, ref) => (
    <div
      ref={ref}
      className={cn(
        "rounded-xl border border-bg-border bg-bg-card",
        padded && "p-4",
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
