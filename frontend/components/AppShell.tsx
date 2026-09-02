import { NavBar } from "@/components/NavBar"
import { BottomNav } from "@/components/BottomNav"

/**
 * Every authenticated page renders inside this: one NavBar, one width, one
 * vertical rhythm. Pages stop rendering their own NavBar / `<main>` /
 * container / `min-h-screen` wrapper — see `app/(app)/layout.tsx`.
 */
export function AppShell({ children }: { children: React.ReactNode }) {
  return (
    <>
      <NavBar />
      <main
        data-testid="page-container"
        className="mx-auto w-full max-w-page space-y-6 px-4 pt-6 pb-[calc(1.5rem+var(--bottom-nav))] md:px-6"
      >
        {children}
      </main>
      <BottomNav />
    </>
  )
}
