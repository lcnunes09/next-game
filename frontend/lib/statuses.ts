import type { GameStatus } from "@/types"

export interface StatusConfig {
  value: GameStatus
  label: string
  /** Tailwind classes for the active filter tab */
  activeClass: string
  /** Tailwind classes for the badge in GameCard */
  badgeClass: string
  /** Tailwind classes for the status button in the modal */
  modalClass: string
}

export const STATUS_CONFIG: StatusConfig[] = [
  {
    value: "playing",
    label: "Playing",
    activeClass: "bg-purple-600/15 text-purple-300 border border-purple-600/25",
    badgeClass: "bg-purple-600/20 text-purple-300 border-purple-600/30",
    modalClass: "bg-purple-600/20 text-purple-300",
  },
  {
    value: "played",
    label: "Played",
    activeClass: "bg-green-500/15 text-green-400 border border-green-500/25",
    badgeClass: "bg-green-500/20 text-green-400 border-green-500/30",
    modalClass: "bg-green-500/20 text-green-400",
  },
  {
    value: "backlog",
    label: "Backlog",
    activeClass: "bg-bg-elevated text-text-primary border border-bg-border",
    badgeClass: "bg-bg-elevated text-text-secondary border-bg-border",
    modalClass: "bg-bg-elevated text-text-primary",
  },
  {
    value: "paused",
    label: "Paused",
    activeClass: "bg-amber-500/15 text-amber-400 border border-amber-500/25",
    badgeClass: "bg-amber-500/20 text-amber-400 border-amber-500/30",
    modalClass: "bg-amber-500/20 text-amber-400",
  },
  {
    value: "abandoned",
    label: "Abandoned",
    activeClass: "bg-red-600/15 text-red-400 border border-red-600/25",
    badgeClass: "bg-red-600/20 text-red-400 border-red-600/30",
    modalClass: "bg-red-600/20 text-red-400",
  },
  {
    value: "catalog",
    label: "Catalog",
    activeClass: "bg-cyan-500/15 text-cyan-400 border border-cyan-500/25",
    badgeClass: "bg-cyan-500/20 text-cyan-400 border-cyan-500/30",
    modalClass: "bg-cyan-600/30 text-cyan-300 border-cyan-500/50",
  },
]

export const STATUS_MAP = Object.fromEntries(
  STATUS_CONFIG.map((s) => [s.value, s])
) as Record<GameStatus, StatusConfig>

export function getStatusConfig(status: GameStatus): StatusConfig {
  return STATUS_MAP[status] ?? STATUS_MAP.backlog
}

const STORAGE_KEY = "ng_visible_statuses"
const DEFAULT_VISIBLE: GameStatus[] = ["backlog", "playing", "played", "paused", "abandoned"]

export function loadVisibleStatuses(): GameStatus[] {
  if (typeof window === "undefined") return DEFAULT_VISIBLE
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    return raw ? JSON.parse(raw) : DEFAULT_VISIBLE
  } catch {
    return DEFAULT_VISIBLE
  }
}

export function saveVisibleStatuses(statuses: GameStatus[]): void {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(statuses))
}
