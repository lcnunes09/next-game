import * as React from "react"
import { cva, type VariantProps } from "class-variance-authority"
import { cn } from "@/lib/utils"

const badgeVariants = cva(
  "inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium transition-colors select-none",
  {
    variants: {
      variant: {
        default: "border-purple-600/30 bg-purple-600/20 text-purple-300",
        green: "border-green-500/30 bg-green-500/15 text-green-400",
        secondary: "border-bg-border bg-bg-elevated text-text-secondary",
        outline: "border-bg-border text-text-secondary bg-transparent",
        played: "border-green-500/40 bg-green-500/15 text-green-400",
        playing: "border-purple-500/40 bg-purple-500/15 text-purple-300",
        backlog: "border-bg-border bg-bg-elevated text-text-muted",
        paused: "border-yellow-500/40 bg-yellow-500/15 text-yellow-400",
        abandoned: "border-red-500/40 bg-red-500/15 text-red-400",
        catalog: "border-cyan-500/40 bg-cyan-500/15 text-cyan-400",
      },
    },
    defaultVariants: { variant: "default" },
  }
)

export interface BadgeProps
  extends React.HTMLAttributes<HTMLDivElement>,
    VariantProps<typeof badgeVariants> {}

function Badge({ className, variant, ...props }: BadgeProps) {
  return <div className={cn(badgeVariants({ variant }), className)} {...props} />
}

export { Badge, badgeVariants }
