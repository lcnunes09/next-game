"""`next-game data enrichment status|retry`: games whose details never finish loading.

    python -m services.enrichment_cli status
    python -m services.enrichment_cli retry "<part of a name, or the number status shows>"
    python -m services.enrichment_cli retry --all

`status` lists games whose IGDB or HowLongToBeat lookup keeps failing, was given
up on, or found no IGDB match for a game you own (counts first, then one line per
game). `retry` starts one game over and asks both sites right now, printing what
each said. `retry --all` resets every gave-up game so the hourly enrichment job
picks them back up automatically (no_match rows are left alone). Game names are
printed (it is your own terminal); errors are shown as their class name only,
never a message, address or key.
"""
from __future__ import annotations

import asyncio
import sys

from sqlalchemy.orm import Session

from models import Game
from services import enrichment_state as es
from services.rate_limiter import Lane, RateLimitTimeout

USAGE = 'usage: next-game data enrichment status | next-game data enrichment retry "<game name or number>"|--all'
_LABEL = {"retrying": "retrying", "gave_up": "gave up", "no_match": "no match"}


def _like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _status(db: Session) -> tuple[int, list[str]]:
    rows = es.stuck_games(db)
    if not rows:
        return 0, ["No game is stuck: every lookup either answered or is not failing."]
    counts = {key: sum(1 for r in rows if r["state"] == key) for key in _LABEL}
    lines = [", ".join(f"{counts[key]} {_LABEL[key]}" for key in _LABEL if counts[key])]
    for r in rows:
        detail = _LABEL[r["state"]]
        if r["last_error"]:
            detail += f", last error {r['last_error']}"
        tries = r["igdb_attempts"] + r["hltb_attempts"]
        if tries:
            detail += f", {tries} failed {'try' if tries == 1 else 'tries'}"
        if r["next_attempt_at"]:
            detail += f", next try after {r['next_attempt_at']:%Y-%m-%d %H:%M} UTC"
        lines.append(f"  {r['id']}  {r['name']}: {detail}")
    lines.append("Start one over with: next-game data enrichment retry <name or number>")
    return 0, lines


def _find(db: Session, query: str) -> list[Game]:
    if query.isdigit():
        game = db.query(Game).filter(Game.id == int(query)).first()
        return [game] if game else []
    matches = db.query(Game).filter(Game.name.ilike(f"%{_like_escape(query)}%", escape="\\")).order_by(Game.name).all()
    exact = [g for g in matches if g.name.lower() == query.lower()]
    return exact or matches


def _lookup_now(db: Session, game: Game) -> list[str]:
    """Ask IGDB and HowLongToBeat now (the interactive lane: someone is waiting)
    and say what each answered. A real failure is counted like any other."""
    from api.hltb import enrich_game_hltb
    from api.igdb import enrich_game

    lines = []
    for label, source, call in (
        ("IGDB", "igdb", lambda: enrich_game(game, db, lane=Lane.INTERACTIVE, timeout=20.0)),
        ("HowLongToBeat", "hltb", lambda: enrich_game_hltb(game, db, lane=Lane.INTERACTIVE, timeout=20.0)),
    ):
        try:
            found = asyncio.run(call())
            lines.append(f"{label}: " + ("found data" if found else "no match found (this is an answer, not an error)"))
        except RateLimitTimeout:
            lines.append(f"{label}: busy (the request budget is used up for now); try again in a few minutes")
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            outcome = es.record_failure(db, game, source, exc)
            lines.append(f"{label}: failed ({type(exc).__name__})" + ("; gave up" if outcome == "gave_up" else ""))
    return lines


def _clear_cooldown(game_id: int) -> None:
    try:
        from api.catalog import _ENRICH_COOLDOWN_KEY
        from config import get_settings
        from services.redis_client import safe_redis_from_url

        client = safe_redis_from_url(get_settings().redis_url)
        if client is not None:
            client.delete(_ENRICH_COOLDOWN_KEY.format(game_id=game_id))
    except Exception:  # noqa: BLE001
        pass  # the cooldown is 30 seconds long; not worth failing the command


def _retry_all(db: Session) -> tuple[int, list[str]]:
    gave_up_ids = [r["id"] for r in es.stuck_games(db) if r["state"] == "gave_up"]
    if not gave_up_ids:
        return 0, ["No gave-up games to retry."]
    games = db.query(Game).filter(Game.id.in_(gave_up_ids)).all()
    for game in games:
        es.retry_now(db, game, force=True)
        _clear_cooldown(game.id)
    noun = "game" if len(games) == 1 else "games"
    return 0, [f"Reset {len(games)} gave-up {noun}. The hourly enrichment job will retry them automatically."]


def _retry(db: Session, query: str) -> tuple[int, list[str]]:
    games = _find(db, query)
    if not games:
        return 1, [f"No game found for {query!r}. Run `next-game data enrichment status` for the list."]
    if len(games) > 1:
        shown = games[:10]
        lines = [f"More than one game matches {query!r}; use its number or more of its name:"]
        lines += [f"  {g.id}  {g.name}" for g in shown]
        if len(games) > len(shown):
            lines.append(f"  ... and {len(games) - len(shown)} more")
        return 2, lines
    game = games[0]
    name, game_id = game.name, game.id
    es.retry_now(db, game, force=True)
    _clear_cooldown(game_id)
    return 0, [f"Started {name} over."] + _lookup_now(db, game)


def run(argv: list[str], db: Session) -> tuple[int, list[str]]:
    if argv[:1] == ["status"] and len(argv) == 1:
        return _status(db)
    if argv[:1] == ["retry"]:
        if len(argv) != 2 or not argv[1].strip():
            return 2, [USAGE]
        target = argv[1].strip()
        if target == "--all":
            return _retry_all(db)
        return _retry(db, target)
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
