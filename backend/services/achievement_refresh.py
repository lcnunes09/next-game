"""`next-game data achievements`: ask Steam again about ONE game (or every Steam
game with --all) and say what would change; --apply writes it.

The library sync only keeps the last numbers Steam gave it. When one game call
fails (rate limit, timeout) its old numbers stay, so a game finished since can
sit just below 100% until a later sync happens to succeed. This command repairs
one game on demand and prints both sides, so the cause can be read instead of
guessed: the numbers it had, the numbers Steam gives now, how many achievements
Steam's own list for the game holds, and any other platform copy whose totals
are added to the same game.

Run inside the backend container, by `next-game data achievements`:

    python -m services.achievement_refresh [--apply] "<game name or Steam app id>"
    python -m services.achievement_refresh --all [--apply]

Nothing is written without --apply (the host command takes a backup first).
`--recompute-all` is the older spelling of `--all` and still works.

Output is plain lines. It prints the game name, never an
account id or a key.
"""
from __future__ import annotations

import asyncio
import logging
import re
import sys
from typing import Optional

from sqlalchemy.orm import Session

import platforms
from models import Game, User, UserGame, UserGameSource
from services import completion_capture
from services.achievement_totals import earnable_subset
from services.library_rollup import recompute, upsert_source
from services.rate_limiter import Lane

logger = logging.getLogger(__name__)

USAGE = 'usage: next-game data achievements <game name or Steam app id>|--all [--apply]'


async def fetch_player_achievements(steam_id: str, appid: int) -> tuple[Optional[list[dict]], Optional[str]]:
    """Steam's list for this account, on the interactive lane (someone is
    waiting), and the reason when there is none."""
    from api.steam import FetchOutcome, _fetch_player_achievements_raw

    outcome = FetchOutcome()
    achievements = await _fetch_player_achievements_raw(
        steam_id, appid, lane=Lane.INTERACTIVE, outcome=outcome,
    )
    return achievements, outcome.reason


async def fetch_live(appid: int) -> Optional[frozenset]:
    """Names of the achievements Steam lists as live for the game (None if it
    did not answer)."""
    from api.steam import fetch_live_achievement_names

    return await fetch_live_achievement_names(appid, lane=Lane.INTERACTIVE)


async def fetch_schema(appid: int) -> Optional[dict]:
    """Steam's own list for the game (None if it did not answer)."""
    from api.steam import fetch_achievement_schema

    return await fetch_achievement_schema(appid, lane=Lane.INTERACTIVE)


#: What to tell the owner for each reason a call can fail.
FAILURE_TEXT = {
    "rate_limited": "Steam is answering with too many requests right now.",
    "no_token": "The app's own request budget for Steam is used up for the moment.",
    "transport_error": "The app could not reach Steam.",
    "http_400": "Steam says this game has no achievement stats for your account.",
    "http_403": "Steam refused it: the profile or its game details are probably private.",
    "http_401": "Steam refused it: the profile or its game details are probably private.",
    "not_success": "Steam answered but said no, which usually means the game has no stats for this account.",
    "no_list": "Steam answered but the game has no achievements for this account.",
    "unusable_response": "Steam answered with something the app cannot read.",
}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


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


def _game_total_with(user_game, steam_source, now: dict) -> tuple[int, int]:
    """The game-level (unlocked, total) once the Steam copy holds `now`: the sum
    over every copy, as library_rollup.recompute adds them up, without writing."""
    others = [s for s in user_game.sources if s.id != steam_source.id]
    return (
        now["unlocked"] + sum(s.achievements_unlocked or 0 for s in others),
        now["total"] + sum(s.achievements_total or 0 for s in others),
    )


def run(argv: list[str], db: Session, *, apply: bool = False) -> tuple[int, list[str]]:
    """Check one game against Steam. Returns the exit code and the lines to print.

    Nothing is written unless `apply` is true: a check shows what Steam says
    and what would change, and the owner decides."""
    query = " ".join(argv).strip()
    if not query:
        return 2, [USAGE]

    matches = _find(db, query)
    if not matches:
        # A game owned only on another platform is the other likely cause.
        any_name = (
            db.query(Game).join(UserGame, UserGame.game_id == Game.id)
            .filter(Game.name.ilike(f"%{_like_escape(query)}%", escape="\\")).first()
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
    try:
        appid = int(source.platform_game_id or game.steam_appid or 0)
    except ValueError:
        appid = 0
    if not steam_id or not appid:
        return 1, [f"{game.name}: the Steam account or app id is missing, so Steam cannot be asked."]

    from api.steam import _achievement_is_unlocked, summarize_achievements

    player, reason = asyncio.run(fetch_player_achievements(steam_id, appid))
    lines = [f"Game: {game.name} (Steam app id {appid})"]
    if player is None:
        lines.append("Steam did not answer for this game. " + FAILURE_TEXT.get(
            reason or "", "The reason is not known."
        ) + " Nothing was changed. Try again in a few minutes.")
        return 1, lines

    if not player:
        lines.append("Steam answered with no achievements for this account. Nothing was changed.")
        return 1, lines

    schema = asyncio.run(fetch_schema(appid))
    live = asyncio.run(fetch_live(appid))
    listed = len(player)
    player, dropped = earnable_subset(player, live)
    now = summarize_achievements(player)
    before = (source.achievements_unlocked, source.achievements_total)
    game_before = (user_game.achievement_unlocked, user_game.achievement_count)
    lines.append(f"Stored before: {_ratio(*before)} achievements")
    lines.append(f"Steam says now: {_ratio(now['unlocked'], now['total'])} achievements")
    if dropped:
        lines.append(
            f"Steam lists {listed} achievements for this game on your account, but only {now['total']} "
            f"are live and can be earned. The other {dropped} are not counted."
        )
    elif live is None:
        lines.append("Steam's list of live achievements did not answer, so every achievement on "
                     "your account's list is counted.")
    if schema is not None and len(schema) != listed:
        lines.append(
            f"Note: Steam's own list for this game has {len(schema)} achievements, but the list "
            f"for your account has {listed}."
        )

    unreadable = sum(
        1 for a in player
        if isinstance(a, dict) and a.get("achieved") not in (0, 1, True, False, "0", "1", "true", "false", None)
    )
    if unreadable:
        lines.append(f"{unreadable} achievement(s) have an unrecognised unlocked value, counted as locked.")
    for ach in player:
        if isinstance(ach, dict) and not _achievement_is_unlocked(ach):
            info = (schema or {}).get(ach.get("apiname"), {})
            name = info.get("name") or ach.get("apiname") or "unknown"
            lines.append(f"Still locked: {name}" + (" (hidden achievement)" if info.get("hidden") else ""))

    changed = before != (now["unlocked"], now["total"])
    if apply:
        source = upsert_source(
            db, user_game, platforms.STEAM, format=source.format, platform_game_id=str(appid),
            achievements_unlocked=now["unlocked"], achievements_total=now["total"],
            completion_pct=float(now["score"]),
        )
        # Always rebuild the game-level totals: they are what the app shows, and
        # they can be stale even when the source row already matches Steam.
        recompute(db, user_game)
        db.commit()
        asyncio.run(completion_capture.capture_completion_date_async(db, user_game, source, steam_id=steam_id))
        db.commit()
        from services.library_cache import library_changed

        library_changed(user.id)

        game_now = (user_game.achievement_unlocked, user_game.achievement_count)
        if changed:
            lines.append(f"Updated: {_ratio(*before)} -> {_ratio(now['unlocked'], now['total'])}.")
        elif game_before != game_now:
            lines.append("Updated: the Steam numbers already matched, but the game total was out of date and is repaired.")
        else:
            lines.append("Unchanged: the stored numbers already match Steam. If Steam's own page shows more, "
                         "Steam has not passed them on to the Web API yet.")
        lines.append(f"Game total: {_ratio(*game_before)} -> {_ratio(*game_now)}")
    elif changed:
        lines.append(f"Would change: {_ratio(*before)} -> {_ratio(now['unlocked'], now['total'])}. "
                     "Nothing was written. Run it again with --apply to write this "
                     f'(`next-game data achievements --apply "{game.name}"`).')
    elif game_before != _game_total_with(user_game, source, now):
        lines.append(
            "Would repair: the Steam numbers already match, but the game total is out of date "
            f"({_ratio(*game_before)} -> {_ratio(*_game_total_with(user_game, source, now))}). "
            "Nothing was written. Run it again with --apply to write this "
            f'(`next-game data achievements --apply "{game.name}"`).'
        )
    else:
        lines.append("Unchanged: the stored numbers already match Steam. If Steam's own page shows more, "
                     "Steam has not passed them on to the Web API yet.")

    for other in [s for s in user_game.sources if s.id != source.id and (s.achievements_total or 0) > 0]:
        lines.append(
            f"Also added to this game's total: {platforms.label(other.platform)} "
            f"{_ratio(other.achievements_unlocked, other.achievements_total)}"
        )
    return 0, lines


async def _inspect_game(steam_id: str, appid: int, lane: Lane = Lane.BACKGROUND) -> dict:
    """What Steam says now for one game, or why nothing can be said.

    `status` is "ok" (numbers in `unlocked`/`total`, plus `listed`, the length
    of the account's own list), or "failed" / "empty" / "unknown_live" when the
    stored numbers must be left alone.
    """
    from api.steam import FetchOutcome, _fetch_player_achievements_raw, fetch_live_achievement_names
    from api.steam import summarize_achievements

    outcome = FetchOutcome()
    player = await _fetch_player_achievements_raw(steam_id, appid, lane=lane, outcome=outcome)
    if player is None:
        return {"status": "failed"}
    if not player:
        return {"status": "empty"}
    live = await fetch_live_achievement_names(appid, lane=lane)
    if live is None:
        return {"status": "unknown_live"}
    kept, dropped = earnable_subset(player, live)
    summary = summarize_achievements(kept)
    return {"status": "ok", "listed": len(player), "dropped": dropped, **summary}


def _recompute_one(db, user, user_game, game, source, *, apply, inspect):
    """Check one Steam game. Returns "unasked", "unusable" or "same" (no change), or a one
    element tuple holding the report line when the game changes (and, with
    `apply`, has been written)."""
    steam_id = _steam_id(db, user)
    try:
        appid = int(source.platform_game_id or game.steam_appid or 0)
    except ValueError:
        appid = 0
    if not steam_id or not appid:
        return "unasked"
    found = asyncio.run(inspect(steam_id, appid))
    old = (source.achievements_unlocked or 0, source.achievements_total or 0)
    if found["status"] != "ok":
        return "unusable"
    new = (found["unlocked"], found["total"])
    valid = (
        found["dropped"] > 0
        and 0 < new[1] < old[1]
        and new[0] <= new[1]
        and new[0] >= old[0]
    )
    if not valid:
        return "same"
    if apply:
        upsert_source(
            db, user_game, platforms.STEAM, format=source.format, platform_game_id=str(appid),
            achievements_unlocked=new[0], achievements_total=new[1],
            completion_pct=float(found["score"]),
        )
        recompute(db, user_game)
        db.commit()
    return (f"{game.name}: {_ratio(*old)} -> {_ratio(*new)}",)


def recompute_all(db: Session, *, apply: bool, inspect=None) -> tuple[int, list[str]]:
    """Check every Steam game's stored total against Steam's live list.

    A dry run (the default) writes nothing. A game is changed only when every
    one of these holds: both Steam calls answered, the account's list is not
    empty, some achievements are really not live, the new total is smaller than
    the stored one, still covers every unlocked achievement, and unlocked did
    not go down. Anything else keeps the stored numbers. Only Steam copies are
    ever touched; other platforms' numbers are not read or written.
    """
    inspect = inspect or _inspect_game
    rows = (
        db.query(User, UserGame, Game, UserGameSource)
        .join(UserGame, UserGame.user_id == User.id)
        .join(Game, Game.id == UserGame.game_id)
        .join(UserGameSource, UserGameSource.user_game_id == UserGame.id)
        .filter(UserGameSource.platform == platforms.STEAM, UserGameSource.achievements_total > 0)
        .order_by(Game.name)
        .all()
    )
    lines: list[str] = []
    counts = {"checked": 0, "change": 0, "same": 0, "kept": 0, "errors": 0}
    changed_users: set[int] = set()
    for user, user_game, game, source in rows:
        try:
            outcome = _recompute_one(db, user, user_game, game, source, apply=apply, inspect=inspect)
        except Exception as exc:
            # One game failing must not stop the rest; earlier commits stay valid.
            db.rollback()
            logger.warning("recompute-achievements: a game failed (%s)", type(exc).__name__)
            outcome = "error"
        if isinstance(outcome, str):
            counts["checked"] += outcome != "unasked"
            counts["same" if outcome == "same" else "kept"] += 1
            counts["errors"] += outcome == "error"
            continue
        counts["checked"] += 1
        counts["change"] += 1
        lines.append(outcome[0])
        if apply:
            changed_users.add(user.id)
    if apply and changed_users:
        from services.library_cache import library_changed

        for uid in changed_users:
            library_changed(uid)

    verb = "Changed" if apply else "Would change"
    lines.append(
        f"{verb} {counts['change']} of {counts['checked']} Steam games checked. "
        f"{counts['same']} already correct, {counts['kept']} left as they are "
        "(Steam did not answer, the list was empty, or the new numbers did not look safe)."
    )
    if counts["errors"]:
        lines.append(f"{counts['errors']} game(s) hit an unexpected error and were skipped; "
                     "run the command again to retry them.")
    if not apply:
        lines.append("Nothing was written. Run `next-game data achievements --all --apply` "
                     "to write these (it takes a backup first).")
    return 0, lines


def main(argv: list[str]) -> int:
    from database import SessionLocal

    # `--recompute-all` is the name the command had before `--all`.
    args = ["--all" if a == "--recompute-all" else a for a in argv]
    apply = "--apply" in args
    rest = [a for a in args if a != "--apply"]
    every = "--all" in rest
    rest = [a for a in rest if a != "--all"]
    if (every and rest) or (not every and not rest) or any(a.startswith("--") for a in rest):
        print(USAGE)
        return 2
    db = SessionLocal()
    try:
        if every:
            code, lines = recompute_all(db, apply=apply)
        else:
            code, lines = run(rest, db, apply=apply)
    finally:
        db.close()
    for line in lines:
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
