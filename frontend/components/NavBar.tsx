"use client"

import Link from "next/link"
import Image from "next/image"
import { usePathname, useRouter } from "next/navigation"
import { useEffect, useRef, useState } from "react"
import { Gamepad2, Settings, LogOut, ChevronDown } from "lucide-react"
import { cn } from "@/lib/utils"
import { useSession } from "@/components/SessionProvider"
import { SegmentedControl, type SegmentedItem } from "@/components/ui/segmented-control"
import { NAV_ITEMS } from "@/lib/nav"

const LINK_ITEMS: SegmentedItem[] = NAV_ITEMS.map(({ href, label, icon: Icon }) => ({
  value: href,
  href,
  label,
  icon: <Icon className="h-3.5 w-3.5" />,
}))

/** Desktop header: logo, every destination as links, the avatar menu. The
 *  mobile equivalent is `BottomNav` plus this same avatar menu. */
export function NavBar() {
  const session = useSession()
  const pathname = usePathname()
  const router = useRouter()
  const [open, setOpen] = useState(false)
  const menuRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    function onPointerDown(e: PointerEvent) {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setOpen(false)
      }
    }
    document.addEventListener("pointerdown", onPointerDown)
    return () => document.removeEventListener("pointerdown", onPointerDown)
  }, [])

  useEffect(() => {
    const id = setTimeout(() => setOpen(false), 0)
    return () => clearTimeout(id)
  }, [pathname])

  function handleSignOut() {
    setOpen(false)
    router.push("/api/auth/signout")
  }

  const activeHref = NAV_ITEMS.find((item) => pathname.startsWith(item.href))?.href ?? ""

  return (
    <header className="sticky top-0 z-40 border-b border-bg-border bg-bg-base/80 backdrop-blur-xl">
      <div data-testid="navbar-inner" className="mx-auto flex h-navbar w-full max-w-page items-center justify-between px-4 md:px-6">
        <Link href="/library" className="flex items-center gap-2.5 group shrink-0 max-md:min-h-11">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-purple-600/20 border border-purple-600/30 group-hover:border-purple-500 transition-colors">
            <Gamepad2 className="h-4 w-4 text-purple-400" />
          </div>
          <span className="font-orbitron font-bold text-sm tracking-wider text-text-primary">
            NEXT<span className="text-purple-400">GAME</span>
          </span>
        </Link>

        <SegmentedControl
          semantics="links"
          items={LINK_ITEMS}
          value={activeHref}
          label="Primary"
          variant="bare"
          className="hidden md:flex"
        />

        <div ref={menuRef} className="relative shrink-0">
          <button
            onClick={() => setOpen((v) => !v)}
            className={cn(
              "flex items-center gap-2 rounded-lg px-2.5 py-1.5 max-md:min-h-11 transition-all duration-200",
              "border border-transparent hover:border-bg-border hover:bg-bg-elevated",
              open && "border-bg-border bg-bg-elevated"
            )}
          >
            {session.avatar ? (
              <Image
                src={session.avatar}
                alt={session.name}
                width={26}
                height={26}
                className="rounded-full ring-1 ring-bg-border"
                unoptimized
              />
            ) : (
              <div className="h-6 w-6 rounded-full bg-purple-600/30 flex items-center justify-center text-xs text-purple-300">
                {session.name[0]?.toUpperCase()}
              </div>
            )}
            <span className="hidden sm:block text-sm text-text-secondary truncate max-w-[110px]">
              {session.name}
            </span>
            <ChevronDown
              className={cn(
                "h-3.5 w-3.5 text-text-muted transition-transform duration-200",
                open && "rotate-180"
              )}
            />
          </button>

          <div
            className={cn(
              "absolute right-0 top-full mt-2 w-60 origin-top-right rounded-xl",
              "border border-bg-border bg-bg-surface shadow-card",
              "transition-all duration-200",
              open
                ? "opacity-100 scale-100 translate-y-0 pointer-events-auto"
                : "opacity-0 scale-95 -translate-y-1 pointer-events-none"
            )}
          >
            <div className="flex items-center gap-3 px-4 py-3 border-b border-bg-border">
              {session.avatar ? (
                <Image
                  src={session.avatar}
                  alt={session.name}
                  width={36}
                  height={36}
                  className="rounded-full ring-2 ring-purple-600/30"
                  unoptimized
                />
              ) : (
                <div className="h-9 w-9 rounded-full bg-purple-600/30 flex items-center justify-center text-purple-300 font-semibold">
                  {session.name[0]?.toUpperCase()}
                </div>
              )}
              <div className="min-w-0">
                <p className="text-sm font-medium text-text-primary truncate">{session.name}</p>
                <p className="text-xs text-text-muted">Steam account</p>
              </div>
            </div>

            <div className="p-1.5">
              <Link
                href="/settings"
                tabIndex={open ? 0 : -1}
                className="flex items-center gap-2.5 rounded-lg px-3 py-2 max-md:min-h-11 text-sm text-text-secondary hover:text-text-primary hover:bg-bg-elevated transition-colors"
              >
                <Settings className="h-4 w-4" />
                Settings
              </Link>
            </div>

            <div className="p-1.5 border-t border-bg-border">
              <button
                type="button"
                tabIndex={open ? 0 : -1}
                onClick={handleSignOut}
                className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 max-md:min-h-11 text-sm text-text-muted hover:text-danger-400 hover:bg-danger-600/10 transition-colors"
              >
                <LogOut className="h-4 w-4" />
                Sign out
              </button>
            </div>
          </div>
        </div>
      </div>
    </header>
  )
}
