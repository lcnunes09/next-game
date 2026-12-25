"""Commands for the weekly playtime history, run by `next-game playtime-history`
inside the backend container:

    python -m services.playtime_history_cli status | delete --yes

Output is plain lines and counts only: no game names (specs/playtime-snapshots.md,
Phase 2). Delete also clears the play-change log (specs/year-wrap-up-truthful-data.md).
"""
from __future__ import annotations

import sys

from sqlalchemy.orm import Session

from models import User
from services import play_changes, playtime_snapshots, switch_play_days

USAGE = "usage: python -m services.playtime_history_cli status|delete --yes"


def run(argv: list[str], db: Session) -> tuple[int, list[str]]:
    """Run one command for every account on this machine. Returns the exit
    code and the lines to print."""
    command = argv[0] if argv else ""
    users = db.query(User).order_by(User.id).all()
    if command == "status":
        counts = [playtime_snapshots.snapshot_counts(db, user) for user in users]
        rows = sum(c["rows"] for c in counts)
        days = sum(switch_play_days.counts(db, user)["days"] for user in users)
        extra = [f"switch play days: {days}"] if days else []
        changes = sum(play_changes.counts(db, user)["rows"] for user in users)
        extra += [f"play changes: {changes}"] if changes else []
        if rows == 0:
            return 0, ["rows: 0", "weeks recorded: 0", *extra]
        firsts = [c["first_week"] for c in counts if c["first_week"]]
        lasts = [c["last_week"] for c in counts if c["last_week"]]
        weeks = {w for user in users for w in playtime_snapshots.recorded_weeks(db, user)}
        return 0, [f"rows: {rows}", f"weeks recorded: {len(weeks)}",
                   f"first week: {min(firsts).isoformat()}", f"latest week: {max(lasts).isoformat()}", *extra]
    if command == "delete":
        if "--yes" not in argv[1:]:
            return 2, ["This deletes the whole weekly playtime history, the Switch play days and the play changes. Run again with --yes to confirm."]
        removed = sum(
            playtime_snapshots.delete_all(db, user) + switch_play_days.delete_all(db, user)
            + play_changes.delete_all(db, user)
            for user in users
        )
        db.commit()
        return 0, [f"deleted rows: {removed}"]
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
