import { CoverThumb } from "@/components/cards/CoverThumb"
import { cn, steamLibraryCoverUrl } from "@/lib/utils"
import {
  calendarWeeks,
  cloudSizes,
  formatHours,
  PLATFORM_LABEL,
} from "@/lib/wrapUp"
import type { WrapUpCard, WrapUpGameRef } from "@/types"

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
const LEVEL_CLASS = ["bg-bg-elevated", "bg-purple-900", "bg-purple-700", "bg-purple-500", "bg-purple-300"]
const CLOUD_COLOURS = ["text-purple-300", "text-green-300", "text-catalog-300", "text-warning-300", "text-wishlist-300"]

function Bar({ value, max, label }: { value: number; max: number; label: string }) {
  return (
    <div
      role="img"
      aria-label={label}
      className="h-2 flex-1 overflow-hidden rounded-full bg-bg-elevated"
    >
      <div
        className="h-full rounded-full bg-purple-500"
        style={{ width: `${max > 0 ? Math.max(2, (100 * value) / max) : 0}%` }}
      />
    </div>
  )
}

function Cover({ game, className }: { game: WrapUpGameRef; className?: string }) {
  return (
    <div className={cn("w-16 shrink-0", className)}>
      <CoverThumb srcs={[steamLibraryCoverUrl(game.steam_appid), game.igdb_cover_url]} alt={`Cover of ${game.name}`} />
    </div>
  )
}

function platformNames(game: WrapUpGameRef): string {
  return game.platforms.map((p) => PLATFORM_LABEL[p]).join(" · ")
}

function GameList({ games, empty }: { games: WrapUpGameRef[]; empty: string }) {
  if (games.length === 0) return <p className="text-sm text-text-muted">{empty}</p>
  return (
    <ul className="space-y-1">
      {games.map((g) => (
        <li key={g.game_id} className="text-sm text-text-primary">{g.name}</li>
      ))}
    </ul>
  )
}

function Big({ children }: { children: React.ReactNode }) {
  return <p className="font-orbitron text-5xl font-bold text-warning-300">{children}</p>
}

/** The content of one card. Each branch reads only the data shape its id promises. */
export function WrapUpCardBody({ card, year }: { card: WrapUpCard; year: number }) {
  if (card.status === "no_data") {
    return <p className="text-sm text-text-secondary">{card.note}</p>
  }

  switch (card.id) {
    case "total_hours": {
      const { hours, lifetime_hours, by_month, tracked_since } = card.data
      if (hours === null || !by_month) {
        return (
          <div className="space-y-3">
            <h3 className="text-xl font-semibold text-text-primary">Your {year} hours are not counted yet</h3>
            <p className="text-sm text-text-secondary">{card.note}</p>
            <p className="text-sm text-text-muted">
              For context, the games you played this year hold {formatHours(lifetime_hours)} hours over their whole lifetime.
            </p>
          </div>
        )
      }
      const max = Math.max(...by_month.map((h) => h ?? 0), 1)
      return (
        <div className="space-y-3">
          <Big>{formatHours(hours)}</Big>
          <p className="text-text-secondary">hours counted since {tracked_since}</p>
          <ul className="flex h-24 items-end gap-1" aria-label="Hours counted per month">
            {by_month.map((h, i) => (
              <li
                key={MONTHS[i]}
                className="flex flex-1 flex-col items-center justify-end gap-1"
                title={h === null ? `${MONTHS[i]}: not counted` : `${MONTHS[i]}: ${formatHours(h)}h`}
              >
                {h === null ? (
                  <div className="w-full border-b border-dashed border-bg-border" />
                ) : (
                  <div className="w-full rounded-t bg-purple-500" style={{ height: `${Math.max(4, (100 * h) / max)}%` }} />
                )}
                <span className="text-2xs text-text-muted" aria-hidden="true">{MONTHS[i][0]}</span>
                <span className="sr-only">{MONTHS[i]}: {h === null ? "not counted" : `${formatHours(h)} hours`}</span>
              </li>
            ))}
          </ul>
          <p className="text-xs text-text-muted">Months with a dashed line are not counted.</p>
        </div>
      )
    }

    case "games_played": {
      const d = card.data
      const max = Math.max(...Object.values(d.by_platform), 1)
      return (
        <div className="space-y-4">
          <Big>{d.count}</Big>
          <p className="text-text-secondary">games played across platforms</p>
          <ul className="space-y-2">
            {Object.entries(d.by_platform).map(([platform, n]) => (
              <li key={platform} className="flex items-center gap-3 text-sm">
                <span className="w-24 text-text-secondary">{PLATFORM_LABEL[platform as keyof typeof PLATFORM_LABEL]}</span>
                <Bar value={n} max={max} label={`${n} games on ${PLATFORM_LABEL[platform as keyof typeof PLATFORM_LABEL]}`} />
                <span className="w-8 text-right text-text-primary">{n}</span>
              </li>
            ))}
          </ul>
          {d.multi_platform > 0 && (
            <p className="text-sm text-text-muted">
              {d.multi_platform} of them are on more than one platform and count once.
            </p>
          )}
          {d.nintendo_games > 0 && (
            <p className="text-sm text-text-muted">
              Nintendo games always count. Hours are known for {d.nintendo_games_with_hours} of {d.nintendo_games}.
            </p>
          )}
        </div>
      )
    }

    case "top_game": {
      const g = card.data
      return (
        <div className="space-y-4">
          <div className="flex gap-4">
            <Cover game={g} className="w-24" />
            <div className="min-w-0">
              <h3 className="text-2xl font-semibold text-text-primary">{g.name}</h3>
              <p className="mt-1 text-sm text-text-secondary">{platformNames(g)}</p>
              {g.genres.length > 0 && <p className="text-sm text-text-muted">{g.genres.join(" · ")}</p>}
            </div>
          </div>
          <Big>{formatHours(g.lifetime_hours)}</Big>
          <p className="text-text-secondary">
            lifetime hours · {Math.round(g.share_of_hours * 100)}% of the hours across the games you played
          </p>
          {g.achievements ? (
            <div className="flex items-center gap-3 text-sm">
              <span className="text-text-secondary">Achievements</span>
              <Bar
                value={g.achievements.unlocked}
                max={g.achievements.total}
                label={`${g.achievements.unlocked} of ${g.achievements.total} achievements`}
              />
              <span className="text-text-primary">{g.achievements.unlocked}/{g.achievements.total}</span>
            </div>
          ) : (
            <p className="text-sm text-text-muted">This game has no achievements or trophies.</p>
          )}
        </div>
      )
    }

    case "top_ten": {
      const { entries } = card.data
      const max = entries[0]?.lifetime_hours ?? 1
      return (
        <div>
          <p className="mb-2 text-xs text-text-muted">Lifetime hours</p>
        <ol className="space-y-2">
          {entries.map((g, i) => (
            <li key={g.game_id} className="flex items-center gap-3 text-sm">
              <span className="w-5 text-right font-orbitron text-xs text-text-muted">{i + 1}</span>
              <span className="w-40 truncate text-text-primary" title={g.name}>{g.name}</span>
              <Bar value={g.lifetime_hours} max={max} label={`${formatHours(g.lifetime_hours)} hours`} />
              <span className="w-14 text-right text-text-secondary">{formatHours(g.lifetime_hours)}h</span>
            </li>
          ))}
        </ol>
        </div>
      )
    }

    case "comebacks": {
      const { entries } = card.data
      return (
        <div className="space-y-3">
          <h3 className="text-xl font-semibold text-text-primary">
            {entries.length} old favourite{entries.length === 1 ? "" : "s"} found you again
          </h3>
          <ul className="space-y-3">
            {entries.slice(0, 4).map((g) => (
              <li key={g.game_id} className="flex items-center gap-3">
                <Cover game={g} className="w-12" />
                <div className="min-w-0 text-sm">
                  <p className="font-semibold text-text-primary">{g.name}</p>
                  <p className="text-text-secondary">
                    First unlock {g.first_year}, last unlock {g.last_year_before}, back in {year}.
                  </p>
                </div>
              </li>
            ))}
          </ul>
        </div>
      )
    }

    case "taste": {
      const { words } = card.data
      const sizes = cloudSizes(words)
      return (
        <div className="space-y-3">
          <ul aria-label="Genres and tags by hours played" className="flex flex-wrap items-baseline justify-center gap-x-4 gap-y-1">
            {words.map((w, i) => (
              <li
                key={w.word}
                className={cn("font-semibold", CLOUD_COLOURS[i % CLOUD_COLOURS.length])}
                style={{ fontSize: `${sizes[i]}rem` }}
              >
                {w.word}
              </li>
            ))}
          </ul>
          {words.length >= 3 && (
            <p className="text-center text-sm text-text-secondary">
              {words[0].word} led, then {words[1].word} and {words[2].word}.
            </p>
          )}
        </div>
      )
    }

    case "completion": {
      const d = card.data
      const columns = [
        { title: "PlayStation platinum", games: d.platinum },
        { title: "Steam 100%", games: d.steam_100 },
        { title: "Xbox 100%", games: d.xbox_100 },
      ]
      return (
        <div className="space-y-4">
          <h3 className="text-xl font-semibold text-text-primary">
            {d.total_games} game{d.total_games === 1 ? "" : "s"} taken all the way
          </h3>
          <div className="grid gap-4 sm:grid-cols-4">
            {columns.map((c) => (
              <div key={c.title}>
                <p className="font-orbitron text-3xl text-warning-300">{c.games.length}</p>
                <p className="mb-2 text-xs text-text-muted">{c.title}</p>
                <GameList games={c.games} empty="None this year" />
              </div>
            ))}
            <div>
              <p className="font-orbitron text-3xl text-text-muted" aria-label="Not counted yet">?</p>
              <p className="mb-2 text-xs text-text-muted">Xbox Mythic</p>
              <p className="text-sm text-text-muted">Needs new data. Not counted yet.</p>
            </div>
          </div>
          <p className="text-sm text-text-secondary">
            Across the games you played, {d.unlocked} of {d.possible} achievements and trophies are unlocked.
          </p>
        </div>
      )
    }

    case "calendar": {
      const d = card.data
      const weeks = calendarWeeks(year, d.days)
      return (
        <div className="space-y-3">
          <h3 className="text-xl font-semibold text-text-primary">{d.play_days} {d.play_days === 1 ? "day" : "days"} of play</h3>
          <div
            role="img"
            aria-label={`Calendar of ${d.play_days} ${d.play_days === 1 ? "day" : "days"} with dated play in ${year}`}
            className="flex gap-0.5 overflow-x-auto pb-1"
          >
            {weeks.map((week, w) => (
              <div key={w} className="flex flex-col gap-0.5">
                {week.map((cell, i) => (
                  <div
                    key={i}
                    title={cell ? `${cell.date}: ${cell.count}` : undefined}
                    className={cn("h-3 w-3 rounded-sm", cell ? LEVEL_CLASS[cell.level] : "bg-transparent")}
                  />
                ))}
              </div>
            ))}
          </div>
          <p className="text-sm text-text-secondary">
            Longest streak: {d.longest_streak} day{d.longest_streak === 1 ? "" : "s"}
            {d.streak_end ? `, ending ${d.streak_end}` : ""}.
          </p>
        </div>
      )
    }

    case "rhythm": {
      const d = card.data
      const max = Math.max(...d.weekday_days, 1)
      return (
        <div className="space-y-3">
          <h3 className="text-xl font-semibold text-text-primary">{WEEKDAYS[d.best_weekday]}s were your day</h3>
          <p className="text-sm text-text-secondary">{Math.round(d.weekend_share * 100)}% of your play days fell on a weekend.</p>
          <ul className="flex h-24 items-end gap-2" aria-label="Play days by weekday">
            {d.weekday_days.map((n, i) => (
              <li key={WEEKDAYS[i]} className="flex flex-1 flex-col items-center justify-end gap-1" title={`${WEEKDAYS[i]}: ${n}`}>
                <div
                  className={cn("w-full rounded-t", i === d.best_weekday ? "bg-green-400" : "bg-purple-500")}
                  style={{ height: `${Math.max(4, (100 * n) / max)}%` }}
                />
                <span className="text-2xs text-text-muted">{WEEKDAYS[i][0]}</span>
              </li>
            ))}
          </ul>
        </div>
      )
    }

    case "new_vs_classic": {
      const d = card.data
      const max = Math.max(...d.buckets.map((b) => b.count), 1)
      return (
        <div className="space-y-3">
          <p className="text-sm text-text-secondary">
            {d.new_count} released in {year}, {d.classic_count} older.
            {d.unknown_count > 0 ? ` ${d.unknown_count} have no release year.` : ""}
          </p>
          <ul className="flex h-28 items-end gap-2" aria-label="Games played by release year">
            {d.buckets.map((b) => (
              <li key={b.label} className="flex flex-1 flex-col items-center justify-end gap-1" title={`${b.label}: ${b.count}`}>
                <div className="w-full rounded-t bg-catalog-500" style={{ height: `${Math.max(4, (100 * b.count) / max)}%` }} />
                <span className="text-2xs text-text-muted">{b.label}</span>
              </li>
            ))}
          </ul>
        </div>
      )
    }

    case "ratings": {
      const d = card.data
      const max = Math.max(...d.histogram, 1)
      return (
        <div className="space-y-3">
          <p className="text-sm text-text-secondary">
            {d.rated_count} rated, averaging {d.average} out of 10.
          </p>
          <ul className="flex h-20 items-end gap-1" aria-label="Number of games per rating">
            {d.histogram.map((n, i) => (
              <li key={i} className="flex flex-1 flex-col items-center justify-end gap-1" title={`${i + 1}: ${n}`}>
                <div className="w-full rounded-t bg-warning-400" style={{ height: `${Math.max(4, (100 * n) / max)}%` }} />
                <span className="text-2xs text-text-muted">{i + 1}</span>
              </li>
            ))}
          </ul>
          <p className="text-sm text-text-muted">
            Top rated: {d.top.map((g) => `${g.name} (${g.rating})`).join(", ")}
          </p>
        </div>
      )
    }

    case "player_type": {
      const d = card.data
      return (
        <div className="space-y-3">
          <p className="text-sm text-text-secondary">You are</p>
          <h3 className="font-orbitron text-3xl font-bold text-text-primary">{d.type.name}</h3>
          <p className="text-text-secondary">{d.type.description}</p>
          <p className="text-sm text-text-muted"><strong className="text-text-secondary">Because:</strong> {d.type.why}.</p>
          {d.also.length > 0 && (
            <p className="text-sm text-text-muted">
              Also a bit of: {d.also.map((t) => `${t.name} (${t.why})`).join("; ")}.
            </p>
          )}
          <details className="text-sm text-text-muted">
            <summary className="cursor-pointer">Types waiting for more data</summary>
            <ul className="mt-2 space-y-1">
              {d.needs_data.map((t) => (
                <li key={t.key}><strong className="text-text-secondary">{t.name}</strong>: {t.rule}</li>
              ))}
            </ul>
          </details>
        </div>
      )
    }
  }
}
