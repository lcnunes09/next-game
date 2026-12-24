"""`next-game switch-history-probe`: asks Nintendo's Parental Controls service
how far back its play history goes, and prints only statuses, counts and dates.

A diagnostic with no side effects: it only reads from Nintendo, writes nothing
to the database and stores nothing. It uses the saved Switch sign-in the same
way a sync does. Output never holds game names, console or account ids, tokens
or raw replies, so it is safe to paste back.

It asks for the daily summary (once as the sync does, then with a date a few
weeks back), the list of months Nintendo says it has, and the monthly summary
for each of the last 14 months. See docs/platforms.md for how to read it.
"""
from __future__ import annotations

import logging
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Callable, Optional

from sqlalchemy.orm import Session

import platforms
from models import PlatformAccount
from services import nintendo
from services.rate_limiter import RateLimitTimeout

logger = logging.getLogger(__name__)

Reply = nintendo.MoonReply

MONTH_LIST_PATH = "/v2/actions/playSummary/fetchLatestMonthlySummary"
MONTHLY_SUMMARY_PATH = "/v2/actions/playSummary/fetchMonthlySummary"
MONTHLY = MONTHLY_SUMMARY_PATH  # short name used in the module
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


def _walk_app_ids(node, found: set[str]) -> None:
    """Every game id anywhere under `node`; only the count is ever kept."""
    if isinstance(node, dict):
        app_id = _app_id(node)
        if app_id:
            found.add(app_id)
        for value in node.values():
            _walk_app_ids(value, found)
    elif isinstance(node, list):
        for value in node:
            _walk_app_ids(value, found)


def summarise_daily(body) -> Summary:
    """Counts out of a daily summaries reply; anything unexpected counts as nothing."""
    days = body.get("dailySummaries") if isinstance(body, dict) else None
    summary = Summary()
    if not isinstance(days, list):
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
    """Counts out of a monthly summary reply. The total is the reply's own, or
    the sum of its players' totals when it gives none."""
    inner = body.get("summary") if isinstance(body, dict) else None
    summary = Summary()
    if not isinstance(inner, dict):
        return summary
    apps: set[str] = set()
    _walk_app_ids(inner, apps)
    summary.games = len(apps)
    total = _minutes(inner.get("playingTime"))
    if not total:
        for player in inner.get("players") or []:
            inside = player.get("summary") if isinstance(player, dict) else None
            total += _minutes(inside.get("playingTime")) if isinstance(inside, dict) else 0
    summary.minutes = total
    return summary


def daily_dates(today: date) -> list[date]:
    """Today, then one, two and four weeks back."""
    return [today - timedelta(weeks=w) for w in (0, 1, 2, 4)]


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


def _signature(summary: Summary) -> tuple:
    return (summary.days, summary.oldest, summary.newest, summary.minutes, summary.games)


def _daily_line(label: str, reply: Reply, summary: Summary) -> str:
    if reply.status != 200:
        return f"{label}: nothing ({_status_text(reply)})"
    if not summary.days and not summary.minutes:
        return f"{label}: answered 200, empty"
    span = f" ({summary.oldest.isoformat()} to {summary.newest.isoformat()})" if summary.oldest else ""
    return (f"{label}: answered 200, {summary.days} days{span}, "
            f"{summary.games} games, {summary.minutes} minutes")


def _older(current: Optional[str], candidate: str) -> str:
    return candidate if current is None or candidate < current else current


def probe_console(fetch: Fetch, today: date, *, pause: Callable[[float], None] = time.sleep):
    """Ask about one console. Returns (lines to print, oldest date with play as
    'YYYY-MM-DD' or 'YYYY-MM', or None)."""
    lines: list[str] = []
    found: Optional[str] = None
    asked = 0

    def ask(path: str, params: dict) -> Reply:
        nonlocal asked
        if asked:
            pause(PAUSE_SECONDS)
        asked += 1
        return fetch(path, params)

    baseline_reply = ask(nintendo.DAILY_SUMMARIES_PATH, {})
    baseline = summarise_daily(baseline_reply.body)
    lines.append(_daily_line("daily, no date", baseline_reply, baseline))
    if baseline.oldest_with_play:
        found = _older(found, baseline.oldest_with_play.isoformat())

    dated: list[tuple[Reply, Summary]] = []
    for when in daily_dates(today):
        reply = ask(nintendo.DAILY_SUMMARIES_PATH, {"date": when.isoformat()})
        summary = summarise_daily(reply.body)
        dated.append((reply, summary))
        lines.append(_daily_line(f"daily asked {when.isoformat()}", reply, summary))
        if summary.oldest_with_play:
            found = _older(found, summary.oldest_with_play.isoformat())
    if baseline_reply.status == 200 and all(
        r.status == 200 and _signature(s) == _signature(baseline) for r, s in dated
    ):
        lines.append("note: Nintendo ignored the date in the daily request; it only gives its usual recent days.")

    listing = ask(MONTH_LIST_PATH, {})
    available = listing.body.get("available") if isinstance(listing.body, dict) else None
    if listing.status != 200:
        lines.append(f"month list: nothing ({_status_text(listing)})")
    elif not isinstance(available, list) or not available:
        lines.append("month list: answered 200, 0 months")
    else:
        keys = sorted(
            f"{m['year']}-{int(m['month']):02d}" for m in available
            if isinstance(m, dict) and isinstance(m.get("year"), int) and str(m.get("month", "")).isdigit()
        )
        lines.append(f"month list: answered 200, {len(available)} months, oldest {keys[0] if keys else 'unknown'}")

    for year, month in last_months(today, MONTHS_BACK):
        label = f"monthly {year}-{month:02d}"
        reply = ask(MONTHLY_SUMMARY_PATH, {"year": year, "month": month, "containLatest": "false"})
        summary = summarise_monthly(reply.body)
        if reply.status != 200:
            lines.append(f"{label}: nothing ({_status_text(reply)})")
        elif not summary.minutes and not summary.games:
            lines.append(f"{label}: answered 200, empty")
        else:
            lines.append(f"{label}: answered 200, {summary.games} games, {summary.minutes} minutes")
            if summary.minutes:
                found = _older(found, f"{year}-{month:02d}")
    return lines, found


def conclusion(found: Optional[str], *, checked_back_to: str) -> str:
    if found is None:
        return f"Conclusion: Nintendo returned no play data for any date asked (back to {checked_back_to})."
    return (f"Conclusion: Nintendo returned data back to {found} and nothing before it "
            f"(asked back to {checked_back_to}).")


def run(db: Session, *, today: Optional[date] = None, pause: Callable[[float], None] = time.sleep):
    """Probe every linked Switch account on this machine. Returns the exit code
    and the lines to print. Reads the saved sign-in; writes nothing."""
    today = today or datetime.utcnow().date()
    accounts = (
        db.query(PlatformAccount)
        .filter(PlatformAccount.platform == platforms.SWITCH, PlatformAccount.oauth_token.isnot(None))
        .order_by(PlatformAccount.id)
        .all()
    )
    if not accounts:
        return 1, [NO_ACCOUNT]
    tokens = [a.oauth_token for a in accounts]
    lines: list[str] = []
    found: Optional[str] = None
    consoles = 0
    for session_token in tokens:
        try:
            token = nintendo.mint_moon_token(session_token)
            owned = nintendo.probe_get(token, nintendo.OWNED_DEVICES_PATH, {})
        except nintendo.NintendoAuthenticationError:
            return 1, [SIGN_IN_STOPPED]
        except RateLimitTimeout:
            return 1, [NOT_REACHED]
        if owned.status is None:
            return 1, [NOT_REACHED]
        devices = owned.body.get("ownedDevices") if isinstance(owned.body, dict) else None
        ids = [d["deviceId"] for d in devices or [] if isinstance(d, dict) and d.get("deviceId")]
        for device_id in ids:
            consoles += 1
            lines.append(f"console {consoles}:")

            def fetch(path: str, params: dict, _device=device_id, _token=token) -> Reply:
                return nintendo.probe_get(_token, path, {"deviceId": _device, **params})

            console_lines, console_found = probe_console(fetch, today, pause=pause)
            lines += [f"  {line}" for line in console_lines]
            if console_found:
                found = _older(found, console_found)
    if not consoles:
        return 1, [NO_CONSOLE]
    months = last_months(today, MONTHS_BACK)
    lines.append(conclusion(found, checked_back_to=f"{months[-1][0]}-{months[-1][1]:02d}"))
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
