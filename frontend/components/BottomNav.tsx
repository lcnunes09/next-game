"use client"

import Link from "next/link"
import { usePathname } from "next/navigation"
import { useEffect, useRef, useState } from "react"
import { Library, Database, Sparkles, MessageSquare, MoreHorizontal, Heart, Lightbulb, BarChart3 } from "lucide-react"
import { cn } from "@/lib/utils"

const PRIMARY = [
  { href: "/library", label: "Library", icon: Library },
  { href: "/catalog", label: "Catalog", icon: Database },
  { href: "/recommendations", label: "For You", icon: Sparkles },
  { href: "/chat", label: "AI Chat", icon: MessageSquare },
] as const

const MORE = [
  { href: "/wishlist", label: "Wishlist", icon: Heart },
  { href: "/insights", label: "Insights", icon: Lightbulb },
  { href: "/stats", label: "Stats", icon: BarChart3 },
] as const

/**
 * Fixed mobile nav — 4 primary destinations plus a "More" panel for the
 * rest. Not `SegmentedControl`: a bottom nav's icon-over-label stacking and
 * fixed position are a different shape from a horizontal tab/filter row,
 * not a variant of it. Height comes from `--bottom-nav` (0 at `md`, where
 * this renders `hidden` and NavBar's top row carries every destination).
 */
export function BottomNav() {
  const pathname = usePathname()
  const [moreOpen, setMoreOpen] = useState(false)
  const panelRef = useRef<HTMLDivElement>(null)
  const moreActive = MORE.some((item) => pathname.startsWith(item.href))

  useEffect(() => {
    if (!moreOpen) return
    function onPointerDown(e: PointerEvent) {
      if (panelRef.current && !panelRef.current.contains(e.target as Node)) setMoreOpen(false)
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") setMoreOpen(false)
    }
    document.addEventListener("pointerdown", onPointerDown)
    document.addEventListener("keydown", onKeyDown)
    return () => {
      document.removeEventListener("pointerdown", onPointerDown)
      document.removeEventListener("keydown", onKeyDown)
    }
  }, [moreOpen])

  // Deferred, not synchronous — matches NavBar's own dropdown-close effect;
  // setState synchronously inside an effect body triggers a lint error.
  useEffect(() => {
    const id = setTimeout(() => setMoreOpen(false), 0)
    return () => clearTimeout(id)
  }, [pathname])

  return (
    <nav
      aria-label="Primary"
      className="fixed inset-x-0 bottom-0 z-40 flex h-bottom-nav items-stretch border-t border-bg-border bg-bg-surface pb-[env(safe-area-inset-bottom)] md:hidden"
    >
      {PRIMARY.map(({ href, label, icon: Icon }) => {
        const active = pathname.startsWith(href)
        return (
          <Link
            key={href}
            href={href}
            aria-current={active ? "page" : undefined}
            className={cn(
              "flex flex-1 flex-col items-center justify-center gap-0.5 text-2xs font-medium transition-colors",
              active ? "text-purple-300" : "text-text-muted hover:text-text-secondary"
            )}
          >
            <Icon className="h-5 w-5" aria-hidden="true" />
            {label}
          </Link>
        )
      })}

      <div ref={panelRef} className="relative flex flex-1">
        <button
          type="button"
          aria-expanded={moreOpen}
          aria-haspopup="true"
          onClick={() => setMoreOpen((v) => !v)}
          className={cn(
            "flex flex-1 flex-col items-center justify-center gap-0.5 text-2xs font-medium transition-colors",
            moreOpen || moreActive ? "text-purple-300" : "text-text-muted hover:text-text-secondary"
          )}
        >
          <MoreHorizontal className="h-5 w-5" aria-hidden="true" />
          More
        </button>

        {moreOpen && (
          <div
            role="menu"
            aria-label="More"
            className={cn(
              "absolute bottom-full right-0 mb-2 w-44 overflow-hidden rounded-xl border border-bg-border bg-bg-elevated shadow-card"
            )}
          >
            {MORE.map(({ href, label, icon: Icon }) => {
              const active = pathname.startsWith(href)
              return (
                <Link
                  key={href}
                  href={href}
                  role="menuitem"
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "flex items-center gap-2.5 px-3.5 py-2.5 text-sm transition-colors",
                    active ? "bg-purple-600/15 text-purple-300" : "text-text-secondary hover:bg-bg-card hover:text-text-primary"
                  )}
                >
                  <Icon className="h-4 w-4" aria-hidden="true" />
                  {label}
                </Link>
              )
            })}
          </div>
        )}
      </div>
    </nav>
  )
}
