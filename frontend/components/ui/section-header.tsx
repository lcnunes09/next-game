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
  titleClassName,
  titleId,
}: {
  icon?: LucideIcon | React.ElementType
  title: string
  /** Right-aligned slot for a count, a link, or a small button. */
  action?: React.ReactNode
  className?: string
  /** Override the title's colour — e.g. a danger-toned panel like Settings' "Danger Zone". */
  titleClassName?: string
  /** `id` for the heading, so a landmark can name itself with `aria-labelledby`. */
  titleId?: string
}) {
  return (
    <div className={cn("mb-4 flex items-center justify-between gap-3", className)}>
      <div className="flex min-w-0 items-center gap-2">
        {Icon && <Icon className="h-4 w-4 shrink-0 text-purple-400" aria-hidden="true" />}
        <h2
          id={titleId}
          className={cn(
            "truncate font-orbitron text-sm font-semibold uppercase tracking-widest text-text-secondary",
            titleClassName
          )}
        >
          {title}
        </h2>
      </div>
      {action && <div className="flex shrink-0 items-center gap-2">{action}</div>}
    </div>
  )
}
