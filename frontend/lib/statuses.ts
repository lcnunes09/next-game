import type { GameStatus } from "@/types"
import { ACCENT_ACTIVE } from "@/lib/theme"

export interface StatusConfig {
  value: GameStatus
  label: string
  /** Tailwind classes for the active filter tab */
  activeClass: string
  /**
   * Tailwind classes for the status pill. Kept in step with `ui/badge`'s
   * status variants; goes away once every card renders `<Badge>`.
   */
  badgeClass: string
  /** Tailwind classes for the status button in the modal */
  modalClass: string
}

export const STATUS_CONFIG: StatusConfig[] = [
  {
    value: "playing",
    label: "Playing",
    activeClass: `border ${ACCENT_ACTIVE}`,
    badgeClass: ACCENT_ACTIVE,
    modalClass: "bg-purple-600/20 text-purple-300",
  },
  {
    value: "played",
    label: "Played",
    activeClass: "bg-green-500/15 text-green-400 border border-green-500/25",
    badgeClass: "bg-green-500/15 text-green-400 border-green-500/25",
    modalClass: "bg-green-500/20 text-green-400",
  },
  {
    value: "backlog",
    label: "Backlog",
    activeClass: "bg-bg-elevated text-text-primary border border-bg-border",
    badgeClass: "bg-bg-elevated text-text-muted border-bg-border",
    modalClass: "bg-bg-elevated text-text-primary",
  },
  {
    value: "paused",
    label: "Paused",
    activeClass: "bg-warning-500/15 text-warning-400 border border-warning-500/25",
    badgeClass: "bg-warning-500/15 text-warning-400 border-warning-500/25",
    modalClass: "bg-warning-500/20 text-warning-400",
  },
  {
    value: "abandoned",
    label: "Abandoned",
    activeClass: "bg-danger-600/15 text-danger-400 border border-danger-600/25",
    badgeClass: "bg-danger-600/15 text-danger-400 border-danger-600/25",
    modalClass: "bg-danger-600/20 text-danger-400",
  },
  {
    value: "catalog",
    label: "Catalog",
    activeClass: "bg-catalog-500/15 text-catalog-400 border border-catalog-500/25",
    badgeClass: "bg-catalog-500/15 text-catalog-400 border-catalog-500/25",
    modalClass: "bg-catalog-600/30 text-catalog-300 border-catalog-500/50",
  },
]

export const STATUS_MAP = Object.fromEntries(
  STATUS_CONFIG.map((s) => [s.value, s])
) as Record<GameStatus, StatusConfig>

export function getStatusConfig(status: GameStatus): StatusConfig {
  return STATUS_MAP[status] ?? STATUS_MAP.backlog
}

export type VisibleCategoryKey = GameStatus | "active"

export const ACTIVE_FILTER_CONFIG = {
  value: "active" as const,
  label: "Actively Playing",
  activeClass: `border ${ACCENT_ACTIVE}`,
}

const STORAGE_KEY = "ng_visible_statuses"
const ACTIVE_MIGRATED_KEY = "ng_visible_statuses_active_v1"
const DEFAULT_VISIBLE: VisibleCategoryKey[] = ["active", "backlog", "playing", "played", "paused", "abandoned"]

export function loadVisibleStatuses(): VisibleCategoryKey[] {
  if (typeof window === "undefined") return DEFAULT_VISIBLE
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return DEFAULT_VISIBLE
    const parsed = JSON.parse(raw) as VisibleCategoryKey[]
    if (!Array.isArray(parsed)) return DEFAULT_VISIBLE
    // One-time migration: surface Actively Playing for existing saved lists
    // without losing preferences once the user explicitly toggles it off.
    if (!localStorage.getItem(ACTIVE_MIGRATED_KEY) && !parsed.includes("active")) {
      return ["active", ...parsed]
    }
    return parsed
  } catch {
    return DEFAULT_VISIBLE
  }
}

export function saveVisibleStatuses(statuses: VisibleCategoryKey[]): void {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(statuses))
  localStorage.setItem(ACTIVE_MIGRATED_KEY, "1")
}
