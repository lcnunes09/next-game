import { type ClassValue, clsx } from "clsx"
import { twMerge } from "tailwind-merge"

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export function formatPlaytime(minutes: number): string {
  if (minutes < 60) return `${minutes}m`
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  if (m === 0) return `${h}h`
  return `${h}h ${m}m`
}

export function formatHltb(hours: number | null | undefined): string {
  if (!hours) return "—"
  if (hours < 1) return `${Math.round(hours * 60)}m`
  return `${hours.toFixed(1)}h`
}

export function formatRating(rating: number | null | undefined): string {
  if (rating == null) return "—"
  return `${Math.round(rating)}/100`
}

export function getStatusColor(status: string): string {
  switch (status) {
    case "played":
      return "text-green-400"
    case "playing":
      return "text-purple-400"
    case "backlog":
      return "text-text-secondary"
    default:
      return "text-text-muted"
  }
}

export function getStatusLabel(status: string): string {
  switch (status) {
    case "played":
      return "Played"
    case "playing":
      return "Playing"
    case "backlog":
      return "Backlog"
    default:
      return status
  }
}

export function scoreToPercent(score: number): number {
  return Math.round(score * 100)
}

export function genreColors(genre: string): string {
  const map: Record<string, string> = {
    "Role-playing (RPG)": "bg-purple-600/20 text-purple-300 border-purple-600/30",
    "Shooter": "bg-red-600/20 text-red-300 border-red-600/30",
    "Strategy": "bg-blue-600/20 text-blue-300 border-blue-600/30",
    "Adventure": "bg-green-600/20 text-green-300 border-green-600/30",
    "Puzzle": "bg-yellow-600/20 text-yellow-300 border-yellow-600/30",
    "Platform": "bg-orange-600/20 text-orange-300 border-orange-600/30",
    "Fighting": "bg-pink-600/20 text-pink-300 border-pink-600/30",
    "Sport": "bg-cyan-600/20 text-cyan-300 border-cyan-600/30",
    "Racing": "bg-amber-600/20 text-amber-300 border-amber-600/30",
    "Simulator": "bg-teal-600/20 text-teal-300 border-teal-600/30",
  }
  return map[genre] ?? "bg-bg-elevated text-text-secondary border-bg-border"
}
