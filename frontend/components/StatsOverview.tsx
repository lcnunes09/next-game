import { Library, Clock, Trophy, Gamepad2 } from "lucide-react"
import type { LibraryStats } from "@/types"
import { StatCard, type StatCardColor } from "@/components/StatCard"

interface StatsOverviewProps {
  stats: LibraryStats
}

export function StatsOverview({ stats }: StatsOverviewProps) {
  const cards: {
    icon: React.ElementType
    label: string
    value: string
    sub: string
    color: StatCardColor
  }[] = [
    {
      icon: Library,
      label: "Total Games",
      value: stats.total_games.toLocaleString(),
      sub: `${stats.played_count} played · ${stats.backlog_count} backlog`,
      color: "purple",
    },
    {
      icon: Clock,
      label: "Hours Played",
      value: `${stats.total_playtime_hours.toLocaleString()}h`,
      sub: stats.library_since_year
        ? `since ${stats.library_since_year}`
        : `~${stats.avg_playtime_hours.toFixed(1)}h avg/game`,
      color: "green",
    },
    {
      icon: Gamepad2,
      label: "In Progress",
      value: stats.playing_count.toLocaleString(),
      sub: `${stats.paused_count + stats.abandoned_count} paused / abandoned`,
      color: "purple",
    },
    {
      icon: Trophy,
      label: "Completion Rate",
      value: `${stats.avg_achievement_completion.toFixed(0)}%`,
      sub: `${stats.perfect_games} perfect · avg over played games`,
      color: "warning",
    },
  ]

  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
      {cards.map((c) => (
        <StatCard key={c.label} {...c} />
      ))}
    </div>
  )
}
