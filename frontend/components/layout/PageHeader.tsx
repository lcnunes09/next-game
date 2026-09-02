import type { LucideIcon } from "lucide-react"
import { cn } from "@/lib/utils"

/**
 * Every page's title row. One h1 (Orbitron, 2xl, gradient), an optional
 * icon, one muted subtitle line, and a right-aligned actions slot that
 * stacks under the title on narrow screens.
 */
export function PageHeader({
  title,
  icon: Icon,
  subtitle,
  actions,
  className,
}: {
  title: string
  icon?: LucideIcon | React.ElementType
  subtitle?: React.ReactNode
  actions?: React.ReactNode
  className?: string
}) {
  return (
    <div
      className={cn(
        "flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between sm:gap-4",
        className
      )}
    >
      <div className="min-w-0">
        <h1 className="flex items-center gap-2 font-orbitron text-2xl font-bold text-text-primary">
          {Icon && <Icon className="h-6 w-6 shrink-0 text-purple-400" aria-hidden="true" />}
          <span className="gaming-gradient">{title}</span>
        </h1>
        {subtitle && <p className="mt-0.5 text-sm text-text-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2 sm:shrink-0">{actions}</div>}
    </div>
  )
}
