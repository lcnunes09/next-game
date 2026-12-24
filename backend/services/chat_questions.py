"""Clarifying questions before a gift, buy or "something new" request
(specs/grounded-chat-picks.md, section 5).

The chat asks only when an answer would change the list and the message gave
no hint: a gift request that names no platform and no "more of what". It never
asks about a fact, a count, the profile or a follow-up, asks at most two
questions in one turn, and asks once per thread. After one answer, or "just
pick", it answers and says what it assumed.

The question and its tap-to-answer chips are written here from the player's
own library. There is no model call, so a question is instant, and nothing a
player types is put into a prompt: a typed answer is only matched against
fixed words, the player's platforms and the genres of their own library.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Optional

import platforms as platform_defs
from models import UserGame
from services.chat_grounding import (
    GenreMatch, _game_matches, _norm_term, _safe, detect_genre, detect_platforms, detect_status, games_named_in,
    library_vocabulary,
)

logger = logging.getLogger(__name__)

#: Every clarifying question starts with this, so a later turn can tell that
#: the thread already had its round (the history holds only role and text).
ASKING = "Before I pick"
#: Each topic's question carries its own closing words, so a later turn can
#: tell which round happened and the two topics never block each other.
GIFT_MARK = "so the list fits you"
PLAY_MARK = "so the pick fits you"
MAX_QUESTIONS = 2
MAX_CHIPS = 4
JUST_PICK_LABEL = "Just pick for me"
JUST_PICK_MESSAGE = "Just pick for me"
#: A typed answer is short; a long message is a new question.
ANSWER_MAX_WORDS = 12

_JUST_PICK_RE = re.compile(
    r"\bjust pick\b|\bsurprise me\b|\byou (?:choose|pick|decide)\b|\bno preference\b|\bnot picky\b"
    r"|\bdon'?t care\b|\bdoesn'?t matter\b|\bany ?thing\b|\bwhatever\b",
    re.IGNORECASE)
#: Wording that answers the "more of what" question without naming a genre.
_TASTE_HINT_RE = re.compile(
    r"\bsimilar\b|\bsomething like\b|\bgames? like\b|\bmore of\b|\bsame (?:kind|genre|type|stuff)\b|\bdifferent\b",
    re.IGNORECASE)
#: A message shaped like a question or a command is a new request, never the
#: answer to ours ("Which games are similar to Hades?", "show my xbox games").
_QUESTION_FORM_RE = re.compile(
    r"\?|^\W*(?:how|which|what|who|whom|whose|when|where|why|is|are|was|were|do|does|did|can|could|should|would|"
    r"will|show|list|tell|give|find|compare|recommend|suggest|remove|play|open|count|sort|hide|delete|add|mark|set|start|rate)\b",
    re.IGNORECASE)
#: Wording that answers a question with "I do not know".
_UNSURE_RE = re.compile(r"\bnot sure\b|\bno idea\b|\bidk\b|\bdunno\b|\bdon'?t know\b", re.IGNORECASE)

#: What IGDB calls each platform a player might name (Game.igdb_platforms),
#: by the label detect_platforms gives it. Matched as a prefix of the IGDB name.
_IGDB_NAMES = {
    "PC": ("pc (microsoft windows)",), "Steam": ("pc (microsoft windows)",),
    "PlayStation": ("playstation",), "PS5": ("playstation 5",), "PS4": ("playstation 4",),
    "PS3": ("playstation 3",), "PS2": ("playstation 2",), "PS1": ("playstation",), "PS Vita": ("playstation vita",),
    "Xbox": ("xbox",), "Nintendo Switch": ("nintendo switch",),
}


@dataclass(frozen=True)
class Chip:
    """One tap-to-answer button: what it shows and the message it sends."""
    label: str
    message: str


@dataclass(frozen=True)
class Clarification:
    text: str
    chips: tuple[Chip, ...]


@dataclass(frozen=True)
class Narrowing:
    """What the answer lets the list be filtered by."""
    platform_label: Optional[str] = None
    genre: Optional[GenreMatch] = None
    just_pick: bool = False

    def platform_needles(self) -> tuple[str, ...]:
        return _IGDB_NAMES.get(self.platform_label or "", ())


@dataclass(frozen=True)
class RoundAnswer:
    """The player answered the question: what they originally asked, and what
    the answer narrows it to."""
    original: str
    narrowing: Narrowing


def is_clarification(text: str) -> bool:
    return (text or "").startswith(ASKING)


def _turns(history) -> list[dict]:
    return [t for t in history or [] if isinstance(t, dict)]


def _first_line(text: str) -> str:
    return (text or "").split("\n", 1)[0]


def has_asked(history, mark: str = GIFT_MARK) -> bool:
    """One round per topic: an earlier clarifying question of this topic in this thread."""
    return any(t.get("role") == "assistant" and is_clarification(t.get("content") or "")
               and mark in _first_line(t.get("content")) for t in _turns(history))


def _pending_original(history, mark: str = GIFT_MARK) -> Optional[str]:
    """The message the last question (of this topic) was about, when the
    question is the last thing in the thread (so the next message may be its
    answer)."""
    turns = _turns(history)
    if (len(turns) < 2 or turns[-1].get("role") != "assistant"
            or not is_clarification(turns[-1].get("content") or "")
            or mark not in _first_line(turns[-1].get("content"))):
        return None
    before = turns[-2]
    return (before.get("content") or "") if before.get("role") == "user" else None


def _user_text(history, message: str) -> str:
    return " ".join([(t.get("content") or "") for t in _turns(history) if t.get("role") == "user"] + [message or ""])


def _platform_in(text: str) -> Optional[str]:
    found = detect_platforms((text or "").replace("\u2019", "'"))
    return found[1] if found else None


def _taste_in(text: str, rows: list[UserGame]) -> Optional[GenreMatch]:
    """A genre the text names: the usual filter words first, then any genre
    of this library written as it is ("More Action" is not "action games")."""
    text = (text or "").replace("\u2019", "'")
    found = detect_genre(text, library_vocabulary(rows))
    if found is not None:
        return found
    spoken = _norm_term(text)
    for genre in _library_genres(rows):
        term = _norm_term(genre)
        if term and re.search(rf"\b{re.escape(term)}(?:\W|$)", spoken):
            return GenreMatch(label=genre, needles=(term,))
    return None


def _has_taste_hint(text: str, rows: list[UserGame]) -> bool:
    """A genre, or "like / similar / more of / different" wording. A bare game
    name is not a taste: "playtime for Hades" is a new request."""
    return bool(_taste_in(text, rows) or _TASTE_HINT_RE.search(text or ""))


def round_answer(history, message: str, rows: list[UserGame]) -> Optional[RoundAnswer]:
    """The message answers the question just asked, when it is short and says
    a platform, a genre, "just pick" or "not sure", with no question or command
    form. Anything else (a new question, however short) is not swallowed as an
    answer, so a player who ignores the question is never stuck."""
    original = _pending_original(history)
    if original is None:
        return None
    text = (message or "").replace("\u2019", "'")
    if len(text.split()) > ANSWER_MAX_WORDS or _QUESTION_FORM_RE.search(text):
        return None
    platform = _platform_in(text)
    genre = _taste_in(text, rows)
    # "not sure" is "just pick" only when it is not about a game ("I'm not sure about Hades").
    just_pick = bool(_JUST_PICK_RE.search(text) or (_UNSURE_RE.search(text) and not games_named_in(text, rows)))
    if not (platform or genre or just_pick or _has_taste_hint(text, rows)):
        return None
    # What the whole thread said counts: a platform named in the first message
    # is not asked about again, nor assumed away.
    said = _user_text(history, text)
    return RoundAnswer(original, Narrowing(
        platform_label=_platform_in(said), genre=_taste_in(said, rows), just_pick=just_pick))


def _library_platforms(rows: list[UserGame]) -> list[str]:
    """Labels of the platforms the player's library comes from, most games first."""
    counts: dict[str, int] = {}
    for ug in rows:
        for value in ug.platforms:
            label = "PC" if value == platform_defs.STEAM else platform_defs.label(value)
            counts[label] = counts.get(label, 0) + 1
    return [label for label, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]


def _library_genres(rows: list[UserGame]) -> list[str]:
    """Genres by hours played, then by games owned."""
    minutes: dict[str, int] = {}
    owned: dict[str, int] = {}
    for ug in rows:
        for genre in (ug.game.genres if ug.game is not None else None) or []:
            minutes[genre] = minutes.get(genre, 0) + (ug.playtime_minutes or 0)
            owned[genre] = owned.get(genre, 0) + 1
    return sorted(minutes, key=lambda g: (-minutes[g], -owned[g], g))


def _clean(label: str) -> str:
    return _safe(label, 40).replace("<", "").replace(">", "")


def _build_chips(rows: list[UserGame], ask_platform: bool, ask_taste: bool) -> tuple[Chip, ...]:
    slots = MAX_CHIPS - 1  # one slot is always "Just pick for me"
    chips: list[Chip] = []
    if ask_platform:
        take = slots if not ask_taste else min(2, slots)
        for label in _library_platforms(rows)[:take]:
            chips.append(Chip(label, f"I'll play it on {label}"))
    if ask_taste:
        for genre in _library_genres(rows)[:slots - len(chips)]:
            label = _clean(genre)
            if label:
                chips.append(Chip(f"More {label}", f"More {label}"))
    chips.append(Chip(JUST_PICK_LABEL, JUST_PICK_MESSAGE))
    return tuple(chips[:MAX_CHIPS])


def clarification(rows: list[UserGame], message: str, history, *, fresh_gift_request: bool) -> Optional[Clarification]:
    """The question to ask instead of a list, or None. `fresh_gift_request`
    is the picks module's own verdict that this message opens a new gift, buy
    or "something new" request (a follow-up, a profile question or a fact is
    never fresh), so this module only decides whether the message already says
    enough."""
    if not fresh_gift_request or has_asked(history) or _pending_original(history) is not None:
        return None
    said = _user_text(history, message)
    if _JUST_PICK_RE.search(message or ""):
        _count("skipped_just_pick")
        return None
    ask_platform = _platform_in(said) is None
    # A game the player names in their own request is a taste signal; as a reply it is not (see round_answer).
    ask_taste = not (_has_taste_hint(said, rows) or games_named_in(said, rows))
    if not (ask_platform or ask_taste):
        _count("skipped_enough_said")
        return None
    questions = []
    if ask_platform:
        questions.append("Which platform will you play it on?")
    if ask_taste:
        genres = [_clean(g) for g in _library_genres(rows)[:2]]
        mine = f" ({', '.join(genres)})" if genres else ""
        questions.append(f"Do you want more of what you already play{mine}, or something different?")
    questions = questions[:MAX_QUESTIONS]
    opener = f"{ASKING}, {'two quick questions' if len(questions) == 2 else 'one quick question'} {GIFT_MARK}:"
    text = opener + "\n" + "\n".join(f"{i}. {q}" for i, q in enumerate(questions, 1)) + (
        "\nAnswer in your own words, or say \"just pick\" and I will choose and tell you what I assumed.")
    _count("asked", questions=len(questions))
    return Clarification(text, _build_chips(rows, ask_platform, ask_taste))


# ── "What should I play?" ──────────────────────────────────────────────────

_PLAY_VAGUE_RE = re.compile(
    r"\bwhat (?:should|shall|can) i (?:play|start|pick)\b|\bwhich (?:games? )?(?:should|shall) i (?:play|start|pick)\b"
    r"|\bwhat to play\b|\bsomething to play\b",
    re.IGNORECASE)
#: A mood, a length or a time of day already points somewhere, so no question.
_PLAY_HINT_RE = re.compile(
    r"\b(?:relax\w*|chill\w*|cozy|cosy|short|quick|long|hours?|minutes?|tonight|today|weekend|easy|hard|challeng\w*|"
    r"story|co-?op|multiplayer|scary|funny|fast|slow|intense|calm|casual|finish\w*|new|old|similar|different|"
    r"friends?|with|deck|wishlist|series|or)\b",
    re.IGNORECASE)
_UNFINISHED = ("backlog", "playing", "paused")


def _unfinished_genres(rows: list[UserGame]) -> list[str]:
    """Genres of games still worth starting, most games first."""
    counts: dict[str, int] = {}
    for ug in rows:
        if ug.status not in _UNFINISHED or ug.game is None:
            continue
        for genre in ug.game.genres or []:
            counts[genre] = counts.get(genre, 0) + 1
    return sorted(counts, key=lambda g: (-counts[g], g))


def _is_vague_play_request(rows: list[UserGame], message: str) -> bool:
    text = (message or "").replace("\u2019", "'")
    if not _PLAY_VAGUE_RE.search(text) or len(text.split()) > ANSWER_MAX_WORDS:
        return False
    if _PLAY_HINT_RE.search(text) or _JUST_PICK_RE.search(text) or _platform_in(text) or _taste_in(text, rows):
        return False
    if games_named_in(text, rows) or detect_status(text):
        return False
    return True


def play_clarification(rows: list[UserGame], message: str, history) -> Optional[Clarification]:
    """One question for a vague "what should I play", when the player's
    unfinished games point in more than one direction."""
    if has_asked(history, PLAY_MARK) or _pending_original(history, PLAY_MARK) is not None:
        return None
    if not _is_vague_play_request(rows, message):
        return None
    genres = _unfinished_genres(rows)
    if len(genres) < 2:
        _count("skipped_one_direction", topic="play")
        return None
    chips = [Chip(f"Something {_clean(g)}", f"I'd like {_clean(g)}") for g in genres[:MAX_CHIPS - 1] if _clean(g)]
    chips.append(Chip(JUST_PICK_LABEL, JUST_PICK_MESSAGE))
    shown = ", ".join(_clean(g) for g in genres[:2])
    text = (f"{ASKING}, one quick question {PLAY_MARK}:\n1. What are you in the mood for (for example {shown})?\n"
            "Answer in your own words, or say \"just pick\" and I will choose and tell you what I assumed.")
    _count("asked", topic="play", questions=1)
    return Clarification(text, tuple(chips[:MAX_CHIPS]))


@dataclass(frozen=True)
class PlayAnswer:
    """The player answered the play question: the question the model should
    see (the original, plus a genre only when it is one of the player's own)
    and the plain line that says what was assumed."""
    message: str
    note: str


def play_answer(history, message: str, rows: list[UserGame]) -> Optional[PlayAnswer]:
    original = _pending_original(history, PLAY_MARK)
    if original is None:
        return None
    text = (message or "").replace("\u2019", "'")
    if len(text.split()) > ANSWER_MAX_WORDS or _QUESTION_FORM_RE.search(text):
        return None
    genre = _taste_in(text, rows)
    # A genre counts only when an unfinished game has it: the model picks from
    # unfinished games, so "racing" with only finished racing games is no answer.
    if genre is not None and not any(
            ug.status in _UNFINISHED and ug.game is not None and _game_matches(ug.game, genre.needles) for ug in rows):
        genre = None
    just_pick = bool(_JUST_PICK_RE.search(text) or (_UNSURE_RE.search(text) and not games_named_in(text, rows)))
    # "something different" names nothing to apply, so it is answered as a new message, not as "no mood".
    if genre is None and not just_pick:
        return None
    if genre is not None:
        label = _clean(genre.label)
        return PlayAnswer(f"{original} I'd like {label} games.",
                          f"I assumed: only unfinished games in {label}, and no time limit. Tell me if that is wrong.")
    return PlayAnswer(original, "I assumed: no particular mood, so these come from all your unfinished games, "
                                "with no time limit. Tell me if that is wrong.")


def _count(outcome: str, topic: str = "gift", **extra) -> None:
    """Counts only: how often it asked or skipped, never what was said."""
    suffix = "".join(f" {k}={v}" for k, v in extra.items())
    logger.info("[llm] chat_questions %s=1 topic=%s%s", outcome, topic, suffix)


# ── Applying the answer ────────────────────────────────────────────────────

def narrow_games(games: list, narrowing: Narrowing) -> tuple[list, int]:
    """`games` kept to the platform and genre the player chose, and how many
    kept have no platform data (kept, and said so)."""
    needles = narrowing.platform_needles()
    kept, unknown = [], 0
    for game in games:
        if narrowing.genre is not None and not _game_matches(game, narrowing.genre.needles):
            continue
        if needles:
            listed = [_norm_term(p) for p in (game.igdb_platforms or [])]
            if not listed:
                unknown += 1
            elif not any(name.startswith(n) for name in listed for n in needles):
                continue
        kept.append(game)
    return kept, unknown


def assumptions_line(narrowing: Narrowing, unknown_platform: int) -> str:
    """What the list assumed, in plain words."""
    parts = []
    if narrowing.platform_label:
        needles = narrowing.platform_needles()
        note = "" if needles else " (I cannot filter by that platform yet)"
        parts.append(f"games on {narrowing.platform_label}{note}")
        if unknown_platform:
            parts.append(f"{unknown_platform} with no platform data kept")
    else:
        parts.append("any platform, since you did not say")
    if narrowing.genre is not None:
        parts.append(f"more {_safe(narrowing.genre.label, 40)}")
    else:
        parts.append("your top genres overall, since you did not name one")
    return "I assumed: " + "; ".join(parts) + ". Tell me if any of that is wrong."
