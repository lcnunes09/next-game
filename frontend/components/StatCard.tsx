import { Card } from "@/components/ui/card"
import { InfoTooltip } from "@/components/InfoTooltip"
import { cn } from "@/lib/utils"

export type StatCardColor = "purple" | "green" | "warning" | "danger" | "muted"

const ICON_BG: Record<StatCardColor, string> = {
  purple: "bg-purple-600/15 border-purple-600/20",
  green: "bg-green-500/15 border-green-500/20",
  warning: "bg-warning-500/15 border-warning-500/20",
  danger: "bg-danger-600/15 border-danger-600/20",
  muted: "bg-bg-elevated border-bg-border",
}
const ICON_FG: Record<StatCardColor, string> = {
  purple: "text-purple-400",
  green: "text-green-400",
  warning: "text-warning-400",
  danger: "text-danger-400",
  muted: "text-text-muted",
}

/** A single figure with an icon, a label, and an optional footnote. */
export function StatCard({
  icon: Icon,
  label,
  value,
  sub,
  color = "purple",
  infoText,
}: {
  icon: React.ElementType
  label: string
  value: string | number
  sub?: string
  color?: StatCardColor
  infoText?: string
}) {
  return (
    <Card className="flex flex-col items-start gap-3 sm:flex-row">
      <div
        className={cn(
          "flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border",
          ICON_BG[color]
        )}
      >
        <Icon className={cn("h-4 w-4", ICON_FG[color])} aria-hidden="true" />
      </div>
      <div className="w-full min-w-0 flex-1">
        <div className="flex items-center gap-1">
          <p className="truncate text-xs text-text-muted">{label}</p>
          {infoText && <InfoTooltip ariaLabel="Show more information">{infoText}</InfoTooltip>}
        </div>
        <p className="font-orbitron text-xl font-bold text-text-primary">{value}</p>
        {sub && <p className="mt-0.5 text-xs text-text-muted">{sub}</p>}
      </div>
    </Card>
  )
}
