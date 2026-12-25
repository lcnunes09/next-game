import { cn } from "@/lib/utils"

export interface BarChartItem {
  key: string
  /** Short text under the bar. */
  label: string
  /** Null draws a dashed "not counted" line instead of a bar. */
  value: number | null
  /** Text printed above the bar. Defaults to the value. */
  valueText?: string
  /** Full text for screen readers and the hover title. */
  description: string
  highlight?: boolean
}

/** Height of the line that holds the count above each bar. */
const COUNT_LINE_PX = 16
const MIN_BAR_PX = 4

/**
 * Pixel height of a bar. Heights are absolute on purpose: a percentage height
 * only works when the parent has a set height, and a flex item that is sized
 * by its content does not, so percentage bars collapse to nothing in the
 * browser (while still looking fine in a test with no layout).
 */
export function barHeightPx(value: number, max: number, plotPx: number): number {
  if (!(value > 0) || !(max > 0)) return 0
  const room = plotPx - COUNT_LINE_PX
  return Math.max(MIN_BAR_PX, Math.round((room * value) / max))
}

export function BarChart({
  items,
  ariaLabel,
  plotPx = 96,
  barClass = "bg-purple-500",
  highlightClass = "bg-green-400",
  gap = "gap-2",
}: {
  items: BarChartItem[]
  ariaLabel: string
  plotPx?: number
  barClass?: string
  highlightClass?: string
  gap?: string
}) {
  const max = Math.max(0, ...items.map((i) => i.value ?? 0))
  return (
    <ul className={cn("flex items-end", gap)} aria-label={ariaLabel}>
      {items.map((item) => (
        <li key={item.key} className="flex min-w-0 flex-1 flex-col items-center" title={item.description}>
          <div className="flex w-full flex-col items-center justify-end" style={{ height: plotPx }}>
            {item.value === null ? (
              <div className="w-full border-b border-dashed border-bg-border" />
            ) : (
              <>
                <span
                  data-testid="bar-count"
                  className="text-2xs leading-4 text-text-secondary"
                  style={{ height: COUNT_LINE_PX }}
                  aria-hidden="true"
                >
                  {item.valueText ?? item.value}
                </span>
                <div
                  data-testid="bar"
                  className={cn("w-full rounded-t", item.highlight ? highlightClass : barClass)}
                  style={{ height: `${barHeightPx(item.value, max, plotPx)}px` }}
                />
              </>
            )}
          </div>
          <span className="mt-1 text-2xs text-text-muted" aria-hidden="true">{item.label}</span>
          <span className="sr-only">{item.description}</span>
        </li>
      ))}
    </ul>
  )
}
