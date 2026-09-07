"""
Grounding for the AI chat: the facts an answer may cite, computed from the
user's own library BEFORE the model is asked anything. The model is a
paraphraser of these facts, never a source of them — the same shape as
services/mood_search.py (deterministic selection first, LLM second,
validation last), applied to library questions instead of mood picks.

Everything here is computed from one in-memory snapshot of the user's
UserGame rows rather than from GET /stats: that endpoint returns a plain
dict on a cache hit and a LibraryStats model on a miss, carries only the
top-5-played, and later selectors (title lookup, genre x status filters)
need the full row set anyway. Genre matching is done in Python because
Game.genres is a Postgres ARRAY patched to JSON under the SQLite test
suite, so a SQL-side filter would not be testable.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy.orm import Session, joinedload

from models import User, UserGame, UserWishlist

#: Every list in the fact sheet is a partial example, never the population,
#: so the sheet stays a few hundred tokens regardless of library size. The
#: totals above the lists are the real counts — the sheet never writes a
#: list's own length as a digit, so a model that counts list items produces
#: a number the validator cannot find among the facts.
LIST_CAP = 5

#: A question is about this player's own data when it carries one of these
#: cues. The strict number validator applies only then — a general gaming
#: question ("what makes From Software games special?") keeps its
#: unvalidated answer so a correct general-knowledge figure isn't censored.
_PERSONAL_CUES = re.compile(
    r"\b(my|mine|i own|i have|i've|i played|i'm playing|do i|did i|have i|am i|"
    r"backlog|library|wishlist|owned)\b",
    re.IGNORECASE,
)

#: Pulls every numeral out of rendered text, by kind — the exact numbers the
#: model was given are the only ones it may state back, and a number is
#: only "known" for the kind it was given as: a game rated 10/10 does not
#: make "you own 10 games" a true sentence.
_NUMERAL_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_HOURS_TOKEN_RE = re.compile(r"(\d[\d,]*(?:\.\d+)?)h\b")
_RATING_TOKEN_RE = re.compile(r"(\d{1,2}(?:\.\d+)?)/10\b")
_ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")


@dataclass
class GroundingContext:
    facts_text: str
    known_counts: set[float] = field(default_factory=set)
    known_hours: set[float] = field(default_factory=set)
    known_ratings: set[float] = field(default_factory=set)
    injected_names: list[str] = field(default_factory=list)
    direct_answers: list[str] = field(default_factory=list)
    selectors_fired: list[str] = field(default_factory=list)
    is_personal: bool = False


def is_personal_data_question(message: str) -> bool:
    return bool(_PERSONAL_CUES.search(message or ""))


def load_library_snapshot(user: User, db: Session) -> list[UserGame]:
    """Every UserGame row for the user, hidden included — the same
    population GET /stats counts, so "Games owned" here equals the Total
    Games figure the Library page shows."""
    return (
        db.query(UserGame)
        .options(joinedload(UserGame.game), joinedload(UserGame.sources))
        .filter(UserGame.user_id == user.id)
        .all()
    )


def load_wishlist_names(user: User, db: Session) -> dict[int, str]:
    rows = (
        db.query(UserWishlist)
        .options(joinedload(UserWishlist.game))
        .filter(UserWishlist.user_id == user.id)
        .all()
    )
    return {w.game_id: w.game.name for w in rows if w.game is not None}


def hours(minutes: Optional[int]) -> float:
    # Same arithmetic as GET /stats' total_playtime_hours — the chat and the
    # Stats page must never disagree on a number.
    return round((minutes or 0) / 60, 1)


def _fmt_hours(minutes: Optional[int]) -> str:
    return f"{hours(minutes)}h"


def _fmt_date(dt) -> str:
    return dt.date().isoformat() if dt is not None else "unknown"


def game_fact_lines(ug: UserGame) -> str:
    """One owned game's real facts, for a per-game card in the sheet."""
    game = ug.game
    parts = [
        f"{game.name} — owned: yes",
        f"status: {ug.status}",
        f"played: {_fmt_hours(ug.playtime_minutes)}",
        f"rating: {ug.personal_rating}/10" if ug.personal_rating is not None else "rating: not rated",
        f"last played: {_fmt_date(ug.last_played)}",
    ]
    platforms = ug.platforms
    if platforms:
        parts.append(f"owned on: {', '.join(platforms)}")
    if ug.is_favorite:
        parts.append("favorite: yes")
    return "; ".join(parts)


def render_fact_sheet(rows: list[UserGame], wishlist: dict[int, str]) -> tuple[str, list[str]]:
    """The always-on block: totals first, as digits, then short example
    lists. Returns (text, names written into it)."""
    rows = [ug for ug in rows if ug.game is not None]
    status_counts = {s: 0 for s in ("playing", "played", "backlog", "paused", "abandoned")}
    for ug in rows:
        if ug.status in status_counts:
            status_counts[ug.status] += 1
    total_minutes = sum(ug.playtime_minutes or 0 for ug in rows)
    rated = [ug for ug in rows if ug.personal_rating is not None]

    names: list[str] = []
    lines = [
        "Player library facts (computed from real data — use these, do not estimate):",
        f"Games owned: {len(rows)}",
        f"Total hours played: {_fmt_hours(total_minutes)}",
        "Status counts: " + ", ".join(f"{s} {n}" for s, n in status_counts.items()),
        f"Games rated: {len(rated)}",
        f"Wishlist games: {len(wishlist)}",
    ]

    most_played = sorted(
        (ug for ug in rows if (ug.playtime_minutes or 0) > 0),
        key=lambda ug: ug.playtime_minutes or 0,
        reverse=True,
    )[:LIST_CAP]
    if most_played:
        lines.append("Most played, highest first:")
        for ug in most_played:
            lines.append(f"- {ug.game.name}: {_fmt_hours(ug.playtime_minutes)} ({ug.status})")
            names.append(ug.game.name)

    top_rated = sorted(
        rated, key=lambda ug: (ug.personal_rating, ug.playtime_minutes or 0), reverse=True,
    )[:LIST_CAP]
    if top_rated:
        lines.append("Highest rated, highest first:")
        for ug in top_rated:
            lines.append(f"- {ug.game.name}: {ug.personal_rating}/10 ({ug.status})")
            names.append(ug.game.name)

    recent = sorted(
        (ug for ug in rows if ug.last_played is not None),
        key=lambda ug: ug.last_played,
        reverse=True,
    )[:LIST_CAP]
    if recent:
        lines.append("Most recently played, most recent first:")
        for ug in recent:
            lines.append(
                f"- {ug.game.name}: last played {_fmt_date(ug.last_played)}, "
                f"{_fmt_hours(ug.playtime_minutes)} total ({ug.status})"
            )
            names.append(ug.game.name)

    return "\n".join(lines), names


def numbers_in(text: str) -> tuple[set[float], set[float], set[float]]:
    """(counts, hours, ratings) written in the text. ISO dates are removed
    first so a day-of-month never becomes a "known" small integer; rating
    and hour tokens are removed before the plain counts are collected so
    each number is known only for the kind it was given as."""
    stripped = _ISO_DATE_RE.sub(" ", text)
    ratings = {float(m.group(1)) for m in _RATING_TOKEN_RE.finditer(stripped)}
    stripped = _RATING_TOKEN_RE.sub(" ", stripped)
    hours_ = {float(m.group(1).replace(",", "")) for m in _HOURS_TOKEN_RE.finditer(stripped)}
    stripped = _HOURS_TOKEN_RE.sub(" ", stripped)
    counts = {float(m.group(0).replace(",", "")) for m in _NUMERAL_RE.finditer(stripped)}
    return counts, hours_, ratings


def build_grounding(
    user: User,
    db: Session,
    message: str,
    context_game_ids: Optional[list[int]] = None,
) -> GroundingContext:
    rows = load_library_snapshot(user, db)
    wishlist = load_wishlist_names(user, db)

    sheet, names = render_fact_sheet(rows, wishlist)
    blocks = [sheet]
    fired = ["fact_sheet"]

    if context_game_ids:
        wanted = set(context_game_ids)
        cards = [game_fact_lines(ug) for ug in rows if ug.game_id in wanted and ug.game is not None]
        if cards:
            blocks.append("Selected games:\n" + "\n".join(f"- {c}" for c in cards))
            names.extend(ug.game.name for ug in rows if ug.game_id in wanted and ug.game is not None)
            fired.append("context_game_ids")

    facts_text = "\n\n".join(blocks)
    counts, hours_, ratings = numbers_in(facts_text)
    return GroundingContext(
        facts_text=facts_text,
        known_counts=counts,
        known_hours=hours_,
        known_ratings=ratings,
        injected_names=list(dict.fromkeys(names)),
        selectors_fired=fired,
        is_personal=is_personal_data_question(message),
    )
