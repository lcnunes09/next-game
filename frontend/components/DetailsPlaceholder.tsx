import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"

/**
 * Stand-in for details (genres, play-time) that are still loading. The
 * shimmer is hidden from assistive tech; the screen-reader text says what is
 * happening instead. Shared by library cards and the game detail view so both
 * say the same thing.
 */
export function DetailsPlaceholder({ className }: { className?: string }) {
  return (
    <>
      <Skeleton aria-hidden="true" className={cn("h-5 w-2/3", className)} />
      <span className="sr-only">Details loading</span>
    </>
  )
}
