import * as React from "react"
import { cva, type VariantProps } from "class-variance-authority"
import { cn } from "@/lib/utils"
import { ACCENT_ACTIVE } from "@/lib/theme"

/**
 * The single pill. `md` is the status/label pill (`rounded-full`, text-xs —
 * the shape the e2e suite locates status badges by); `sm` is the dense chip
 * for platform / genre rows (`rounded-md`, text-2xs). Status variants match
 * `lib/statuses.ts` exactly; `none` hands colour to the caller (platform and
 * subscription brand colours live in their own config files).
 */
const badgeVariants = cva(
  "inline-flex items-center whitespace-nowrap border font-medium transition-colors select-none",
  {
    variants: {
      variant: {
        default: "border-purple-600/30 bg-purple-600/20 text-purple-300",
        green: "border-green-500/30 bg-green-500/15 text-green-400",
        secondary: "border-bg-border bg-bg-elevated text-text-secondary",
        outline: "border-bg-border bg-transparent text-text-secondary",
        played: "border-green-500/25 bg-green-500/15 text-green-400",
        playing: ACCENT_ACTIVE,
        backlog: "border-bg-border bg-bg-elevated text-text-muted",
        paused: "border-warning-500/25 bg-warning-500/15 text-warning-400",
        abandoned: "border-danger-600/25 bg-danger-600/15 text-danger-400",
        catalog: "border-catalog-500/25 bg-catalog-500/15 text-catalog-400",
        warning: "border-warning-500/25 bg-warning-500/15 text-warning-400",
        danger: "border-danger-600/25 bg-danger-600/15 text-danger-400",
        info: "border-info-500/25 bg-info-500/15 text-info-400",
        wishlist: "border-wishlist-500/25 bg-wishlist-500/15 text-wishlist-400",
        none: "",
      },
      size: {
        md: "rounded-full px-2.5 py-0.5 text-xs",
        sm: "rounded-md px-1.5 py-0.5 text-2xs",
      },
    },
    defaultVariants: { variant: "default", size: "md" },
  }
)

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

function Badge({ className, variant, size, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant, size }), className)} {...props} />
}

export { Badge, badgeVariants }
