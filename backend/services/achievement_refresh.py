"""`next-game refresh-achievements`: ask Steam again about ONE game and say
what changed.

The library sync only keeps the last numbers Steam gave it. When one game call
fails (rate limit, timeout) its old numbers stay, so a game finished since can
sit just below 100% until a later sync happens to succeed. This command repairs
one game on demand and prints both sides, so the cause can be read instead of
guessed: the numbers it had, the numbers Steam gives now, how many achievements
Steam's own list for the game holds, and any other platform copy whose totals
are added to the same game.

Run inside the backend container, by `next-game refresh-achievements`:

    python -m services.achievement_refresh "<game name or Steam app id>"

Output is plain lines. It prints the game name the owner typed, never an
account id or a key.
"""
from __future__ import annotations

import asyncio
import re
import sys
from typing import Optional

from sqlalchemy.orm import Session

import platforms
from models import Game, User, UserGame, UserGameSource
from services.library_rollup import recompute, upsert_source
from services.rate_limiter import Lane

USAGE = 'usage: next-game refresh-achievements "<game name or Steam app id>"'


async def fetch_player_achievements(steam_id: str, appid: int) -> Optional[list[dict]]:
    """Steam's list for this account, on the interactive lane: someone is waiting."""
    from api.steam import _fetch_player_achievements_raw

    return await _fetch_player_achievements_raw(steam_id, appid, lane=Lane.INTERACTIVE)


async def fetch_schema_total(appid: int) -> Optional[int]:
    """How many achievements Steam's own list for the game holds (None if unknown)."""
    from api.steam import fetch_achievement_schema

    schema = await fetch_achievement_schema(appid, lane=Lane.INTERACTIVE)
    return None if schema is None else len(schema)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _find(db: Session, query: str) -> list[tuple[User, UserGame, Game, UserGameSource]]:
    """Library entries with a Steam copy matching an app id, or a name (exact
    match first, else every name that contains the words)."""
    rows = (
        db.query(User, UserGame, Game, UserGameSource)
        .join(UserGame, UserGame.user_id == User.id)
        .join(Game, Game.id == UserGame.game_id)
        .join(UserGameSource, UserGameSource.user_game_id == UserGame.id)
        .filter(UserGameSource.platform == platforms.STEAM)
        .order_by(Game.name)
        .all()
    )
    wanted = _norm(query)
    if wanted.isdigit():
        return [r for r in rows if str(r[2].steam_appid) == wanted or r[3].platform_game_id == wanted]
    exact = [r for r in rows if _norm(r[2].name) == wanted]
    return exact or [r for r in rows if wanted in _norm(r[2].name)]


def _steam_id(db: Session, user: User) -> Optional[str]:
    from services.completion_capture import _steam_id_for

    return _steam_id_for(db, user.id)


def _ratio(unlocked: Optional[int], total: Optional[int]) -> str:
    return f"{unlocked or 0} of {total or 0}"


def run(argv: list[str], db: Session) -> tuple[int, list[str]]:
    """Refresh one game. Returns the exit code and the lines to print."""
    query = " ".join(argv).strip()
    if not query:
        return 2, [USAGE]

    matches = _find(db, query)
    if not matches:
        # A game owned only on another platform is the other likely cause.
        any_name = (
            db.query(Game).join(UserGame, UserGame.game_id == Game.id)
            .filter(Game.name.ilike(f"%{query}%")).first()
        )
        if any_name is not None:
            return 1, [f"{any_name.name} has no Steam copy in the library, so there is nothing to ask Steam about."]
        return 1, [f'No game in the library matches "{query}". Try part of its name, or its Steam app id.']
    if len(matches) > 1:
        names = sorted({f"{g.name} (Steam app id {g.steam_appid})" for _, _, g, _ in matches})
        return 1, ["More than one game matches. Run it again with the app id or the full name:"] + [
            f"  {n}" for n in names
        ]

    user, user_game, game, source = matches[0]
    steam_id = _steam_id(db, user)
    appid = int(source.platform_game_id or game.steam_appid or 0)
    if not steam_id or not appid:
        return 1, [f"{game.name}: the Steam account or app id is missing, so Steam cannot be asked."]

    from api.steam import summarize_achievements

    player = asyncio.run(fetch_player_achievements(steam_id, appid))
    lines = [f"Game: {game.name} (Steam app id {appid})"]
    if player is None:
        lines.append(
            "Steam did not answer for this game (rate limit, a private profile or game details, "
            "or no achievements). Nothing was changed. Try again in a few minutes."
        )
        return 1, lines

    schema_total = asyncio.run(fetch_schema_total(appid))
    now = summarize_achievements(player)
    before = (source.achievements_unlocked, source.achievements_total)
    lines.append(f"Stored before: {_ratio(*before)} achievements")
    lines.append(f"Steam says now: {_ratio(now['unlocked'], now['total'])} achievements")
    if schema_total is not None and schema_total != now["total"]:
        lines.append(
            f"Note: Steam's own list for this game has {schema_total} achievements, but the list "
            f"for your account has {now['total']}. The app can only count what the account list holds."
        )

    changed = before != (now["unlocked"], now["total"])
    if changed:
        upsert_source(
            db, user_game, platforms.STEAM, format=source.format, platform_game_id=str(appid),
            achievements_unlocked=now["unlocked"], achievements_total=now["total"],
            completion_pct=float(now["score"]),
        )
        recompute(db, user_game)
        db.commit()
        from services.library_cache import library_changed

        library_changed(user.id)
        lines.append(f"Updated: {_ratio(*before)} -> {_ratio(now['unlocked'], now['total'])}.")
    else:
        lines.append("Unchanged: the stored numbers already match Steam. If Steam's app shows more, "
                     "Steam itself has not passed them on yet.")

    others = [s for s in user_game.sources if s.id != source.id and (s.achievements_total or 0) > 0]
    for other in others:
        lines.append(
            f"Also added to this game's total: {platforms.label(other.platform)} {_ratio(other.achievements_unlocked, other.achievements_total)}"
        )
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
