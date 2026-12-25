"""Commands for the slow unlock-date fetch, run by `next-game data unlock-dates`
inside the backend container:

    python -m services.unlock_dates_cli start [--anytime] | pause | resume | stop | status

Output is plain lines, state words and counts only: no game names
(specs/playtime-snapshots.md, Phase 4).
"""
from __future__ import annotations

import sys

from sqlalchemy.orm import Session

from models import User
from services import unlock_backfill

USAGE = "usage: python -m services.unlock_dates_cli start [--anytime]|pause|resume|stop|status"


def _quiet_hours_line() -> str:
    return f"runs: quiet hours only ({unlock_backfill.QUIET_START:02d}:00 to {unlock_backfill.QUIET_END:02d}:00 UTC)"


def _status(db: Session, users: list[User]) -> list[str]:
    states = [unlock_backfill.get_state(db, u) for u in users]
    states = [s for s in states if s is not None]
    status = states[0].status if states else "not started"
    lines = [f"state: {status}"]
    totals = {"done": 0, "remaining": 0, "gave_up": 0}
    for user in users:
        for key, value in unlock_backfill.counts(db, user).items():
            totals[key] += value
    lines += [f"games dated: {totals['done']}", f"games waiting: {totals['remaining']}",
              f"games given up on: {totals['gave_up']}"]
    if states:
        lines.append("runs: any time of day" if states[0].anytime else _quiet_hours_line())
        if states[0].last_run_at:
            lines.append(f"last run: {states[0].last_run_at.strftime('%Y-%m-%d %H:%M')} UTC")
        if states[0].last_note:
            lines.append(f"note: {states[0].last_note}")
    return lines


def run(argv: list[str], db: Session) -> tuple[int, list[str]]:
    """Run one command for every account on this machine. Returns the exit
    code and the lines to print."""
    command = argv[0] if argv else ""
    users = db.query(User).order_by(User.id).all()
    if command == "status":
        return 0, _status(db, users)
    if command == "start":
        anytime = "--anytime" in argv[1:]
        for user in users:
            unlock_backfill.start(db, user, anytime=anytime)
        when = "at any time of day" if anytime else "in the quiet hours"
        return 0, [f"Started. It fetches a few games every ten minutes {when}."]
    if command in ("pause", "resume", "stop"):
        action = getattr(unlock_backfill, command)
        needs = {"pause": "running", "resume": "paused"}.get(command)
        states = [unlock_backfill.get_state(db, u) for u in users]
        if needs and not any(s is not None and s.status == needs for s in states):
            if command == "pause":
                return 1, ["Nothing is running, so there is nothing to pause."]
            return 1, ["It is not paused, so there is nothing to resume."]
        for user in users:
            action(db, user)
        return 0, [{"pause": "Paused. Run resume to continue where it left off.",
                    "resume": "Resumed.",
                    "stop": "Stopped. The dates already fetched are kept; start continues with the rest."}[command]]
    return 2, [USAGE]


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
