/**
 * Title + developer (+ an optional third line) on the left, a badge row on
 * the right — the header every list card starts with. `min-w-0` on the
 * title column is load-bearing: a flex child defaults to `min-width: auto`,
 * so without it `truncate` on the heading never actually engages and a long
 * title pushes the card past the viewport (confirmed live at 390px).
 */
export function CardTitleRow({
  name,
  developer,
  subtitle,
  badges,
}: {
  name: string
  developer?: string | null
  /** Extra line under the developer — e.g. Discover's "Released 12 days ago". */
  subtitle?: React.ReactNode
  /** Platform/subscription/status pills, store links — right-aligned, wraps under the title on narrow cards. */
  badges?: React.ReactNode
}) {
  return (
    <div className="flex items-start justify-between gap-2">
      <div className="min-w-0 flex-1">
        <h3 title={name} className="font-medium text-text-primary truncate">
          {name}
        </h3>
        {developer && <p className="text-xs text-text-muted">{developer}</p>}
        {subtitle}
      </div>
      {badges && (
        <div className="flex max-w-[55%] shrink-0 flex-wrap items-center justify-end gap-1.5">
          {badges}
        </div>
      )}
    </div>
  )
}
