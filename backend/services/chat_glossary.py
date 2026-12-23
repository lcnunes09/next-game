"""The personal chat glossary: a phrase the player uses, mapped to one fixed
thing the chat already understands (specs/chat-visible-grounding.md, L2).

Safety rules this module keeps, because an entry is text the player typed:
- The target is never free text: a genre or tag the library already has, one of
  five statuses, one known platform, or one game the player owns.
- The phrase is short, plain letters, digits and spaces, and is only ever
  compared with a question. It is never put into a prompt.
- Words the app already understands, the library's own genre words and exact
  game titles always win; an entry that would shadow one is refused.
- Nothing is saved while the learning switch is off.
This module only stores and checks entries. Applying them to a question is a
separate step, so storing one changes no answer.
"""
from __future__ import annotations

import re
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models import ChatGlossaryEntry, Game, User, UserGame
from services import chat_learning
from services.chat_grounding import (
    _GENRE_TERMS, _NOT_A_FILTER_WORDS, _PLATFORM_GROUPS, _STATUS_PHRASES, _SUBSCRIPTION_PHRASES,
    _norm_term, library_vocabulary, load_library_snapshot,
)

MAX_ENTRIES = 100
MIN_PHRASE_CHARS = 2
MAX_PHRASE_CHARS = 40
KINDS = ("genre", "status", "platform", "game")
STATUSES = tuple(status for status, _phrases in _STATUS_PHRASES)
PLATFORM_KEYS = tuple(group[0] for group in _PLATFORM_GROUPS)
_PHRASE_RE = re.compile(r"^[a-z0-9]+(?: [a-z0-9]+)*$")
#: What the player may type: letters, digits, spaces, apostrophes and hyphens. Anything else (control
#: characters, newlines, markup) is refused before the phrase is normalised.
_RAW_PHRASE_RE = re.compile(r"^[A-Za-z0-9 '\u2019-]+$")

_MESSAGES = {
    "bad_phrase": "Use 2 to 40 letters, digits and spaces.",
    "bad_target": "That target is not something the chat can use.",
    "built_in": "The chat already means something by that word, so it cannot be changed.",
    "game_title": "That is the exact name of a game, so it cannot be a nickname for something else.",
    "exists": "That phrase is already in your glossary.",
    "limit": "Your glossary is full. Remove an entry first.",
    "learning_off": "Chat learning is turned off, so nothing was saved.",
}


class GlossaryRefused(ValueError):
    """The entry was not saved. `reason` is a short code, str() a plain message."""

    def __init__(self, reason: str):
        super().__init__(_MESSAGES[reason])
        self.reason = reason


def normalise_phrase(text: str) -> str:
    return _norm_term(text or "")


def _built_in_words(rows: list[UserGame]) -> set[str]:
    words = set(_GENRE_TERMS) | set(_NOT_A_FILTER_WORDS) | set(_SUBSCRIPTION_PHRASES) | set(PLATFORM_KEYS)
    for _status, phrases in _STATUS_PHRASES:
        words.update(phrases)
    words.update(STATUSES)
    words.update(_norm_term(p) for p in library_vocabulary(rows))
    return words


def _game_titles(rows: list[UserGame]) -> set[str]:
    return {_norm_term(ug.game.name) for ug in rows if ug.game is not None}


def add_entry(db: Session, user: User, phrase: str, kind: str, target: Optional[str], *,
              game_id: Optional[int] = None) -> ChatGlossaryEntry:
    """Save one entry, or raise GlossaryRefused with the reason."""
    if not chat_learning.is_on(user):
        raise GlossaryRefused("learning_off")
    text = normalise_phrase(phrase)
    if not _RAW_PHRASE_RE.fullmatch(phrase or "") or not (MIN_PHRASE_CHARS <= len(text) <= MAX_PHRASE_CHARS) or not _PHRASE_RE.match(text):
        raise GlossaryRefused("bad_phrase")
    if kind not in KINDS:
        raise GlossaryRefused("bad_target")
    rows = load_library_snapshot(user, db)
    if text in _built_in_words(rows):
        raise GlossaryRefused("built_in")
    if text in _game_titles(rows):
        raise GlossaryRefused("game_title")
    if db.query(ChatGlossaryEntry).filter_by(user_id=user.id, phrase=text).first():
        raise GlossaryRefused("exists")
    if db.query(ChatGlossaryEntry).filter_by(user_id=user.id).count() >= MAX_ENTRIES:
        raise GlossaryRefused("limit")

    value: Optional[str] = None
    if kind == "game":
        if game_id is None or not any(ug.game_id == game_id for ug in rows):
            raise GlossaryRefused("bad_target")
        game_id_to_store = game_id
    else:
        game_id_to_store = None
        value = _norm_term(target or "")
        allowed = {
            "genre": set(library_vocabulary(rows)),
            "status": set(STATUSES),
            "platform": set(PLATFORM_KEYS),
        }[kind]
        if value not in allowed:
            raise GlossaryRefused("bad_target")
    entry = ChatGlossaryEntry(user_id=user.id, phrase=text, kind=kind, target=value, game_id=game_id_to_store)
    db.add(entry)
    try:
        db.commit()
    except IntegrityError:
        # Another save of the same phrase landed first; the unique rule held.
        db.rollback()
        raise GlossaryRefused("exists")
    return entry


def list_entries(db: Session, user: User) -> list[dict]:
    """The player's entries for display, each with whether it still matches the
    library ("ok" or "no_longer_matches")."""
    rows = load_library_snapshot(user, db)
    vocabulary = set(library_vocabulary(rows))
    owned = {ug.game_id: ug.game.name for ug in rows if ug.game is not None}
    out = []
    for entry in db.query(ChatGlossaryEntry).filter_by(user_id=user.id).order_by(ChatGlossaryEntry.phrase).all():
        if entry.kind == "game":
            label, ok = owned.get(entry.game_id), entry.game_id in owned
        else:
            label = entry.target
            ok = entry.target in vocabulary if entry.kind == "genre" else True
        out.append({
            "id": entry.id, "phrase": entry.phrase, "kind": entry.kind, "target_label": label,
            "state": "ok" if ok else "no_longer_matches",
        })
    return out


def delete_entry(db: Session, user: User, phrase: str) -> bool:
    row = db.query(ChatGlossaryEntry).filter_by(user_id=user.id, phrase=normalise_phrase(phrase)).first()
    if row is None:
        return False
    db.delete(row)
    db.commit()
    return True


def clear(db: Session, user: User) -> int:
    count = db.query(ChatGlossaryEntry).filter_by(user_id=user.id).delete()
    db.commit()
    return count


#: The built-in wording each status entry is turned into before the question is read.
_STATUS_WORDING = {"backlog": "backlog", "played": "finished", "playing": "currently playing",
                   "paused": "paused", "abandoned": "abandoned"}


def rewrite(db: Session, user: User, text: str, rows: Optional[list[UserGame]] = None) -> tuple[str, bool]:
    """The question with the player's glossary phrases replaced by the words
    the chat already understands, and whether anything changed. Only the copy
    used to choose facts is rewritten; the question sent to the model is not.

    Every replacement is a fixed value looked up now (a status word, a
    platform key, a genre the library has, the exact title of an owned game),
    never the stored text, and an entry is skipped if it has gone stale or now
    collides with a built-in word or a game title. With learning off, or no
    entries, the text comes back untouched."""
    if not chat_learning.is_on(user) or not text:
        return text, False
    entries = db.query(ChatGlossaryEntry).filter_by(user_id=user.id).all()
    if not entries:
        return text, False
    rows = rows if rows is not None else load_library_snapshot(user, db)
    built_in, titles = _built_in_words(rows), _game_titles(rows)
    genres = set(library_vocabulary(rows))
    names = {ug.game_id: ug.game.name for ug in rows if ug.game is not None}
    changed = False
    for entry in sorted(entries, key=lambda e: len(e.phrase), reverse=True):
        if entry.phrase in built_in or entry.phrase in titles:
            continue
        if entry.kind == "status" and entry.target in _STATUS_WORDING:
            wording = _STATUS_WORDING[entry.target]
        elif entry.kind == "platform" and entry.target in PLATFORM_KEYS:
            wording = entry.target
        elif entry.kind == "genre" and entry.target in genres:
            wording = entry.target + " games"
        elif entry.kind == "game" and entry.game_id in names:
            wording = names[entry.game_id]
        else:
            continue
        # a genre phrase already followed by "games" must not become "... games games"
        suffix = r"(?!\s+(?:games?|titles?)\b)" if entry.kind == "genre" else ""
        pattern = re.compile(
            r"(?<![A-Za-z0-9])" + r"[\s'\u2019-]+".join(map(re.escape, entry.phrase.split())) + r"(?![A-Za-z0-9])" + suffix,
            re.IGNORECASE)
        if entry.kind == "genre":
            followed = re.compile(
                r"(?<![A-Za-z0-9])" + r"[\s'\u2019-]+".join(map(re.escape, entry.phrase.split())) + r"(?=\s+(?:games?|titles?)\b)",
                re.IGNORECASE)
            text, n1 = followed.subn(entry.target, text)
        else:
            n1 = 0
        text, n2 = pattern.subn(lambda _m: wording, text)
        changed = changed or bool(n1 or n2)
    return text, changed


def genre_options(rows: list[UserGame], limit: int = 80) -> list[str]:
    """The genre, theme and tag words of this library a player can map a phrase
    to, most common first: the same terms the chat filters by."""
    from collections import Counter
    from services.chat_grounding import _EVERYDAY_WORDS, VOCABULARY_MAX_CHARS, VOCABULARY_MIN_CHARS
    counts: Counter = Counter()
    known = set(library_vocabulary(rows))
    for ug in rows:
        game = ug.game
        if game is None:
            continue
        for raw in (game.genres or []) + (game.themes or []) + (game.steam_tags or []):
            term = _norm_term(raw)
            if VOCABULARY_MIN_CHARS <= len(term) <= VOCABULARY_MAX_CHARS and term not in _NOT_A_FILTER_WORDS \
                    and term not in _EVERYDAY_WORDS and term in known:
                counts[term] += 1
    return [term for term, _n in counts.most_common(limit)]


def options(db: Session, user: User) -> dict:
    rows = load_library_snapshot(user, db)
    return {"genres": genre_options(rows), "statuses": list(STATUSES), "platforms": list(PLATFORM_KEYS)}


def is_known_phrase(db: Session, user: User, phrase: str) -> bool:
    return db.query(ChatGlossaryEntry).filter_by(user_id=user.id, phrase=normalise_phrase(phrase)).first() is not None


def refusal_code_message(err: GlossaryRefused) -> dict:
    return {"code": err.reason, "message": str(err)}
