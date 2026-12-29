"""Backend lines for `next-game status`, run inside the backend container:

    python -m services.call_usage_cli status

One line per service: calls made today (UTC day) against the daily cap, and whether the service
is ok, slowed (at least 80% of the cap) or paused. Fixed words and counts only: no accounts,
tokens, gamertags or game names. See specs/platform-call-safety.md.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from typing import Optional

from config import get_settings
from services import call_policy

settings = get_settings()

USAGE = "usage: python -m services.call_usage_cli status"


def _row(row: dict) -> str:
    if row["calls_today"] is None:
        used = "count unavailable"
    else:
        used = f"{row['calls_today']} / {row['day_cap']}"
    state = row["state"]
    if state == "paused" and row["paused_until"] is not None:
        until = datetime.fromtimestamp(row["paused_until"], tz=timezone.utc).strftime("%H:%M UTC")
        state = f"paused until {until}"
    return f"  {row['service']:<12}{used:<22}{state}"


def run(argv: list[str], *, now: Optional[float] = None) -> tuple[int, list[str]]:
    if (argv[0] if argv else "") != "status":
        return 2, [USAGE]
    stamp = now if now is not None else datetime.now(timezone.utc).timestamp()
    day = datetime.fromtimestamp(stamp, tz=timezone.utc).strftime("%Y-%m-%d")
    rows = call_policy.usage(settings.redis_url, now=stamp)
    return 0, [f"Platform calls today (UTC day, {day}):", *[_row(row) for row in rows]]


if __name__ == "__main__":
    code, lines = run(sys.argv[1:])
    for line in lines:
        print(line)
    sys.exit(code)
