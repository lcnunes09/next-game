import { BarChart } from "@/components/wrap-up/BarChart"
import { CoverThumb } from "@/components/cards/CoverThumb"
import { cn, steamLibraryCoverUrl } from "@/lib/utils"
import {
  calendarWeeks,
  cloudSizes,
  formatHours,
  PLATFORM_LABEL,
  rankedHours,
  rankedHoursText,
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
      const { hours, lifetime_hours, by_month, tracked_since, at_least, log_since, unplaced_hours } = card.data
      const monthsChart = by_month && (
        <BarChart
          ariaLabel="Hours counted per month"
          gap="gap-1"
          items={by_month.map((h, i) => ({
            key: MONTHS[i],
            label: MONTHS[i][0],
            value: h,
            // Whole hours above the bar so twelve labels fit on a phone;
            // the exact figure stays in the description.
            valueText: h === null ? undefined : String(Math.round(h)),
            description: `${MONTHS[i]}: ${h === null ? "not counted" : `${formatHours(h)} ${h === 1 ? "hour" : "hours"}`}`,
          }))}
        />
      )
      if (hours === null && by_month?.some((h) => h !== null)) {
        // Part of the year is measured: show those months, never a year total (specs/year-wrap-up-truthful-data.md, Phase 5).
        return (
          <div className="space-y-3">
            <h3 className="text-xl font-semibold text-text-primary">Your {year} hours are not counted for the whole year</h3>
            {monthsChart}
            <p className="text-xs text-text-muted">
              Months with a bar are counted from the play log and weekly checks{log_since ? `, the log starting ${log_since}` : ""}; months follow your time zone, the first month may be partial and each figure is at least what you played. Months with a dashed line are not counted.
              {unplaced_hours ? ` ${unplaced_hours} more hours cannot be placed in one month.` : ""}
            </p>
            <p className="text-xs text-text-muted">For context, the games you played this year hold {formatHours(lifetime_hours)} all-time hours.</p>
          </div>
        )
      }
      if (hours === null || !by_month) {
        return (
          <div className="space-y-3">
            <h3 className="text-xl font-semibold text-text-primary">Your {year} hours are not counted yet</h3>
            <p className="text-sm text-text-secondary">{tracked_since ? `Weekly playtime checks have run since the week of ${tracked_since}.` : "Weekly playtime checks have not started for these platforms."}</p>
            <p className="text-sm text-text-muted">
              For context, the games you played this year hold {formatHours(lifetime_hours)} all-time hours.
            </p>
          </div>
        )
      }
      return (
        <div className="space-y-3">
          <Big>{formatHours(hours)}</Big>
          <p className="text-text-secondary">{at_least ? "hours at least, counted since the week of" : "hours counted since the week of"} {tracked_since}</p>
          {monthsChart}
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
          <Big>{formatHours(rankedHours(g).hours)}</Big>
          <p className="text-text-secondary">
            {rankedHours(g).basis === "year" ? "hours counted this year" : "all-time hours"} · {Math.round(g.share_of_hours * 100)}% of the hours across the games you played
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
      const first = entries[0] ? rankedHours(entries[0]) : null
      const max = first?.hours || 1
      const yearBasis = first?.basis === "year"
      return (
        <div>
          <p className="mb-2 text-xs text-text-muted">{yearBasis ? "Hours counted this year" : "All-time hours"}</p>
        <ol className="space-y-2">
          {entries.map((g, i) => (
            <li key={g.game_id} className="flex items-center gap-3 text-sm">
              <span className="w-5 text-right font-orbitron text-xs text-text-muted">{i + 1}</span>
              <span className="w-40 truncate text-text-primary" title={g.name}>{g.name}</span>
              <Bar value={rankedHours(g).hours} max={max} label={rankedHoursText(g)} />
              <span className="w-14 text-right text-text-secondary">{formatHours(rankedHours(g).hours)}h</span>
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
          <ul aria-label="Genres and tags by number of games" className="flex flex-wrap items-baseline justify-center gap-x-4 gap-y-1">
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
          <div className="grid gap-4 sm:grid-cols-3">
            {columns.map((c) => (
              <div key={c.title}>
                <p className="font-orbitron text-3xl text-warning-300">{c.games.length}</p>
                <p className="mb-2 text-xs text-text-muted">{c.title}</p>
                <GameList games={c.games} empty="None this year" />
              </div>
            ))}
          </div>
          <p className="text-sm text-text-secondary">
            Across the games you played, {d.lifetime_unlocked} of {d.lifetime_possible} achievements and trophies are unlocked, counted over all time.
          </p>
        </div>
      )
    }

    case "calendar": {
      const d = card.data
      const weeks = calendarWeeks(year, d.days)
      return (
        <div className="space-y-3">
          <h3 className="text-xl font-semibold text-text-primary">{d.play_days} {d.play_days === 1 ? "day" : "days"} with a sign of play</h3>
          <div
            role="img"
            aria-label={`Calendar of ${d.play_days} ${d.play_days === 1 ? "day" : "days"} with a sign of play in ${year}`}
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
      return (
        <div className="space-y-3">
          <h3 className="text-xl font-semibold text-text-primary">
            {d.best_weekday === null ? "No single day stands out" : `${WEEKDAYS[d.best_weekday]}s were your day`}
          </h3>
          <p className="text-sm text-text-secondary">{Math.round(d.weekend_share * 100)}% of your days with a sign of play fell on a weekend.</p>
          <BarChart
            ariaLabel="Days with a sign of play by weekday"
            items={d.weekday_days.map((n, i) => ({
              key: WEEKDAYS[i],
              label: WEEKDAYS[i][0],
              value: n,
              description: `${WEEKDAYS[i]}: ${n} play ${n === 1 ? "day" : "days"}`,
              highlight: i === d.best_weekday,
            }))}
          />
        </div>
      )
    }

    case "new_vs_classic": {
      const d = card.data
      return (
        <div className="space-y-3">
          <p className="text-sm text-text-secondary">
            {d.new_count} released in {year}, {d.classic_count} older.
          </p>
          <BarChart
            ariaLabel="Games played by release year"
            barClass="bg-catalog-500"
            plotPx={112}
            gap="gap-1"
            items={d.buckets.map((b) => ({
              key: b.label,
              label: b.label,
              value: b.count,
              description: `${b.label}: ${b.count} ${b.count === 1 ? "game" : "games"}`,
            }))}
          />
        </div>
      )
    }

    case "ratings": {
      const d = card.data
      return (
        <div className="space-y-3">
          <p className="text-sm text-text-secondary">
            {d.rated_count} rated, averaging {d.average} out of 10.
          </p>
          <BarChart
            ariaLabel="Number of games per rating"
            barClass="bg-warning-400"
            plotPx={80}
            gap="gap-1"
            items={d.histogram.map((n, i) => ({
              key: String(i + 1),
              label: String(i + 1),
              value: n,
              description: `Rated ${i + 1}: ${n} ${n === 1 ? "game" : "games"}`,
            }))}
          />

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
        </div>
      )
    }
  }
}
