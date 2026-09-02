import type { LucideIcon } from "lucide-react"
import { Card } from "@/components/ui/card"
import { cn } from "@/lib/utils"

/**
 * The one empty state: a card, a quiet icon, an Orbitron title, one line of
 * copy, and at most one action. Four shapes (bordered `py-12`, bare `py-20`,
 * text-only, full-screen "Loading...") collapsed into this.
 */
export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
  className,
}: {
  icon?: LucideIcon | React.ElementType
  title: string
  description?: React.ReactNode
  action?: React.ReactNode
  className?: string
}) {
  return (
    <Card className={cn("flex flex-col items-center px-6 py-12 text-center", className)}>
      {Icon && <Icon className="h-10 w-10 text-text-muted" aria-hidden="true" />}
      <h3 className="mt-4 font-orbitron text-base font-bold text-text-primary">{title}</h3>
      {description && <p className="mt-1 max-w-md text-sm text-text-muted">{description}</p>}
      {action && <div className="mt-4 flex flex-wrap items-center justify-center gap-2">{action}</div>}
    </Card>
  )
}
