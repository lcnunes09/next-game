import { cn } from "@/lib/utils"
import type { PlatformConfig } from "@/lib/platforms"

interface PlatformGlyphProps {
  config: Pick<PlatformConfig, "label" | "icon" | "suffix">
  /** Set when a text label already names the platform beside the logo. */
  decorative?: boolean
  className?: string
}

/** A platform's logo, with the console suffix for PlayStation hardware. */
export function PlatformGlyph({ config, decorative = false, className }: PlatformGlyphProps) {
  return (
    <span className="inline-flex items-center gap-0.5">
      <svg
        viewBox="0 0 24 24"
        fill="currentColor"
        className={cn("h-4 w-4 shrink-0", className)}
        {...(decorative ? { "aria-hidden": true } : { role: "img", "aria-label": config.label })}
      >
        <path d={config.icon} />
      </svg>
      {config.suffix && (
        <span aria-hidden="true" className="text-2xs font-semibold leading-none">
          {config.suffix}
        </span>
      )}
    </span>
  )
}
