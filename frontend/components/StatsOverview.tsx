import { Library, Clock, Trophy, Gamepad2 } from "lucide-react"
import type { LibraryStats } from "@/types"

interface StatsOverviewProps {
  stats: LibraryStats
}

export function StatsOverview({ stats }: StatsOverviewProps) {
  const STAT_CARDS = [
    {
      icon: Library,
      label: "Total Games",
      value: stats.total_games.toLocaleString(),
      sub: `${stats.played_count} played`,
      color: "purple",
    },
    {
      icon: Clock,
      label: "Hours Played",
      value: `${stats.total_playtime_hours.toLocaleString()}h`,
      sub: `${stats.playing_count} in progress`,
      color: "green",
    },
    {
      icon: Gamepad2,
      label: "Backlog",
      value: stats.backlog_count.toLocaleString(),
      sub: "games waiting",
      color: "purple",
    },
    {
      icon: Trophy,
      label: "Avg. Achievements",
      value: `${stats.avg_achievement_completion.toFixed(1)}%`,
      sub: "completion rate",
      color: "yellow",
    },
  ]

  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
      {STAT_CARDS.map(({ icon: Icon, label, value, sub, color }) => (
        <div
          key={label}
          className="rounded-xl border border-bg-border bg-bg-card p-4 flex items-start gap-3"
        >
          <div
            className={`flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-lg ${
              color === "purple"
                ? "bg-purple-600/15 border border-purple-600/20"
                : color === "green"
                ? "bg-green-500/15 border border-green-500/20"
                : "bg-yellow-500/15 border border-yellow-500/20"
            }`}
          >
            <Icon
              className={`h-4 w-4 ${
                color === "purple"
                  ? "text-purple-400"
                  : color === "green"
                  ? "text-green-400"
                  : "text-yellow-400"
              }`}
            />
          </div>
          <div>
            <p className="text-xs text-text-muted">{label}</p>
            <p className="text-xl font-orbitron font-bold text-text-primary">{value}</p>
            <p className="text-xs text-text-muted">{sub}</p>
          </div>
        </div>
      ))}
    </div>
  )
}
