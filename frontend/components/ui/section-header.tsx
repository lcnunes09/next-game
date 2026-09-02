import type { LucideIcon } from "lucide-react"
import { cn } from "@/lib/utils"

/**
 * Section title inside a page: small purple icon + uppercase Orbitron label.
 * Pages get exactly one `PageHeader` (h1); everything below it is a section.
 */
export function SectionHeader({
  icon: Icon,
  title,
  action,
  className,
}: {
  icon?: LucideIcon | React.ElementType
  title: string
  /** Right-aligned slot for a count, a link, or a small button. */
  action?: React.ReactNode
  className?: string
}) {
  return (
    <div className={cn("mb-4 flex items-center justify-between gap-3", className)}>
      <div className="flex min-w-0 items-center gap-2">
        {Icon && <Icon className="h-4 w-4 shrink-0 text-purple-400" aria-hidden="true" />}
        <h2 className="truncate font-orbitron text-sm font-semibold uppercase tracking-widest text-text-secondary">
          {title}
        </h2>
      </div>
      {action && <div className="flex shrink-0 items-center gap-2">{action}</div>}
    </div>
  )
}
