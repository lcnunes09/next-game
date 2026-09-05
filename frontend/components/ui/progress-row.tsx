import { Progress, type ProgressColor } from "@/components/ui/progress"

/**
 * A labeled bar row: a fixed-width label, a thin bar sized to `value / max`,
 * and the formatted value shown as text beside it — the value is always
 * readable as a number, never only as a bar length. Lifted from the Stats
 * page so Stats, Feedback History and Patterns share one row instead of
 * three hand-rolled copies.
 */
export function ProgressRow({
  label, value, max, formatted, color = "purple",
}: {
  label: string; value: number; max: number; formatted: string; color?: ProgressColor
}) {
  const pct = max > 0 ? Math.min(100, Math.round((value / max) * 100)) : 0
  return (
    <div className="flex items-center gap-3">
      <span className="w-32 text-sm text-text-secondary shrink-0 truncate" title={label}>{label}</span>
      <Progress value={pct} color={color} size="lg" className="flex-1" aria-label={label} />
      <span className="w-28 text-right text-xs text-text-muted shrink-0">{formatted}</span>
    </div>
  )
}
