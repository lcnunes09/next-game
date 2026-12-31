import { Library, Database, Heart, Sparkles, Lightbulb, BarChart3, Trophy, MessageSquare } from "lucide-react"

/** Every authenticated destination, in nav order. The desktop header shows
 *  all eight; `BottomNav` shows four plus a "More" panel for the rest. */
export const NAV_ITEMS = [
  { href: "/library", label: "Library", icon: Library },
  { href: "/catalog", label: "Catalog", icon: Database },
  { href: "/wishlist", label: "Wishlist", icon: Heart },
  { href: "/recommendations", label: "For You", icon: Sparkles },
  { href: "/insights", label: "Insights", icon: Lightbulb },
  { href: "/stats", label: "Stats", icon: BarChart3 },
  { href: "/achievements", label: "Achievements", icon: Trophy },
  { href: "/chat", label: "AI Chat", icon: MessageSquare },
] as const

/** The nav icon for a destination, so a page's title wears the same glyph as its link. */
export function navIcon(href: (typeof NAV_ITEMS)[number]["href"]) {
  return NAV_ITEMS.find((item) => item.href === href)!.icon
}
