"use client"

import Link from "next/link"
import Image from "next/image"
import { usePathname } from "next/navigation"
import { Gamepad2, Library, Sparkles, BarChart3, MessageSquare, LogOut } from "lucide-react"
import { cn } from "@/lib/utils"
import type { Session } from "@/lib/auth"

const NAV_ITEMS = [
  { href: "/library", label: "Library", icon: Library },
  { href: "/recommendations", label: "For You", icon: Sparkles },
  { href: "/stats", label: "Stats", icon: BarChart3 },
  { href: "/chat", label: "AI Chat", icon: MessageSquare },
]

interface NavBarProps {
  session: Session
}

export function NavBar({ session }: NavBarProps) {
  const pathname = usePathname()

  return (
    <header className="sticky top-0 z-40 border-b border-bg-border bg-bg-base/80 backdrop-blur-xl">
      <div className="mx-auto flex h-14 max-w-7xl items-center justify-between px-4 md:px-6">
        {/* Logo */}
        <Link href="/library" className="flex items-center gap-2.5 group">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-purple-600/20 border border-purple-600/30 group-hover:border-purple-500 transition-colors">
            <Gamepad2 className="h-4 w-4 text-purple-400" />
          </div>
          <span className="font-orbitron font-bold text-sm tracking-wider text-text-primary">
            NEXT<span className="text-purple-400">GAME</span>
          </span>
        </Link>

        {/* Nav links */}
        <nav className="hidden md:flex items-center gap-1">
          {NAV_ITEMS.map(({ href, label, icon: Icon }) => (
            <Link
              key={href}
              href={href}
              className={cn(
                "flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm transition-all duration-200",
                pathname.startsWith(href)
                  ? "bg-purple-600/15 text-purple-300 border border-purple-600/25"
                  : "text-text-secondary hover:text-text-primary hover:bg-bg-elevated"
              )}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </Link>
          ))}
        </nav>

        {/* User */}
        <div className="flex items-center gap-3">
          {session.avatar && (
            <Image
              src={session.avatar}
              alt={session.name}
              width={28}
              height={28}
              className="rounded-full border border-bg-border"
              unoptimized
            />
          )}
          <span className="hidden sm:block text-sm text-text-secondary truncate max-w-[120px]">
            {session.name}
          </span>
          <form action="/api/auth/signout" method="GET">
            <button
              type="submit"
              className="flex h-7 w-7 items-center justify-center rounded-md text-text-muted hover:text-red-400 hover:bg-red-600/10 transition-colors"
              title="Sign out"
            >
              <LogOut className="h-3.5 w-3.5" />
            </button>
          </form>
        </div>
      </div>

      {/* Mobile nav */}
      <nav className="flex md:hidden items-center justify-around border-t border-bg-border bg-bg-surface px-2 py-1">
        {NAV_ITEMS.map(({ href, label, icon: Icon }) => (
          <Link
            key={href}
            href={href}
            className={cn(
              "flex flex-col items-center gap-0.5 px-3 py-1.5 rounded-md text-xs transition-colors",
              pathname.startsWith(href)
                ? "text-purple-400"
                : "text-text-muted hover:text-text-secondary"
            )}
          >
            <Icon className="h-4 w-4" />
            {label}
          </Link>
        ))}
      </nav>
    </header>
  )
}
