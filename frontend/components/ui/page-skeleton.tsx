import { cn } from "@/lib/utils"

export type PageSkeletonVariant = "grid" | "list" | "stats" | "panel" | "workspace"

const SHIMMER = "skeleton-shimmer rounded-xl"

function Header() {
  return (
    <div className="space-y-2">
      <div className={cn(SHIMMER, "h-8 w-48")} />
      <div className={cn(SHIMMER, "h-4 w-72 max-w-full")} />
    </div>
  )
}

function Body({ variant }: { variant: PageSkeletonVariant }) {
  switch (variant) {
    case "grid":
      return (
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
          {Array.from({ length: 10 }).map((_, i) => (
            <div key={i} className={cn(SHIMMER, "aspect-3/4")} />
          ))}
        </div>
      )
    case "list":
      return (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {Array.from({ length: 6 }).map((_, i) => (
            <div key={i} className={cn(SHIMMER, "h-40")} />
          ))}
        </div>
      )
    case "stats":
      return (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            {Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className={cn(SHIMMER, "h-20")} />
            ))}
          </div>
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className={cn(SHIMMER, "h-64")} />
            <div className={cn(SHIMMER, "h-64")} />
          </div>
        </>
      )
    case "panel":
      return <div className={cn(SHIMMER, "h-96")} />
    case "workspace":
      return <div className={cn(SHIMMER, "h-[70vh]")} />
  }
}

/**
 * Loading placeholder for a whole page, shaped like the page it stands in
 * for so nothing reflows when data lands. Rendered inside the app shell, so
 * the navbar is present while loading.
 */
export function PageSkeleton({
  variant = "grid",
  header = true,
  className,
}: {
  variant?: PageSkeletonVariant
  /** Reserve space for the page header too. */
  header?: boolean
  className?: string
}) {
  return (
    <div role="status" aria-busy="true" className={cn("space-y-6", className)}>
      <span className="sr-only">Loading…</span>
      <div aria-hidden="true" className="space-y-6">
        {header && <Header />}
        <Body variant={variant} />
      </div>
    </div>
  )
}
