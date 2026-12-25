"""Read-only coverage report for the year wrap-up, run by
`next-game data wrap-up-coverage` inside the backend container:

    python -m services.wrap_up_coverage_cli [year]

One line per card: what its numbers stand on, its status, how many games or
days sit behind it and its sample floor (specs/year-wrap-up-truthful-data.md,
Phase 2). Counts only: no game names, ids or account details. Nothing is written.
"""
from __future__ import annotations

import sys
from datetime import date

from sqlalchemy.orm import Session

from models import User
from services import time_zone, wrap_up

USAGE = "usage: python -m services.wrap_up_coverage_cli [year]"
_MIN_YEAR = 2000


def _card_line(card: dict) -> str:
    parts = [card["basis"], card["status"]]
    coverage = card.get("coverage")
    if coverage and coverage["unit"] == "games":
        parts.append(f"{coverage['covered']} of {coverage['total']} games")
    elif coverage:
        parts.append(f"{coverage['count']} days")
    floor = card.get("floor")
    if floor:
        parts.append(f"floor {floor['need']} (have {floor['have']})")
    return f"{card['id']}: " + ", ".join(parts)


def run(argv: list[str], db: Session) -> tuple[int, list[str]]:
    """Returns the exit code and the lines to print, for every account on this machine."""
    this_year = date.today().year
    if len(argv) > 1:
        return 2, [USAGE]
    year = this_year
    if argv:
        if not argv[0].isdigit() or not _MIN_YEAR <= int(argv[0]) <= this_year:
            return 2, [USAGE]
        year = int(argv[0])
    users = db.query(User).order_by(User.id).all()
    if not users:
        return 0, ["No account yet."]
    lines: list[str] = []
    for position, user in enumerate(users, start=1):
        games, events, snapshots, first_weeks = wrap_up.load_rows(db, user, year)
        result = wrap_up.build_wrap_up(games, events, year, None, snapshots, first_weeks, time_zone.zone_name(user.time_zone))
        lines.append(f"Year wrap-up coverage for {year} (counts only)" + (f", account {position}" if len(users) > 1 else ""))
        lines += [_card_line(card) for card in result["cards"]]
    return 0, lines


def main(argv: list[str]) -> int:
    from database import SessionLocal

    db = SessionLocal()
    try:
        code, lines = run(argv, db)
    finally:
        db.close()
    for line in lines:
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
