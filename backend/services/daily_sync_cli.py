"""Backend lines for `next-game daily-sync status`, run inside the backend container:

    python -m services.daily_sync_cli status

Fixed words and counts only: no account names, tokens or game names.
"""
from __future__ import annotations

import sys
from datetime import datetime

from services import scheduled_syncs

USAGE = "usage: python -m services.daily_sync_cli status"


def _line(platform: str, outcome: dict | None) -> str:
    if not outcome:
        return f"{platform}: no scheduled run recorded yet"
    when = datetime.fromisoformat(outcome["at"]).strftime("%Y-%m-%d %H:%M UTC")
    line = f"{platform}: last run {when}, queued {outcome.get('queued', 0)}"
    skipped = outcome.get("skipped") or {}
    if skipped:
        line += ", skipped: " + ", ".join(f"{reason} {count}" for reason, count in skipped.items())
    return line


def run(argv: list[str]) -> tuple[int, list[str]]:
    if (argv[0] if argv else "") != "status":
        return 2, [USAGE]
    return 0, [_line(platform, outcome) for platform, outcome in scheduled_syncs.last_outcomes().items()]


if __name__ == "__main__":
    code, lines = run(sys.argv[1:])
    for line in lines:
        print(line)
    sys.exit(code)
