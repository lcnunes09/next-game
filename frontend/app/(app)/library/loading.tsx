import { Skeleton } from "@/components/ui/skeleton"

export default function LibraryLoading() {
  // Rendered inside AppShell's <main> (see app/(app)/layout.tsx) — no
  // container of its own, same as the real page.
  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-8 w-28" />
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        {[...Array(4)].map((_, i) => <Skeleton key={i} className="h-24 rounded-xl" />)}
      </div>
      <Skeleton className="h-20 rounded-xl" />
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-4">
        {/* Portrait, like the real grid (GameCard usePortraitCover) — the
            landscape placeholder reflowed the whole page on load. */}
        {[...Array(20)].map((_, i) => (
          <Skeleton key={i} className="aspect-3/4 rounded-xl" />
        ))}
      </div>
    </div>
  )
}
