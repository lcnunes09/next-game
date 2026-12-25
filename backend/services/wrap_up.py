"""
Year wrap-up: twelve cards computed from one user's library
(specs/year-wrap-up.md, Phase 1).

Two layers, so every rule is testable without a database:

* ``build_wrap_up`` takes plain rows (``GameRow``, ``EventRow``) and returns plain
  dicts. It holds all the rules.
* ``load_rows`` is the one function that touches the database.

Honesty rules the cards follow:

* "Played in the year" needs dated evidence inside the year (a source's last
  played date or an achievement unlock). Lifetime playtime alone never counts.
* Hours are lifetime totals until weekly snapshots exist, and are labelled so.
  Year hours stay ``None`` rather than being estimated.
* A card with nothing to show says ``no_data``; a card that waits on a data
  source that does not exist yet says ``needs_data``.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

import platforms as platform_ids
from services import time_zone as tz
from models import PlayChange, PlaytimeSnapshot, SwitchPlayDay, User, UserGame, UserGameAchievement, UserGameSource

#: Platforms shown to the owner, in display order.
GROUPS: tuple[str, ...] = ("playstation", "xbox", "steam", "nintendo")

CARD_ORDER: tuple[str, ...] = (
    "total_hours", "games_played", "top_game", "top_ten", "comebacks", "taste",
    "completion", "calendar", "rhythm", "new_vs_classic", "ratings", "player_type",
)

#: Words kept in the taste cloud.
MAX_CLOUD_WORDS = 30
#: Release years shown one by one; older ones share an "Earlier" bar.
RELEASE_YEARS_SHOWN = 8
#: A weekday stands out when it has this many times the average day's count.
STANDOUT_FACTOR = 1.3
#: The first Monday of a year is never later than this day of January.
FIRST_WEEK_LAST_DAY = 7
#: Fewest items a chart or average needs before it is shown (specs/year-wrap-up-truthful-data.md).
MIN_BAR_ITEMS = 5
MIN_RATINGS = 3
MIN_CALENDAR_DAYS = 20
MIN_CALENDAR_SPAN_DAYS = 42
MIN_RHYTHM_DAYS = 30
MIN_COMEBACKS = 2
MIN_CLOUD_GAMES = 8
#: A card says "Complete" only when at least this share of the games it covers has the data it needs.
COMPLETE_SHARE = 0.9


# ── rows ─────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class SourceRow:
    platform: str
    playtime_minutes: Optional[int]
    last_played: Optional[datetime]
    achievements_unlocked: Optional[int] = None
    achievements_total: Optional[int] = None


@dataclass(frozen=True)
class GameRow:
    game_id: int
    name: str
    sources: list[SourceRow]
    steam_appid: Optional[int] = None
    igdb_cover_url: Optional[str] = None
    genres: list[str] = field(default_factory=list)
    steam_tags: list[str] = field(default_factory=list)
    release_year: Optional[int] = None
    status: str = "backlog"
    #: True only when the owner set the status by hand; sync-set statuses stay False.
    status_locked: bool = False
    personal_rating: Optional[int] = None
    completed_at: Optional[datetime] = None
    achievement_count: int = 0
    achievement_unlocked: int = 0


@dataclass(frozen=True)
class EventRow:
    """One dated achievement or trophy unlock."""
    game_id: int
    platform: str
    when: datetime
    trophy_type: Optional[str] = None


@dataclass(frozen=True)
class SnapshotRow:
    """One platform's lifetime minutes for one game as of one week (Monday)."""
    game_id: int
    platform: str
    week_start: date
    playtime_minutes: Optional[int]
    #: Steam's minutes in the 14 days before the check; null for other platforms.
    playtime_2weeks: Optional[int] = None
    #: The platform's last-played time as it stood at the check, kept as dated evidence.
    last_played: Optional[datetime] = None


@dataclass(frozen=True)
class ChangeRow:
    """One play-change log row: minutes a game's lifetime total grew between two checks."""
    game_id: int
    platform: str
    observed_on: date
    window_start: date
    minutes_gained: int


def platform_group(platform: str) -> Optional[str]:
    """Map a stored source platform to one of the four shown groups."""
    if platform == platform_ids.STEAM:
        return "steam"
    if platform == platform_ids.XBOX:
        return "xbox"
    if platform == platform_ids.SWITCH:
        return "nintendo"
    if platform == platform_ids.PLAYSTATION or platform in platform_ids.PS_CONSOLES:
        return "playstation"
    return None


# ── per-game view for the chosen year and platforms ──────────────────────────

@dataclass
class _Played:
    row: GameRow
    groups: list[str]
    minutes: int
    events: list[EventRow]
    sources: list[SourceRow]
    #: Weekly snapshots of this game on the chosen platforms; their last-played times are evidence.
    snapshots: list[SnapshotRow] = field(default_factory=list)

    @property
    def achievements(self) -> tuple[int, int]:
        """Unlocked and possible, from the selected platforms' copies only."""
        return (
            sum(s.achievements_unlocked or 0 for s in self.sources),
            sum(s.achievements_total or 0 for s in self.sources),
        )

    @property
    def hours(self) -> float:
        return round(self.minutes / 60, 1)


def _in_year(moment: Optional[datetime], year: int) -> bool:
    return moment is not None and moment.year == year


def _select_played(
    games: list[GameRow], events: list[EventRow], year: int, selected: set[str],
    snapshots: Optional[list[SnapshotRow]] = None,
) -> list[_Played]:
    by_game: dict[int, list[EventRow]] = defaultdict(list)
    for event in events:
        if platform_group(event.platform) in selected:
            by_game[event.game_id].append(event)

    snaps_by_game: dict[int, list[SnapshotRow]] = defaultdict(list)
    for snapshot in snapshots or []:
        if platform_group(snapshot.platform) in selected and _in_year(snapshot.last_played, year):
            snaps_by_game[snapshot.game_id].append(snapshot)

    played: list[_Played] = []
    for row in games:
        sources = [s for s in row.sources if platform_group(s.platform) in selected]
        if not sources:
            continue
        game_events = by_game.get(row.game_id, [])
        game_snaps = snaps_by_game.get(row.game_id, [])
        dated = (
            bool(game_snaps) or
            any(_in_year(s.last_played, year) for s in sources)
            or any(_in_year(e.when, year) for e in game_events)
            or _in_year(row.completed_at, year)
        )
        if not dated:
            continue
        groups = sorted({platform_group(s.platform) for s in sources}, key=GROUPS.index)
        minutes = sum(s.playtime_minutes or 0 for s in sources)
        played.append(_Played(row, groups, minutes, game_events, sources, game_snaps))
    return played


def _ref(p: _Played, hours: Optional[float] = None, basis: str = "all_time") -> dict:
    """A game reference. ``hours`` is the figure a card ranks by, ``basis`` says whether it is all-time or the year's."""
    return {
        "game_id": p.row.game_id,
        "name": p.row.name,
        "steam_appid": p.row.steam_appid,
        "igdb_cover_url": p.row.igdb_cover_url,
        "platforms": p.groups,
        "lifetime_hours": p.hours,
        "hours": p.hours if hours is None else hours,
        "hours_basis": basis,
    }


def _card(
    card_id: str, status: str, note: str, data: Optional[dict] = None, coverage: Optional[dict] = None
) -> dict:
    card = {"id": card_id, "status": status, "note": note, "data": data or {}}
    if coverage is not None:
        card["coverage"] = coverage
    return card


def _coverage(covered: int, total: int, text: str) -> dict:
    """How many of a card's games have the data it needs: ``covered`` of ``total`` games."""
    return {"unit": "games", "covered": covered, "total": total, "text": text}


def _day_coverage(days: int) -> dict:
    """A day-count card has no denominator: the count itself is the evidence."""
    return {"unit": "days", "count": days, "text": f"{days} days with a sign of play"}


def _complete_status(covered: int, total: int) -> str:
    return "available" if total > 0 and covered * 10 >= total * 9 else "partial"


def _too_little(card_id: str, need: int, have: int, what: str) -> dict:
    """A card below its sample floor shows no chart, so a thin sample is never read as a pattern."""
    return _card(card_id, "no_data", f"Not enough data yet: {need} {what} are needed, {have} so far.")


# ── cards ────────────────────────────────────────────────────────────────────

def _first_check_gain(row: SnapshotRow, year: int) -> Optional[int]:
    """Minutes a game's first check can count: Steam's two-week figure, when it fits inside the lifetime total.

    Only Steam reports it. A figure larger than the lifetime minutes is a
    platform glitch and counts nothing (specs/year-wrap-up-truthful-data.md).
    """
    two_weeks, lifetime = row.playtime_2weeks, row.playtime_minutes
    # The 14 days end at the check, which is on or after the week's Monday, so a
    # window that starts inside the year needs the Monday itself 14 days into it.
    if (row.week_start - timedelta(days=14)).year != year or row.week_start.year != year \
            or not two_weeks or lifetime is None or two_weeks > lifetime:
        return None
    return two_weeks


def _year_growth(
    snapshots: list[SnapshotRow], year: int, selected: set[str]
) -> tuple[list[float], list[bool], dict[int, float]]:
    """Hours gained per month of the year, which months were measured, and hours gained per game.

    The growth between two snapshots of one game and platform is time played in
    between. A game's first snapshot is only a baseline, and a drop is a
    platform glitch more often than a reset, so it keeps the older baseline.
    """
    growth = [0.0] * 12
    measured = [False] * 12
    per_game: dict[int, float] = defaultdict(float)
    series: dict[tuple[int, str], list[SnapshotRow]] = defaultdict(list)
    for snapshot in snapshots:
        if platform_group(snapshot.platform) in selected:
            series[(snapshot.game_id, snapshot.platform)].append(snapshot)
    for (game_id, _platform), rows in series.items():
        baseline: Optional[int] = None
        for row in sorted(rows, key=lambda r: r.week_start):
            if row.playtime_minutes is None:
                continue
            if baseline is None and _first_check_gain(row, year) is not None:
                # Steam reports the last 14 days, so a game's first check can still count what it saw.
                gained = _first_check_gain(row, year) / 60
                month = row.week_start.month - 1
                growth[month] += gained
                measured[month] = True
                per_game[game_id] += gained
                baseline = row.playtime_minutes
            elif baseline is not None and row.playtime_minutes >= baseline:
                if row.week_start.year == year:
                    gained = (row.playtime_minutes - baseline) / 60
                    month = row.week_start.month - 1
                    growth[month] += gained
                    measured[month] = True
                    per_game[game_id] += gained
                baseline = row.playtime_minutes
            elif baseline is None:
                baseline = row.playtime_minutes
    return growth, measured, dict(per_game)


def _log_growth(
    changes: list[ChangeRow], year: int, selected: set[str]
) -> tuple[list[float], list[bool], float, Optional[date]]:
    """Hours per month from the play-change log (specs/year-wrap-up-truthful-data.md, Phase 5).

    A month is measured only when it has log rows. A row whose window began in an
    earlier month cannot be placed in one month, so it is counted apart as
    unplaced hours and never added to a month.
    """
    growth = [0.0] * 12
    measured = [False] * 12
    unplaced = 0.0
    since: Optional[date] = None
    for change in changes:
        if platform_group(change.platform) not in selected or change.observed_on.year != year:
            continue
        since = change.observed_on if since is None else min(since, change.observed_on)
        hours = change.minutes_gained / 60
        if (change.window_start.year, change.window_start.month) != (year, change.observed_on.month):
            unplaced += hours
            continue
        month = change.observed_on.month - 1
        growth[month] += hours
        measured[month] = True
    return growth, measured, unplaced, since


def _tracking(
    first_weeks: dict[str, date], year: int, selected: set[str], needed: set[str]
) -> tuple[Optional[date], bool]:
    """The first week of weekly checks for the chosen platforms, and whether they cover the whole year.

    ``needed`` holds the platform groups with played games that report minutes.
    Each needs a first week by the first week of the year; a group with none, or
    one that began later, leaves part of the year uncounted. The first week is a
    baseline, not a count: play before the second check of a game is unknown.
    """
    begun = {platform: d for platform, d in first_weeks.items() if platform_group(platform) in selected}
    if not begun:
        return None, False
    started = {platform_group(platform) for platform in begun}
    covered = needed <= started and max(begun.values()) <= date(year, 1, FIRST_WEEK_LAST_DAY)
    return min(begun.values()), covered


def _groups_with_minutes(played: list[_Played]) -> set[str]:
    """Groups in which a played game reports minutes. Nintendo records none, so it never needs checks."""
    return {
        platform_group(s.platform) for p in played for s in p.sources
        if (s.playtime_minutes or 0) > 0 and platform_group(s.platform) != "nintendo"
    }


def _months(growth: list[float], measured: list[bool], unplaced: float, log_since: Optional[date]) -> dict:
    """The per-month fields of the hours card; an unmeasured month is None, never zero."""
    return {
        "by_month": [round(g, 1) if m else None for g, m in zip(growth, measured)],
        "unplaced_hours": round(unplaced, 1),
        "log_since": log_since.isoformat() if log_since else None,
    }


def _total_hours(
    played: list[_Played],
    snapshots: list[SnapshotRow],
    first_weeks: dict[str, date],
    year: int,
    selected: set[str],
    changes: list[ChangeRow],
    zone: str = tz.DEFAULT,
) -> dict:
    lifetime = round(sum(p.minutes for p in played) / 60, 1)
    growth, measured, _ = _year_growth(snapshots, year, selected)
    # A month the log covers takes the larger of the log and the weekly checks, because the log may
    # have started mid-month; each is a floor, so the larger one is the better floor.
    log_growth, log_measured, unplaced, log_since = _log_growth(changes, year, selected)
    for i in range(12):
        if log_measured[i]:
            growth[i] = max(growth[i], log_growth[i]) if measured[i] else log_growth[i]
            measured[i] = True
    since, covers_year = _tracking(first_weeks, year, selected, _groups_with_minutes(played))
    tracked_since = since.isoformat() if since else None

    if not covers_year or not any(measured):
        context = " The all-time hours of the games you played are shown for context."
        if since is None:
            note = f"Weekly playtime checks have not recorded anything for these platforms yet, so hours for {year} cannot be counted." + context
        elif covers_year:
            note = f"No game has two weekly checks inside {year} yet, so hours for {year} are not counted." + context
        else:
            note = (
                f"Weekly playtime checks have run since the week of {since.isoformat()}, "
                f"which does not cover the whole of {year} on every platform, so hours for {year} are not counted."
            ) + context
        data = {"hours": None, "lifetime_hours": lifetime, "tracked_since": tracked_since}
        if any(log_measured):
            # A partly covered year shows only the months the play log touches; snapshot-only months stay out.
            shown = [m and l for m, l in zip(measured, log_measured)]
            data.update(_months(growth, shown, unplaced, log_since))
            note += (
                f" Months with a bar are counted from the play log and weekly checks and are at least what you played;"
                f" the first month may be partial, months follow your time zone ({zone}), and months without a bar are not counted."
            )
        return _card("total_hours", "needs_data", note, data)
    return _card(
        "total_hours", "partial",
        f"Counted from weekly snapshots since {tracked_since}, by the week each was recorded (weeks start on Monday, UTC). "
        "A game counts from its second snapshot, or from its first when Steam reports its last two weeks; other play before tracking is not known, and the last days of the year may be missing until the next year's first snapshot. "
        "This is at least what you played.",
        {"hours": round(sum(growth), 1), "at_least": True,
         **_months(growth, measured, unplaced, log_since),
         "tracked_since": tracked_since, "lifetime_hours": lifetime},
    )


def _games_played(played: list[_Played]) -> dict:
    by_platform = Counter(g for p in played for g in p.groups)
    nintendo = [p for p in played if "nintendo" in p.groups]
    with_hours = sum(
        1 for p in nintendo
        if any(platform_group(s.platform) == "nintendo" and (s.playtime_minutes or 0) > 0 for s in p.sources)
    )
    status, note = (
        ("partial", "A game on more than one platform counts once. Games with no dated sign of play this year are not counted.")
        if played else ("no_data", "No dated play found for this year yet.")
    )
    return _card("games_played", status, note, {
        "count": len(played),
        "by_platform": dict(by_platform),
        "multi_platform": sum(1 for p in played if len(p.groups) > 1),
        "nintendo_games": len(nintendo),
        "nintendo_games_with_hours": with_hours,
    })


def _ranked(played: list[_Played], year_hours: Optional[dict[int, float]]) -> list[tuple[_Played, float]]:
    """Games with the hours they are ranked by: the year's counted hours when tracking covers the year, else all-time."""
    if year_hours is None:
        exact = [(p, p.minutes / 60) for p in played]
    else:
        exact = [(p, year_hours.get(p.row.game_id, 0.0)) for p in played]
    # A game under 3 minutes would show as 0.0 hours, which says nothing, so it is not ranked.
    exact = [(p, h) for p, h in exact if round(h, 1) > 0]
    # Sorted on the unrounded hours; rounding is for display only.
    exact.sort(key=lambda pair: (-pair[1], pair[0].row.name))
    return [(p, round(h, 1)) for p, h in exact]


def _basis(year_hours: Optional[dict[int, float]]) -> str:
    return "all_time" if year_hours is None else "year"


def _top_game(played: list[_Played], year_hours: Optional[dict[int, float]]) -> dict:
    ranked = _ranked(played, year_hours)
    if not ranked:
        return _card("top_game", "no_data", "No hours counted for the games played this year.")
    top, hours = ranked[0]
    total = sum(h for _, h in ranked)
    row = top.row
    unlocked, possible = top.achievements
    achievements = {"unlocked": unlocked, "total": possible} if possible > 0 else None
    note = (
        "Ranked by all-time hours among the games played this year. Hours for the year are counted from weekly checks once a whole year is covered."
        if year_hours is None else
        "Ranked by the hours counted from weekly checks during the year. This is at least what was played."
    )
    return _card(
        "top_game", "partial", note,
        {**_ref(top, hours, _basis(year_hours)), "genres": list(row.genres or []),
         "share_of_hours": round(hours / total, 2), "achievements": achievements},
    )


def _top_ten(played: list[_Played], year_hours: Optional[dict[int, float]]) -> dict:
    ranked = _ranked(played, year_hours)[:10]
    if not ranked:
        return _card("top_ten", "no_data", "No hours counted for the games played this year.")
    note = (
        "Ranked by all-time hours among the games played this year. Shows fewer than ten when fewer were played."
        if year_hours is None else
        "Ranked by the hours counted from weekly checks during the year. Shows fewer than ten when fewer have counted hours."
    )
    return _card(
        "top_ten", "partial", note,
        {"entries": [_ref(p, h, _basis(year_hours)) for p, h in ranked]},
    )


def _comeback_entries(played: list[_Played], year: int) -> list[dict]:
    entries = []
    for p in played:
        earlier = sorted({e.when.year for e in p.events if e.when.year < year})
        if earlier and earlier[-1] <= year - 2:
            entries.append({**_ref(p), "first_year": earlier[0], "last_year_before": earlier[-1]})
    entries.sort(key=lambda e: (-(year - e["last_year_before"]), e["name"]))
    return entries


def _comebacks(played: list[_Played], year: int) -> dict:
    entries = _comeback_entries(played, year)
    if not entries:
        return _card(
            "comebacks", "no_data",
            "No old game with dated unlocks or Switch play days found coming back this year.",
        )
    if len(entries) < MIN_COMEBACKS:
        return _too_little("comebacks", MIN_COMEBACKS, len(entries), "games back after a year away")
    return _card(
        "comebacks", "partial",
        "Found from achievement and trophy unlock dates and Switch play days, so games with neither cannot show up here.",
        {"entries": entries},
    )


def _taste(played: list[_Played]) -> dict:
    # Sized by how many games carry a word: hours would let one long game outweigh the rest.
    weights: dict[str, int] = defaultdict(int)
    display: dict[str, str] = {}
    with_words = 0
    for p in played:
        seen: set[str] = set()
        for word in [*(p.row.genres or []), *(p.row.steam_tags or [])]:
            key = word.strip().lower()
            if not key or key in seen:
                continue
            seen.add(key)
            display.setdefault(key, word.strip())
            weights[key] += 1
        with_words += 1 if seen else 0
    if not weights:
        return _card("taste", "no_data", "The games played this year have no genres or tags yet.")
    if with_words < MIN_CLOUD_GAMES:
        return _too_little("taste", MIN_CLOUD_GAMES, with_words, "games with genres or tags")
    top = sorted(weights.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_CLOUD_WORDS]
    return _card(
        "taste", "partial",
        "Genres and Steam tags, sized by how many games you played carry them.",
        {"words": [{"word": display[k], "weight": v} for k, v in top]},
        _coverage(with_words, len(played), f"{with_words} of {len(played)} games have genres or tags"),
    )


def _completion(played: list[_Played], year: int) -> dict:
    platinum: dict[int, _Played] = {}
    for p in played:
        if any(e.trophy_type == "platinum" and _in_year(e.when, year) for e in p.events):
            platinum[p.row.game_id] = p

    def finished_in_year(p: _Played, group: str) -> bool:
        """100% on this platform, dated by its last unlock; completed_at only when no unlock has a date."""
        complete = any(
            platform_group(s.platform) == group
            and (s.achievements_total or 0) > 0
            and s.achievements_unlocked == s.achievements_total
            for s in p.sources
        )
        if not complete:
            return False
        unlock_years = [e.when.year for e in p.events if platform_group(e.platform) == group]
        if unlock_years:
            return max(unlock_years) == year
        return _in_year(p.row.completed_at, year)

    def finished(group: str) -> list[_Played]:
        return [p for p in played if finished_in_year(p, group)]

    steam, xbox = finished("steam"), finished("xbox")
    distinct = {p.row.game_id for p in [*platinum.values(), *steam, *xbox]}
    data = {
        "platinum": [_ref(p) for p in platinum.values()],
        "steam_100": [_ref(p) for p in steam],
        "xbox_100": [_ref(p) for p in xbox],
        "total_games": len(distinct),
        # Lifetime counts on the copies of the games played this year, not unlocks dated in the year.
        "lifetime_unlocked": sum(p.achievements[0] for p in played),
        "lifetime_possible": sum(p.achievements[1] for p in played),
    }
    if not distinct:
        return _card("completion", "no_data", "No game reached 100% this year.", data)
    return _card(
        "completion", "partial",
        "Platinum and 100% are dated by the last unlock, or by the stored completion date when no unlock has a date.",
        data,
    )


def _play_days(played: list[_Played], year: int, zone: str = tz.DEFAULT) -> Counter:
    """Days with a sign of play, cut at midnight in the owner's zone (specs/year-wrap-up-truthful-data.md).

    Stored times are UTC. A Switch play day is already a calendar date from the
    console, so it is never shifted; every other time is cut in ``zone``.
    """
    def day_of(moment: datetime, platform: str) -> date:
        if platform_group(platform) == "nintendo":
            return moment.date()
        return tz.local_date(moment, zone)

    days: Counter = Counter()
    for p in played:
        for event in p.events:
            day = day_of(event.when, event.platform)
            if day.year == year:
                days[day.isoformat()] += 1
        # A last-played time is one piece of evidence however often it was seen:
        # the live source and each weekly snapshot often hold the same time, and a
        # later play moves the live one past the year, so the snapshots keep it.
        seen: set[tuple[str, str]] = set()
        stamps = [(s.platform, s.last_played) for s in p.sources] + [(s.platform, s.last_played) for s in p.snapshots]
        for platform, moment in stamps:
            if moment is None:
                continue
            day = day_of(moment, platform)
            if day.year == year and (platform, day.isoformat()) not in seen:
                seen.add((platform, day.isoformat()))
                days[day.isoformat()] += 1
    return days


def _longest_streak(days: Counter) -> tuple[int, Optional[str]]:
    ordered = sorted(date.fromisoformat(d) for d in days)
    best, best_end, run = 0, None, 0
    previous: Optional[date] = None
    for day in ordered:
        run = run + 1 if previous is not None and day - previous == timedelta(days=1) else 1
        if run > best:
            best, best_end = run, day
        previous = day
    return best, best_end.isoformat() if best_end else None


def _calendar(days: Counter, zone: str = tz.DEFAULT) -> dict:
    if not days:
        return _card("calendar", "no_data", "No dated play found for this year yet.")
    if len(days) < MIN_CALENDAR_DAYS:
        return _too_little("calendar", MIN_CALENDAR_DAYS, len(days), "days with a sign of play")
    ordered = sorted(date.fromisoformat(d) for d in days)
    if (ordered[-1] - ordered[0]).days + 1 < MIN_CALENDAR_SPAN_DAYS:
        return _card(
            "calendar", "no_data",
            f"Not enough data yet: the dated days must span at least {MIN_CALENDAR_SPAN_DAYS // 7} weeks.",
        )
    streak, streak_end = _longest_streak(days)
    return _card(
        "calendar", "partial",
        f"Days with a dated unlock or a last-played date, cut at midnight in {zone}, plus Switch play days (the console's own dates). Real streaks are longer.",
        {"days": dict(days), "play_days": len(days), "longest_streak": streak, "streak_end": streak_end},
        _day_coverage(len(days)),
    )


def _standout_weekday(per_weekday: list[int]) -> Optional[int]:
    """The weekday that clearly leads, or None when days tie or none rises above the average."""
    best = max(per_weekday)
    leaders = [i for i, n in enumerate(per_weekday) if n == best]
    if len(leaders) > 1 or best < STANDOUT_FACTOR * sum(per_weekday) / 7:
        return None
    return leaders[0]


def _rhythm(days: Counter, zone: str = tz.DEFAULT) -> dict:
    if not days:
        return _card("rhythm", "no_data", "No dated play found for this year yet.")
    if len(days) < MIN_RHYTHM_DAYS:
        return _too_little("rhythm", MIN_RHYTHM_DAYS, len(days), "days with a sign of play")
    per_weekday = [0] * 7
    for iso in days:
        per_weekday[date.fromisoformat(iso).weekday()] += 1
    weekend = (per_weekday[5] + per_weekday[6]) / sum(per_weekday)
    return _card(
        "rhythm", "partial",
        f"Weekdays of days with a sign of play: a dated unlock, a last-played date or a Switch play day, cut at midnight in {zone}.",
        {"weekday_days": per_weekday, "weekend_share": round(weekend, 2),
         "best_weekday": _standout_weekday(per_weekday)},
        _day_coverage(len(days)),
    )


def _new_vs_classic(played: list[_Played], year: int) -> dict:
    years = [p.row.release_year for p in played if p.row.release_year]
    unknown = len(played) - len(years)
    if not years:
        return _card("new_vs_classic", "no_data", "The games played this year have no release year yet.")
    if len(years) < MIN_BAR_ITEMS:
        return _too_little("new_vs_classic", MIN_BAR_ITEMS, len(years), "games with a release year")
    first_shown = year - RELEASE_YEARS_SHOWN + 1
    counts = Counter(min(y, year) if y >= first_shown else 0 for y in years)
    buckets = [{"label": "Earlier", "count": counts[0]}] + [
        {"label": str(y), "count": counts[y]} for y in range(first_shown, year + 1)
    ]
    note = "Release year from the game database."
    if unknown:
        noun = "game has" if unknown == 1 else "games have"
        note = f"{unknown} {noun} no release year yet, so they are left out of the chart."
    return _card(
        "new_vs_classic", _complete_status(len(years), len(played)), note,
        {"buckets": buckets, "new_count": sum(1 for y in years if y >= year),
         "classic_count": sum(1 for y in years if y < year), "unknown_count": unknown},
        _coverage(len(years), len(played), f"{len(years)} of {len(played)} games have a release year"),
    )


def _ratings(played: list[_Played]) -> dict:
    rated = [p for p in played if p.row.personal_rating]
    if not rated:
        return _card("ratings", "no_data", "No ratings on the games played this year. Ratings are never guessed.")
    if len(rated) < MIN_RATINGS:
        return _too_little("ratings", MIN_RATINGS, len(rated), "rated games")
    histogram = [0] * 10
    for p in rated:
        histogram[min(max(p.row.personal_rating, 1), 10) - 1] += 1
    top = sorted(rated, key=lambda p: (-p.row.personal_rating, p.row.name))[:3]
    return _card(
        "ratings", _complete_status(len(rated), len(played)),
        "Your own ratings, on a 1 to 10 scale. Ratings are never guessed.",
        {"rated_count": len(rated),
         "average": round(sum(p.row.personal_rating for p in rated) / len(rated), 1),
         "histogram": histogram,
         "top": [{**_ref(p), "rating": p.row.personal_rating} for p in top]},
        _coverage(len(rated), len(played), f"{len(rated)} of {len(played)} games rated"),
    )


_TYPE_TEXT = {
    "completionist": ("The Completionist", "You like to finish what you start, all the way to 100%."),
    "finisher": ("The Finisher", "You see games through to the end."),
    "deep_diver": ("The Deep Diver", "You pick a game and live in it."),
    "explorer": ("The Explorer", "You try many games."),
    "returner": ("The Returner", "You go back to old favourites."),
    "trend_chaser": ("The Trend Chaser", "You play what just came out."),
    "regular": ("The Regular", "Your days with a sign of play are spread across most weeks."),
    "weekend_warrior": ("The Weekend Warrior", "Most of your days with a sign of play fall on weekends."),
    "sampler": ("The Sampler", "You try a lot and drop what does not click."),
    "no_clear_type": ("No clear type yet", "No single pattern stands out in the data we have."),
}
#: Thresholds a type needs; changing one changes who gets the type, so they live here, named.
EXPLORER_MIN_GAMES = 15
TREND_CHASER_SHARE = 0.40
REGULAR_MIN_WEEKS = 20
WEEKEND_WARRIOR_SHARE = 0.55
FINISHER_MIN_GAMES = 5
FINISHER_SHARE = 0.35
SAMPLER_SHARE = 0.20


def _player_type(
    played: list[_Played], year: int, comeback_count: int, completed_count: int,
    days: Counter, year_hours: Optional[dict[int, float]],
) -> dict:
    """Types come only from measurements we have. A type whose data is missing is left out, not listed as locked."""
    if not played:
        return _card("player_type", "no_data", "No games played this year yet.")

    count = len(played)
    # Finished = marked by hand, or set to Played by the app because every achievement was earned.
    # A Played status without that evidence (an unlocked row with missing achievement totals) is not
    # counted. The two counts stay apart so the reason can say which is which
    # (specs/year-wrap-up-truthful-data.md, Phase 3).
    def all_earned(p: _Played) -> bool:
        return p.row.achievement_count > 0 and p.row.achievement_unlocked >= p.row.achievement_count

    finished_by_hand = sum(1 for p in played if p.row.status == "played" and p.row.status_locked)
    finished_by_achievements = sum(
        1 for p in played if p.row.status == "played" and not p.row.status_locked and all_earned(p)
    )
    finished = finished_by_hand + finished_by_achievements
    # Dropped is only ever set by hand.
    abandoned = sum(1 for p in played if p.row.status == "abandoned" and p.row.status_locked)
    with_year = [p for p in played if p.row.release_year]
    new_games = sum(1 for p in with_year if p.row.release_year >= year)
    pct = lambda x: f"{round(x * 100)}%"  # noqa: E731

    # Hours count only when they are the year's own: lifetime hours say nothing about this year.
    # Fewer than five games with hours would make any share meaningless (one game is always 100%).
    hours = sorted((h for h in (year_hours or {}).values() if h > 0), reverse=True)
    if len(hours) < MIN_BAR_ITEMS:
        hours = []
    total_hours = sum(hours)
    top1 = hours[0] / total_hours if total_hours else 0.0
    top3 = sum(hours[:3]) / total_hours if total_hours else 0.0
    # Days with a sign of play, and the weeks they fall in.
    weekdays = [date.fromisoformat(d) for d in days]
    weeks = {d.isocalendar()[:2] for d in weekdays}
    weekend_share = sum(1 for d in weekdays if d.weekday() >= 5) / len(weekdays) if weekdays else 0.0
    enough_days = len(weekdays) >= MIN_RHYTHM_DAYS

    # Checked in this order; the first that qualifies is the type, the rest are runner-ups.
    # Finished is hand-marked or all achievements earned (the text splits the two); dropped is hand-marked only.
    checks = [
        ("completionist", completed_count >= 3, f"{completed_count} games at 100%"),
        ("finisher", finished >= FINISHER_MIN_GAMES and finished / count >= FINISHER_SHARE,
         f"{finished} games finished ({finished_by_hand} marked by you, {finished_by_achievements} with all achievements earned), "
         f"{pct(finished / count)} of games played"),
        ("deep_diver", total_hours > 0 and (top1 >= 0.20 or top3 >= 0.55),
         f"your top game took {pct(top1)} of the hours counted this year and the top three {pct(top3)}"),
        ("explorer", count >= EXPLORER_MIN_GAMES, f"{count} games played this year"),
        ("returner", comeback_count >= 2, f"{comeback_count} games back after a year away"),
        ("trend_chaser", len(with_year) >= MIN_BAR_ITEMS and new_games / max(len(with_year), 1) >= TREND_CHASER_SHARE,
         f"{new_games} of {len(with_year)} games with a release year came out this year"),
        ("regular", enough_days and len(weeks) >= REGULAR_MIN_WEEKS,
         f"{len(days)} days with a sign of play across {len(weeks)} weeks"),
        ("weekend_warrior", enough_days and weekend_share >= WEEKEND_WARRIOR_SHARE,
         f"{pct(weekend_share)} of {len(days)} days with a sign of play fell on a weekend"),
        ("sampler", abandoned / count >= SAMPLER_SHARE,
         f"you marked {abandoned} games dropped, {pct(abandoned / count)} of games played"),
    ]
    matched = [
        {"key": key, "name": _TYPE_TEXT[key][0], "description": _TYPE_TEXT[key][1], "why": why}
        for key, ok, why in checks if ok
    ]
    if not matched:
        matched = [{"key": "no_clear_type", "name": _TYPE_TEXT["no_clear_type"][0],
                    "description": _TYPE_TEXT["no_clear_type"][1],
                    "why": f"{count} {'game' if count == 1 else 'games'} played, none of the patterns reached its threshold"}]
    return _card(
        "player_type", "partial",
        "Rule-based on the counts and dates above. A type shows only when its data exists; "
        "Finished means marked by you or every achievement earned; dropped is only what you marked.",
        {"type": matched[0], "also": matched[1:3],
         "finished": {"by_hand": finished_by_hand, "by_achievements": finished_by_achievements}},
    )


# ── how a card is counted (specs/year-wrap-up-truthful-data.md, Phase 2) ──────
#: One plain line per card, shown under it and on exported images. The two hour
#: cards have a second wording for when hours are the year's own.
_HOW_COUNTED = {
    "games_played": "Games with a dated sign of play in the year (an unlock date, a stored last-played date or a Switch play day); a game on several platforms counts once.",
    "comebacks": "Games whose latest dated unlock or Switch play day before this year was at least two years earlier, and that show a sign of play this year.",
    "taste": "Genres and tags of the games played this year, each sized by how many of those games carry it.",
    "completion": "Platinum trophies and games at 100%, dated by the last unlock or the stored completion date; achievement totals are all-time.",
    "calendar": "Days with an unlock date, a stored last-played date or a Switch play day, cut at midnight in {zone}; shown from 20 such days spread over at least 6 weeks; no hours and no time of day.",
    "rhythm": "The weekdays of those days with a sign of play, cut at midnight in {zone}; no hours and no time of day.",
    "new_vs_classic": "Release year of the games played this year, from the game database.",
    "ratings": "Your own ratings of the games played this year; never guessed.",
    "player_type": "Rules over the counts on the other cards; a type shows only when its data exists.",
}
_HOURS_COUNTED = {
    "total_hours": (
        "Added up from weekly playtime checks during the year; play before a game's first check is not known.",
        "Hours for the year are not counted until weekly checks cover the whole year; all-time hours are shown for context.",
    ),
    "top_game": (
        "Ranked by the hours counted from weekly checks during the year.",
        "Ranked by all-time hours of the games played this year, until weekly checks cover the whole year.",
    ),
    "top_ten": (
        "Ranked by the hours counted from weekly checks during the year.",
        "Ranked by all-time hours of the games played this year, until weekly checks cover the whole year.",
    ),
}
#: Cards read straight from a stored value, not inferred from a date.
_MEASURED = {"taste", "new_vs_classic", "ratings"}
_FLOOR_NEEDS = {
    "comebacks": MIN_COMEBACKS, "taste": MIN_CLOUD_GAMES, "calendar": MIN_CALENDAR_DAYS,
    "rhythm": MIN_RHYTHM_DAYS, "new_vs_classic": MIN_BAR_ITEMS, "ratings": MIN_RATINGS,
}


def _floor_counts(played: list[_Played], days: Counter, comeback_count: int) -> dict[str, int]:
    """How many items each floored card has now, whether or not the card was drawn."""
    return {
        "comebacks": comeback_count,
        "taste": sum(1 for p in played if any(w.strip() for w in [*(p.row.genres or []), *(p.row.steam_tags or [])])),
        "calendar": len(days),
        "rhythm": len(days),
        "new_vs_classic": sum(1 for p in played if p.row.release_year),
        "ratings": sum(1 for p in played if p.row.personal_rating),
    }


def _annotate(card: dict, played: bool, year_hours_known: bool, have: dict[str, int], zone: str) -> dict:
    """Adds `basis` (what the numbers stand on), `floor` and `how_counted`, so a card never claims more than it has."""
    card_id = card["id"]
    if card_id in _HOURS_COUNTED:
        basis = "measured" if year_hours_known and card["status"] != "no_data" else "lifetime"
        counted = _HOURS_COUNTED[card_id][0 if basis == "measured" else 1]
    else:
        basis = "measured" if card_id in _MEASURED else "dated_evidence"
        counted = _HOW_COUNTED[card_id].format(zone=zone)
    if not played or card["status"] == "no_data":
        basis = "none"
    need = _FLOOR_NEEDS.get(card_id)
    card.update(
        basis=basis, how_counted=counted,
        floor={"need": need, "have": have[card_id]} if need is not None else None,
    )
    return card


# ── assembler ────────────────────────────────────────────────────────────────

def normalize_platforms(requested: Optional[list[str]]) -> list[str]:
    if not requested:
        return list(GROUPS)
    return [g for g in GROUPS if g in set(requested)]


def build_wrap_up(
    games: list[GameRow],
    events: list[EventRow],
    year: int,
    platforms: Optional[list[str]] = None,
    snapshots: Optional[list[SnapshotRow]] = None,
    first_weeks: Optional[dict[str, date]] = None,
    time_zone: str = tz.DEFAULT,
    changes: Optional[list[ChangeRow]] = None,
) -> dict:
    changes = changes or []
    chosen = normalize_platforms(platforms)
    if first_weeks is None:
        first_weeks = {}
        for snapshot in snapshots or []:
            first_weeks[snapshot.platform] = min(snapshot.week_start, first_weeks.get(snapshot.platform, snapshot.week_start))
    played = _select_played(games, events, year, set(chosen), snapshots)
    snapshots = snapshots or []
    _, covers_year = _tracking(first_weeks, year, set(chosen), _groups_with_minutes(played))
    year_hours = _year_growth(snapshots, year, set(chosen))[2] if covers_year else None
    zone = tz.zone_name(time_zone)
    days = _play_days(played, year, zone)
    comeback_entries = _comeback_entries(played, year)
    comebacks = _comebacks(played, year)
    completion = _completion(played, year)
    have = _floor_counts(played, days, len(comeback_entries))
    cards = {
        "total_hours": _total_hours(played, snapshots, first_weeks, year, set(chosen), changes, tz.zone_name(time_zone)),
        "games_played": _games_played(played),
        "top_game": _top_game(played, year_hours),
        "top_ten": _top_ten(played, year_hours),
        "comebacks": comebacks,
        "taste": _taste(played),
        "completion": completion,
        "calendar": _calendar(days, zone),
        "rhythm": _rhythm(days, zone),
        "new_vs_classic": _new_vs_classic(played, year),
        "ratings": _ratings(played),
        "player_type": _player_type(
            played, year,
            len(comebacks["data"].get("entries", [])),
            completion["data"]["total_games"],
            days, year_hours,
        ),
    }
    return {
        "year": year,
        "platforms": chosen,
        "has_activity": bool(played),
        "cards": [_annotate(cards[c], bool(played), year_hours is not None, have, zone) for c in CARD_ORDER],
    }


# ── database ─────────────────────────────────────────────────────────────────

def load_rows(db: Session, user: User, year: int) -> tuple[list[GameRow], list[EventRow], list[SnapshotRow], dict[str, date]]:
    """Every visible game of the user, every dated unlock or Switch play day, and the weekly snapshots, as plain rows."""
    user_games = (
        db.query(UserGame)
        .options(joinedload(UserGame.game), joinedload(UserGame.sources))
        .filter(UserGame.user_id == user.id, UserGame.hidden.isnot(True))
        .all()
    )
    games = [
        GameRow(
            game_id=ug.game_id,
            name=ug.game.name,
            steam_appid=ug.game.steam_appid,
            igdb_cover_url=ug.game.igdb_cover_url,
            genres=list(ug.game.genres or []),
            steam_tags=list(ug.game.steam_tags or []),
            release_year=ug.game.release_year,
            status=ug.status or "backlog",
            status_locked=bool(ug.status_locked),
            personal_rating=ug.personal_rating,
            completed_at=ug.completed_at,
            achievement_count=ug.achievement_count or 0,
            achievement_unlocked=ug.achievement_unlocked or 0,
            sources=[
                SourceRow(s.platform, s.playtime_minutes, s.last_played,
                          s.achievements_unlocked, s.achievements_total)
                for s in ug.sources
            ],
        )
        for ug in user_games
    ]
    visible = {ug.id: ug.game_id for ug in user_games}
    rows = (
        db.query(UserGameSource.user_game_id, UserGameSource.platform,
                 UserGameAchievement.unlocked_at, UserGameAchievement.trophy_type)
        .join(UserGameAchievement, UserGameAchievement.user_game_source_id == UserGameSource.id)
        .filter(UserGameSource.user_game_id.in_(list(visible)),
                UserGameAchievement.unlocked.is_(True),
                UserGameAchievement.unlocked_at.isnot(None))
        .all()
    ) if visible else []
    events = [EventRow(visible[ug_id], platform, when, trophy) for ug_id, platform, when, trophy in rows]
    visible_games = (
        select(UserGame.game_id)
        .where(UserGame.user_id == user.id, UserGame.hidden.isnot(True))
        .scalar_subquery()
    )
    # A Switch play day is a dated sign of play like an unlock, with no minutes.
    switch_days = (
        db.query(SwitchPlayDay.game_id, SwitchPlayDay.play_date)
        .filter(SwitchPlayDay.user_id == user.id, SwitchPlayDay.game_id.in_(visible_games))
        .all()
    )
    events += [
        EventRow(game_id, platform_ids.SWITCH, datetime.combine(day, time.min))
        for game_id, day in switch_days
    ]
    # Only the weeks that can matter: one baseline month before the year, then the year.
    snapshots = [
        SnapshotRow(r.game_id, r.platform, r.week_start, r.playtime_minutes, r.playtime_2weeks, r.last_played)
        for r in db.query(
            PlaytimeSnapshot.game_id, PlaytimeSnapshot.platform,
            PlaytimeSnapshot.week_start, PlaytimeSnapshot.playtime_minutes,
            PlaytimeSnapshot.playtime_2weeks, PlaytimeSnapshot.last_played,
        ).filter(
            PlaytimeSnapshot.user_id == user.id,
            PlaytimeSnapshot.game_id.in_(visible_games),
            PlaytimeSnapshot.week_start >= date(year - 1, 12, 1),
            PlaytimeSnapshot.week_start < date(year + 1, 1, 1),
        ).all()
    ]
    first_weeks = {
        platform: week
        for platform, week in db.query(PlaytimeSnapshot.platform, func.min(PlaytimeSnapshot.week_start))
        .filter(PlaytimeSnapshot.user_id == user.id, PlaytimeSnapshot.game_id.in_(visible_games))
        .group_by(PlaytimeSnapshot.platform)
        .all()
    }
    return games, events, snapshots, first_weeks


def load_changes(db: Session, user: User, year: int, zone: str = tz.DEFAULT) -> list[ChangeRow]:
    """The user's play-change log rows for visible games, with days cut in the owner's time zone.

    The log keeps UTC times (specs/year-wrap-up-truthful-data.md, time zone setting). Both the
    day a change was seen and the day its window began are cut in ``zone`` with the same helper,
    so a window can never look like it began after it ended. The query takes a day of margin
    each side of the year; ``_log_growth`` keeps only days inside the year.
    """
    visible_games = (
        select(UserGame.game_id)
        .where(UserGame.user_id == user.id, UserGame.hidden.isnot(True))
        .scalar_subquery()
    )
    return [
        ChangeRow(r.game_id, r.platform, tz.local_date(r.recorded_at, zone),
                  tz.local_date(r.window_start, zone), r.minutes_gained)
        for r in db.query(
            PlayChange.game_id, PlayChange.platform, PlayChange.recorded_at,
            PlayChange.window_start, PlayChange.minutes_gained,
        ).filter(
            PlayChange.user_id == user.id,
            PlayChange.game_id.in_(visible_games),
            PlayChange.observed_on >= date(year - 1, 12, 31),
            PlayChange.observed_on <= date(year + 1, 1, 1),
        ).all()
    ]
