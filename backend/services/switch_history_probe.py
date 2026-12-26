"""`next-game debug switch-history`: asks Nintendo's Parental Controls service
how far back its play history goes, and prints only statuses, counts and dates.

A diagnostic with no side effects: it only reads from Nintendo, writes nothing
to the database and stores nothing. It uses the saved Switch sign-in the same
way a sync does. Output never holds game names, console or account ids, tokens
or raw replies, so it is safe to paste back.

It asks for the daily summary (once: that endpoint takes no date, so it only
ever shows recent days), the list of months Nintendo says it has, and the
monthly summary for each of the last 14 months. See docs/platforms.md for how to read it.
"""
from __future__ import annotations

import logging
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Callable, Optional

from sqlalchemy.orm import Session

import httpx

import platforms
from models import PlatformAccount
from services import nintendo
from services.rate_limiter import RateLimitTimeout

logger = logging.getLogger(__name__)

Reply = nintendo.MoonReply

MONTH_LIST_PATH = "/v2/actions/playSummary/fetchLatestMonthlySummary"
MONTHLY_SUMMARY_PATH = "/v2/actions/playSummary/fetchMonthlySummary"
MONTHS_BACK = 14
#: Seconds between two asks, on top of the shared request budget.
PAUSE_SECONDS = 1.5

NO_ACCOUNT = "No Nintendo Switch account is linked. Link it in Settings first."
NO_CONSOLE = "Nintendo reports no paired Switch console for this account."
SIGN_IN_STOPPED = (
    "Nintendo no longer accepts the saved sign-in. Link the Switch account again "
    "in Settings, then run this again."
)
NOT_REACHED = "Nintendo could not be reached just now. Try again in a moment."
UNREADABLE_DEVICES = "Nintendo's list of consoles had a shape this check cannot read, so nothing was asked."

Fetch = Callable[[str, dict], Reply]


@dataclass
class Summary:
    days: int = 0
    games: int = 0
    minutes: int = 0
    oldest: Optional[date] = None
    newest: Optional[date] = None
    #: The oldest day on which any minutes were played.
    oldest_with_play: Optional[date] = None
    #: False when the reply lacks the keys this check reads, so an unknown
    #: shape is never reported as "empty".
    readable: bool = True


def _as_date(value) -> Optional[date]:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _minutes(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def _app_id(entry) -> Optional[str]:
    if not isinstance(entry, dict):
        return None
    meta = entry.get("meta")
    found = entry.get("applicationId") or (meta.get("applicationId") if isinstance(meta, dict) else None)
    return found if isinstance(found, str) and found else None


def summarise_daily(body) -> Summary:
    """Counts out of a daily summaries reply; an unexpected shape is marked
    unreadable."""
    days = body.get("dailySummaries") if isinstance(body, dict) else None
    summary = Summary()
    if not isinstance(days, list):
        summary.readable = False
        return summary
    apps: set[str] = set()
    for day in days:
        if not isinstance(day, dict):
            continue
        when = _as_date(day.get("date"))
        summary.days += 1
        if when:
            summary.oldest = when if summary.oldest is None else min(summary.oldest, when)
            summary.newest = when if summary.newest is None else max(summary.newest, when)
        day_minutes = 0
        for player in day.get("players") or []:
            for game in (player.get("playedGames") or []) if isinstance(player, dict) else []:
                day_minutes += _minutes(game.get("playingTime")) if isinstance(game, dict) else 0
                app_id = _app_id(game)
                if app_id:
                    apps.add(app_id)
        summary.minutes += day_minutes
        if when and day_minutes > 0:
            summary.oldest_with_play = (
                when if summary.oldest_with_play is None else min(summary.oldest_with_play, when)
            )
    summary.games = len(apps)
    return summary


def summarise_monthly(body) -> Summary:
    """Counts out of a monthly summary reply, read the way Nintendo's own app
    data is shaped: `summary.overall.dailyStats` is one entry per day with its
    `totalTime` in minutes and a `games` object keyed by game id. Only the
    totals, the number of distinct games and the oldest day played are kept."""
    inner = body.get("summary") if isinstance(body, dict) else None
    overall = inner.get("overall") if isinstance(inner, dict) else None
    stats = overall.get("dailyStats") if isinstance(overall, dict) else None
    summary = Summary()
    if not isinstance(stats, list):
        summary.readable = False
        return summary
    apps: set[str] = set()
    for day in stats:
        if not isinstance(day, dict):
            continue
        minutes = _minutes(day.get("totalTime"))
        summary.minutes += minutes
        games = day.get("games")
        if isinstance(games, dict):
            apps.update(key for key in games if isinstance(key, str))
        when = _as_date(day.get("date"))
        if when and minutes > 0:
            summary.oldest_with_play = (
                when if summary.oldest_with_play is None else min(summary.oldest_with_play, when)
            )
    summary.games = len(apps)
    return summary


def last_months(today: date, count: int) -> list[tuple[int, int]]:
    """(year, month) pairs, this month first, going back `count` months."""
    year, month = today.year, today.month
    months = []
    for _ in range(count):
        months.append((year, month))
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return months


def _status_text(reply: Reply) -> str:
    return "no answer" if reply.status is None else f"HTTP {reply.status}"


def _older(current: Optional[str], candidate: str) -> str:
    return candidate if current is None or candidate < current else current


@dataclass
class ConsoleResult:
    lines: list[str]
    #: Oldest day ('YYYY-MM-DD') with play in any reply, or None.
    found: Optional[str] = None
    #: How many 200 replies had a shape this check cannot read.
    unreadable: int = 0
    #: Oldest month Nintendo says it holds ('YYYY-MM'), or None.
    listed_oldest: Optional[str] = None
    #: How many monthly asks got a readable 200 answer (with or without play).
    months_answered: int = 0
    #: How many asks got no answer at all (held back by the call limits, or no reply).
    unanswered: int = 0


def probe_console(fetch: Fetch, today: date, *, pause: Callable[[float], None] = time.sleep) -> ConsoleResult:
    """Ask about one console: the daily summary (the endpoint takes no date, so
    it is asked once), the month list, and each recent month."""
    result = ConsoleResult(lines=[])
    asked = 0

    def ask(path: str, params: dict) -> Reply:
        nonlocal asked
        if asked:
            pause(PAUSE_SECONDS)
        asked += 1
        return fetch(path, params)

    def line_for(label: str, reply: Reply, summary: Summary, *, with_days: bool) -> str:
        if reply.status != 200:
            return f"{label}: nothing ({_status_text(reply)})"
        if not summary.readable:
            result.unreadable += 1
            return f"{label}: answered 200, unreadable (a reply this check cannot read)"
        if with_days and not summary.days and not summary.minutes:
            return f"{label}: answered 200, empty"
        if not with_days and not summary.minutes and not summary.games:
            return f"{label}: answered 200, empty"
        if with_days:
            span = f" ({summary.oldest.isoformat()} to {summary.newest.isoformat()})" if summary.oldest else ""
            return f"{label}: answered 200, {summary.days} days{span}, {summary.games} games, {summary.minutes} minutes"
        return f"{label}: answered 200, {summary.games} games, {summary.minutes} minutes"

    reply = ask(nintendo.DAILY_SUMMARIES_PATH, {})
    summary = summarise_daily(reply.body)
    result.lines.append(line_for("daily (recent days only, no date can be sent)", reply, summary, with_days=True))
    if summary.oldest_with_play:
        result.found = _older(result.found, summary.oldest_with_play.isoformat())

    listing = ask(MONTH_LIST_PATH, {})
    available = listing.body.get("available") if isinstance(listing.body, dict) else None
    if listing.status != 200:
        result.lines.append(f"month list: nothing ({_status_text(listing)})")
    elif not isinstance(available, list):
        result.unreadable += 1
        result.lines.append("month list: answered 200, unreadable (a reply this check cannot read)")
    elif not available:
        result.lines.append("month list: answered 200, 0 months")
    else:
        keys = sorted(
            f"{m['year']}-{int(m['month']):02d}" for m in available
            if isinstance(m, dict) and isinstance(m.get("year"), int) and str(m.get("month", "")).isdigit()
        )
        result.listed_oldest = keys[0] if keys else None
        result.lines.append(
            f"month list: answered 200, {len(available)} months, oldest {result.listed_oldest or 'unknown'}"
        )

    for year, month in last_months(today, MONTHS_BACK):
        reply = ask(MONTHLY_SUMMARY_PATH, {"year": year, "month": month, "containLatest": "false"})
        summary = summarise_monthly(reply.body)
        result.lines.append(line_for(f"monthly {year}-{month:02d}", reply, summary, with_days=False))
        if reply.status is None:
            result.unanswered += 1
        if reply.status == 200 and summary.readable:
            result.months_answered += 1
        if reply.status == 200 and summary.oldest_with_play:
            result.found = _older(result.found, summary.oldest_with_play.isoformat())
    return result


def conclusion(
    found: Optional[str], *, checked_back_to: str, unreadable: int = 0,
    listed_oldest: Optional[str] = None, months_answered: int = 1, unanswered: int = 0,
) -> str:
    """One of four outcomes: data found back to a date (and nothing older in
    what was asked), data found but some replies unreadable, no data at all,
    or unknown because replies could not be read."""
    listed = f" Its month list reaches back to {listed_oldest}." if listed_oldest and (
        found is None or listed_oldest < found[:7]
    ) else ""
    if months_answered == 0 and not unreadable:
        seen = f" It gave recent days back to {found}." if found else ""
        return (f"Conclusion: unknown. No monthly ask got a readable answer (refused, missing or no "
                f"reply), so this check cannot say whether older history exists.{seen}{listed}")
    if found is None and unanswered and not unreadable:
        return (f"Conclusion: unknown. {unanswered} asks got no answer (held back by the call limits or "
                f"no reply), so this check cannot say whether older history exists.{listed}")
    if found is None and unreadable:
        return (f"Conclusion: unknown. {unreadable} replies had a shape this check cannot read, "
                f"so it cannot say whether Nintendo holds history.{listed}")
    if found is None:
        return f"Conclusion: Nintendo returned no play data in the months asked (back to {checked_back_to}).{listed}"
    if unreadable or unanswered:
        gaps = f"{unreadable} replies could not be read" if unreadable else f"{unanswered} asks got no answer"
        return (f"Conclusion: Nintendo returned data back to {found}, but {gaps}, "
                f"so there may be more.{listed}")
    if found[:7] == checked_back_to:
        return (f"Conclusion: Nintendo returned data back to {found}, the oldest month asked, "
                f"so there may be more.{listed}")
    return (f"Conclusion: Nintendo returned data back to {found} and nothing older "
            f"(asked back to {checked_back_to}).{listed}")


def _sign_in_failure(exc: nintendo.NintendoAuthenticationError) -> str:
    """The sign-in is only reported as stopped when Nintendo refused it; a
    dropped connection says so instead."""
    cause = exc.__cause__
    if isinstance(cause, httpx.HTTPStatusError) and cause.response.status_code in (400, 401, 403):
        return SIGN_IN_STOPPED
    return NOT_REACHED


def run(db: Session, *, today: Optional[date] = None, pause: Callable[[float], None] = time.sleep):
    """Probe every linked Switch account on this machine. Returns the exit code
    and the lines to print. Reads the saved sign-in; writes nothing."""
    today = today or datetime.now(timezone.utc).date()
    tokens = [
        a.oauth_token
        for a in db.query(PlatformAccount)
        .filter(PlatformAccount.platform == platforms.SWITCH, PlatformAccount.oauth_token.isnot(None))
        .order_by(PlatformAccount.id)
        .all()
    ]
    if not tokens:
        return 1, [NO_ACCOUNT]
    lines: list[str] = []
    found: Optional[str] = None
    listed_oldest: Optional[str] = None
    unreadable = 0
    unanswered = 0
    months_answered = 0
    consoles = 0
    for session_token in tokens:
        try:
            token = nintendo.mint_moon_token(session_token)
        except nintendo.NintendoAuthenticationError as exc:
            return 1, [_sign_in_failure(exc)]
        except (RateLimitTimeout, nintendo.NintendoRequestRejectedError):
            return 1, [NOT_REACHED]
        owned = nintendo.probe_get(token, nintendo.OWNED_DEVICES_PATH, {})
        if owned.status is None:
            return 1, [NOT_REACHED]
        if owned.status != 200:
            return 1, [f"Nintendo answered the list of consoles with HTTP {owned.status}, so nothing was asked."]
        devices = owned.body.get("ownedDevices") if isinstance(owned.body, dict) else None
        if not isinstance(devices, list):
            return 1, [UNREADABLE_DEVICES]
        for device_id in [d["deviceId"] for d in devices if isinstance(d, dict) and d.get("deviceId")]:
            consoles += 1
            lines.append(f"console {consoles}:")

            def fetch(path: str, params: dict, _device=device_id, _token=token) -> Reply:
                return nintendo.probe_get(_token, path, {"deviceId": _device, **params})

            result = probe_console(fetch, today, pause=pause)
            lines += [f"  {line}" for line in result.lines]
            unreadable += result.unreadable
            months_answered += result.months_answered
            unanswered += result.unanswered
            if result.found:
                found = _older(found, result.found)
            if result.listed_oldest:
                listed_oldest = _older(listed_oldest, result.listed_oldest)
    if not consoles:
        return 1, [NO_CONSOLE]
    months = last_months(today, MONTHS_BACK)
    lines.append(conclusion(
        found, checked_back_to=f"{months[-1][0]}-{months[-1][1]:02d}",
        unreadable=unreadable, listed_oldest=listed_oldest, months_answered=months_answered,
        unanswered=unanswered,
    ))
    return 0, lines


def main(argv: list[str]) -> int:
    from database import SessionLocal

    db = SessionLocal()
    try:
        code, lines = run(db)
    finally:
        db.close()
    for line in lines:
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
