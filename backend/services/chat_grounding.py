"""
Grounding for the AI chat: the facts an answer may cite, computed from the
user's own library BEFORE the model is asked anything. The model is a
paraphraser of these facts, never a source of them — the same shape as
services/mood_search.py (deterministic selection first, LLM second,
validation last), applied to library questions instead of mood picks.

Everything here is computed from one in-memory snapshot of the user's
UserGame rows rather than from GET /stats: that endpoint returns a plain
dict on a cache hit and a LibraryStats model on a miss, carries only the
top-5-played, and the selectors (title lookup, genre x status filters)
need the full row set anyway. Genre matching is done in Python because
Game.genres is a Postgres ARRAY patched to JSON under the SQLite test
suite, so a SQL-side filter would not be testable.

Selectors are cheap keyword detectors that each append a block of facts
to the same single prompt — several may fire, none is exclusive, and no
second LLM round-trip is ever needed (the mood_search._requests_catalog_only
shape).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

import platforms as platform_defs
import subscriptions
from models import Game, SubscriptionCatalogEntry, User, UserGame, UserWishlist
from services.completion import completion_signal
from services.igdb_match import MIN_CONFIDENCE, normalise, similarity

#: Every list in the fact sheet is a partial example, never the population,
#: so the sheet stays a few hundred tokens regardless of library size. The
#: totals above the lists are the real counts — the sheet never writes a
#: list's own length as a digit, so a model that counts list items produces
#: a number the validator cannot find among the facts.
LIST_CAP = 5
#: A filtered list ("RPGs in your backlog") is answering "which", so it can
#: afford more examples than the always-on sheet; its true count is still
#: stated first.
FILTER_LIST_CAP = 15
#: How many titles named in one question get a fact card.
MAX_TITLE_HITS = 3
#: How many catalog rows an ILIKE prefilter is allowed to pull back before
#: scoring — the catalog is far too large (~10k rows) to load and score
#: every name the way the library (a few hundred rows at most) already
#: does, so this bounds the one query that replaces that, matching
#: api/catalog.py's own search endpoint's existing ilike pattern.
CATALOG_LOOKUP_CANDIDATE_CAP = 200
#: A description is a fact card ingredient, not the whole thing — capped
#: so one game's blurb can't dominate the token budget.
CATALOG_DESCRIPTION_CHARS = 200

#: Control characters, angle brackets, zero-width characters and the
#: bidirectional overrides that can make text read differently from how it
#: is stored.
_INVISIBLE_CHARS_RE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
_CONTROL_CHARS_RE = re.compile("[\x00-\x1f\x7f<>\u2028\u2029]")
#: Longest third-party name or tag list allowed into the prompt.
FACT_TEXT_LIMIT = 120


def clean_fact_text(text: Optional[str], limit: int = FACT_TEXT_LIMIT) -> str:
    """Third-party text (a game's name, genres, description) as it is allowed
    into the prompt: on one line, without control characters or angle
    brackets. A name that carried a line break could otherwise forge a
    "Question:" line or close the fence around the facts."""
    visible = _INVISIBLE_CHARS_RE.sub("", text or "")  # removed, not spaced: they sit inside words
    return " ".join(_CONTROL_CHARS_RE.sub(" ", visible).split())[:limit].rstrip()


_safe = clean_fact_text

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

#: What a player might call a genre/theme/tag, mapped to the substrings that
#: identify it in a game's own IGDB genres/themes or Steam tags, both sides
#: normalised by _norm_term. Longest phrase wins, so "turn based strategy"
#: is not read as bare "strategy". Confirmed vocabulary, not exhaustive.
_GENRE_TERMS: dict[str, tuple[str, ...]] = {
    "rpg": ("role playing",), "rpgs": ("role playing",),
    "role playing": ("role playing",), "role playing game": ("role playing",),
    "role playing games": ("role playing",),
    "shooter": ("shooter",), "shooters": ("shooter",), "fps": ("shooter",),
    "platformer": ("platform",), "platformers": ("platform",),
    "puzzle": ("puzzle",), "puzzles": ("puzzle",),
    "puzzle game": ("puzzle",), "puzzle games": ("puzzle",),
    "turn based strategy": ("turn based",), "turn based": ("turn based",), "tbs": ("turn based",),
    "real time strategy": ("real time strategy",), "rts": ("real time strategy",),
    "strategy": ("strategy",), "strategy game": ("strategy",), "strategy games": ("strategy",),
    "simulator": ("simulator",), "simulators": ("simulator",), "simulation": ("simulator",),
    "sim": ("simulator",), "sims": ("simulator",),
    "racing": ("racing",), "sport": ("sport",), "sports": ("sport",),
    "fighting": ("fighting",), "fighting game": ("fighting",), "fighting games": ("fighting",),
    "adventure": ("adventure",), "indie": ("indie",), "arcade": ("arcade",),
    "music": ("music",), "rhythm": ("music",),
    "visual novel": ("visual novel",), "visual novels": ("visual novel",),
    "point and click": ("point and click",),
    "card game": ("card & board",), "card games": ("card & board",),
    "board game": ("card & board",), "board games": ("card & board",),
    "hack and slash": ("hack and slash",), "beat em up": ("beat em up",),
    "tactical": ("tactical",), "tactics": ("tactical",), "moba": ("moba",),
    "horror": ("horror",), "fantasy": ("fantasy",),
    "sci fi": ("science fiction",), "scifi": ("science fiction",), "science fiction": ("science fiction",),
    "open world": ("open world",), "survival": ("survival",), "stealth": ("stealth",),
    "historical": ("historical",), "mystery": ("mystery",), "comedy": ("comedy",),
    "thriller": ("thriller",), "sandbox": ("sandbox",), "warfare": ("warfare",),
    "romance": ("romance",), "drama": ("drama",),
    "roguelike": ("roguelike", "rogue like"), "roguelikes": ("roguelike", "rogue like"),
    "roguelite": ("roguelite", "rogue lite"), "roguelites": ("roguelite", "rogue lite"),
    "metroidvania": ("metroidvania",), "metroidvanias": ("metroidvania",),
    "souls like": ("souls like", "soulslike"), "soulslike": ("souls like", "soulslike"),
    "souls likes": ("souls like", "soulslike"),
    "co op": ("co op", "coop"), "coop": ("co op", "coop"), "multiplayer": ("multiplayer",),
}
_GENRE_PHRASES_LONGEST_FIRST = sorted(_GENRE_TERMS, key=len, reverse=True)

#: A status word in the question, in the order checked. Bare "played" is
#: deliberately absent: "what have I played most" is not a request for
#: finished games.
_STATUS_PHRASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("backlog", ("backlog", "unplayed", "havent played", "never played", "havent started",
                 "not started", "still to play", "yet to play")),
    ("played", ("finished", "completed", "beaten", "done with")),
    ("playing", ("currently playing", "in progress", "playing right now", "am i playing",
                 "am playing", "playing now")),
    ("paused", ("paused", "on hold", "set aside", "shelved")),
    ("abandoned", ("abandoned", "dropped", "gave up", "quit")),
)

_SUBSCRIPTION_PHRASES = ("game pass", "gamepass", "xbox pass", "ps plus", "playstation plus",
                         "ps+", "ea play", "subscription")

#: A platform word in the question, mapped to the real per-source values it
#: means (models.UserGame.platforms, sourced from platforms.py) plus a
#: human label. Checked longest phrase first so "playstation 5" doesn't
#: fall through to the broader "playstation" family. Bare "ps" is
#: deliberately absent — it collides with "P.S." in ordinary writing.
_PLATFORM_GROUPS: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("playstation 5", (platform_defs.PS5,), "PS5"),
    ("playstation 4", (platform_defs.PS4,), "PS4"),
    ("playstation 3", (platform_defs.PS3,), "PS3"),
    ("ps5", (platform_defs.PS5,), "PS5"),
    ("ps4", (platform_defs.PS4,), "PS4"),
    ("ps3", (platform_defs.PS3,), "PS3"),
    ("ps2", (platform_defs.PS2,), "PS2"),
    ("ps1", (platform_defs.PS1,), "PS1"),
    ("ps vita", (platform_defs.PS_VITA,), "PS Vita"),
    ("vita", (platform_defs.PS_VITA,), "PS Vita"),
    ("playstation", (platform_defs.PLAYSTATION,) + platform_defs.PS_CONSOLES, "PlayStation"),
    ("nintendo switch", (platform_defs.SWITCH,), "Nintendo Switch"),
    ("switch 2", (platform_defs.SWITCH,), "Nintendo Switch"),
    ("on my switch", (platform_defs.SWITCH,), "Nintendo Switch"),
    ("on switch", (platform_defs.SWITCH,), "Nintendo Switch"),
    ("my switch", (platform_defs.SWITCH,), "Nintendo Switch"),
    ("xbox", (platform_defs.XBOX,), "Xbox"),
    ("steam", (platform_defs.STEAM,), "Steam"),
    ("pc", (platform_defs.STEAM,), "PC"),
)
_PLATFORM_GROUPS_LONGEST_FIRST = sorted(_PLATFORM_GROUPS, key=lambda g: len(g[0]), reverse=True)

_RECENCY_RE = re.compile(r"\b(recently|recent|lately)\b", re.IGNORECASE)

#: "Do I own X" / "have I played X" / "is X in my library" — the title the
#: player is asking about, so a lookup that finds nothing can say so
#: instead of leaving the model to guess.
_OWNERSHIP_RES = (
    re.compile(r"\b(?:do|did) i (?:already |still )?(?:own|have|got)\s+(.+)", re.IGNORECASE),
    re.compile(r"\bhave i (?:ever )?(?:played|finished|started|beaten|completed|tried)\s+(.+)", re.IGNORECASE),
    re.compile(r"\bis\s+(.+?)\s+(?:in|on) my (?:library|backlog|wishlist|collection)", re.IGNORECASE),
)


#: "Have I finished it?" — a question that names no title but points back
#: at one from an earlier turn. The referent is resolved from the previous
#: turns deterministically rather than left to the model, which otherwise
#: answers about whichever game happens to top a list in the sheet.
_ANAPHORA_RE = re.compile(
    r"\b(it|that|this|those|them|that one|this one|the first one|the second one|the last one)\b",
    re.IGNORECASE,
)
#: How many previous turns are searched for the referent, most recent first.
REFERENT_HISTORY_TURNS = 10
#: How many of the latest turns the model is given (llm.ollama_client
#: CHAT_HISTORY_MAX_TURNS); older ones are only summarised by topics_so_far.
HISTORY_SHOWN_TURNS = 6
TOPICS_MAX_GAMES = 3
TOPICS_MAX_FILTERS = 3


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
    # Set when the question is one plain aggregate: the complete answer,
    # computed from the rows. The model is not asked.
    aggregate_answer: Optional[str] = None
    # Tap-to-answer chips when the answer is a clarifying question (never sent
    # to the model; see services/chat_questions).
    chips: tuple = ()
    # When the player answered the "what should I play" question: the question
    # the model should see instead of their reply, and the line stating what
    # was assumed (appended after the model's answer, never validated).
    effective_message: Optional[str] = None
    answer_note: str = ""
    # A filter word the chat did not recognise ("deckbuilder"), so the page can
    # offer to remember what it means. Never sent to the model.
    unrecognised: Optional[str] = None
    # None: no restriction — a broad question may cite any name in
    # facts_text. A frozenset: the question was scoped (a genre/status/
    # platform filter fired), so a game named in the answer must be one of
    # these — a real game elsewhere in the sheet (correct hours, wrong
    # genre/status/platform) is not a valid answer to a scoped question.
    # An empty frozenset is a real, meaningful answer too: the filter
    # matched nothing, so no name may be mentioned at all.
    restricted_names: Optional[frozenset[str]] = None
    # Hours stated per game (lower-cased name -> hours) and hours stated
    # outside any game's line (the library total). Both empty means "not
    # known per game", and the validator then accepts any known hours figure.
    hours_by_name: dict[str, set[float]] = field(default_factory=dict)
    sheet_hours: set[float] = field(default_factory=set)


@dataclass(frozen=True)
class GenreMatch:
    label: str
    needles: tuple[str, ...]


@dataclass(frozen=True)
class ResolvedTitle:
    game_id: int
    name: str
    user_game: Optional[UserGame]
    on_wishlist: bool
    score: float


def is_personal_data_question(message: str) -> bool:
    return bool(_PERSONAL_CUES.search(message or ""))


# ── Loaders (the only functions here that touch the database) ──────────────

def load_library_snapshot(user: User, db: Session) -> list[UserGame]:
    """The user's visible UserGame rows — the same population GET /stats
    counts, so "Games owned" here equals the Total Games figure the
    Library page shows. Hidden games are excluded from both."""
    return (
        db.query(UserGame)
        .options(joinedload(UserGame.game), joinedload(UserGame.sources))
        .filter(UserGame.user_id == user.id, UserGame.hidden.is_(False))
        .all()
    )


def load_wishlist_names(user: User, db: Session) -> dict[int, str]:
    rows = (
        db.query(UserWishlist)
        .options(joinedload(UserWishlist.game))
        .filter(UserWishlist.user_id == user.id)
        .all()
    )
    return {w.game_id: _safe(w.game.name) for w in rows if w.game is not None}


def load_subscription_sources(db: Session, user: User, game_ids: list[int]) -> dict[int, list[str]]:
    """Which subscription catalogs each game is in right now — the same
    join api/library.py uses for the card badges, returned as a dict."""
    if not game_ids:
        return {}
    by_game: dict[int, list[str]] = {}
    for entry in (
        db.query(SubscriptionCatalogEntry)
        .filter(
            SubscriptionCatalogEntry.game_id.in_(game_ids),
            or_(SubscriptionCatalogEntry.user_id.is_(None), SubscriptionCatalogEntry.user_id == user.id),
        )
        .all()
    ):
        by_game.setdefault(entry.game_id, []).append(entry.source)
    return by_game


# ── Rendering ──────────────────────────────────────────────────────────────

def hours(minutes: Optional[int]) -> float:
    # Same arithmetic as GET /stats' total_playtime_hours — the chat and the
    # Stats page must never disagree on a number.
    return round((minutes or 0) / 60, 1)


def _fmt_hours(minutes: Optional[int]) -> str:
    return f"{hours(minutes)}h"


def _fmt_date(dt) -> str:
    return dt.date().isoformat() if dt is not None else "unknown"


def game_fact_lines(ug: UserGame, subscription_sources: Optional[list[str]] = None,
                    on_wishlist: bool = False) -> str:
    """One owned game's real facts, for a per-game card in the sheet."""
    game = ug.game
    parts = [
        f"{_safe(game.name)} — owned: yes",
        f"status: {ug.status}",
        f"played: {_fmt_hours(ug.playtime_minutes)}",
        f"rating: {ug.personal_rating}/10" if ug.personal_rating is not None else "rating: not rated",
        f"last played: {_fmt_date(ug.last_played)}",
    ]
    signal = completion_signal(
        playtime_minutes=ug.playtime_minutes,
        sources=ug.sources,
        achievement_count=ug.achievement_count or 0,
        achievement_unlocked=ug.achievement_unlocked or 0,
        hltb_main=game.hltb_main,
    )
    if signal.kind == "achievements":
        parts.append(f"achievements: {signal.unlocked} of {signal.total} ({signal.percent}%)")
    elif signal.kind == "hltb" and signal.hltb_main_hours:
        parts.append(f"main story length: {signal.hltb_main_hours}h")
    platforms = ug.platforms
    if platforms:
        parts.append(f"owned on: {_safe(', '.join(platforms), 300)}")
    if game.igdb_platforms:
        parts.append(f"released on: {_safe(', '.join(game.igdb_platforms), 300)}")
    if subscription_sources:
        parts.append("in subscription: " + ", ".join(subscriptions.LABELS.get(s, s) for s in subscription_sources))
    if on_wishlist:
        parts.append("on wishlist: yes")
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
            lines.append(f"- {_safe(ug.game.name)}: {_fmt_hours(ug.playtime_minutes)} ({ug.status})")
            names.append(_safe(ug.game.name))

    top_rated = sorted(
        rated, key=lambda ug: (ug.personal_rating, ug.playtime_minutes or 0), reverse=True,
    )[:LIST_CAP]
    if top_rated:
        lines.append("Highest rated, highest first:")
        for ug in top_rated:
            lines.append(f"- {_safe(ug.game.name)}: {ug.personal_rating}/10 ({ug.status})")
            names.append(_safe(ug.game.name))

    recent = sorted(
        (ug for ug in rows if ug.last_played is not None),
        key=lambda ug: ug.last_played,
        reverse=True,
    )[:LIST_CAP]
    if recent:
        lines.append("Most recently played, most recent first:")
        for ug in recent:
            lines.append(
                f"- {_safe(ug.game.name)}: last played {_fmt_date(ug.last_played)}, "
                f"{_fmt_hours(ug.playtime_minutes)} total ({ug.status})"
            )
            names.append(_safe(ug.game.name))

    return "\n".join(lines), names


def numbers_in(text: str, names: tuple[str, ...] | list[str] = ()) -> tuple[set[float], set[float], set[float]]:
    """(counts, hours, ratings) written in the text. Game names are removed
    first — a "2" inside "HD-2D Remake" is not a count the model may
    state — then ISO dates, so a day-of-month never becomes a "known"
    small integer; rating and hour tokens are removed before the plain
    counts are collected so each number is known only for the kind it was
    given as."""
    stripped = text
    for name in sorted(names, key=len, reverse=True):
        stripped = re.sub(re.escape(name), " ", stripped, flags=re.IGNORECASE)
    stripped = _ISO_DATE_RE.sub(" ", stripped)
    ratings = {float(m.group(1)) for m in _RATING_TOKEN_RE.finditer(stripped)}
    stripped = _RATING_TOKEN_RE.sub(" ", stripped)
    hours_ = {float(m.group(1).replace(",", "")) for m in _HOURS_TOKEN_RE.finditer(stripped)}
    stripped = _HOURS_TOKEN_RE.sub(" ", stripped)
    counts = {float(m.group(0).replace(",", "")) for m in _NUMERAL_RE.finditer(stripped)}
    return counts, hours_, ratings


def hours_by_game(facts_text: str, names: list[str]) -> tuple[dict[str, set[float]], set[float]]:
    """(hours stated on each game's own line, hours stated on lines that name
    no game). Line by line, because every fact line states one game or none."""
    by_name: dict[str, set[float]] = {}
    sheet: set[float] = set()
    ordered = sorted({n for n in names if n}, key=len, reverse=True)
    for line in facts_text.splitlines():
        rest = line
        present = []
        for name in ordered:
            pattern = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", re.IGNORECASE)
            if pattern.search(rest):
                present.append(name)
                rest = pattern.sub(" ", rest)
        found = {float(m.group(1).replace(",", "")) for m in _HOURS_TOKEN_RE.finditer(rest)}
        if present:
            for name in present:
                by_name.setdefault(name.lower(), set()).update(found)
        else:
            sheet.update(found)
    return by_name, sheet


# ── Selectors ──────────────────────────────────────────────────────────────

def _norm_term(text: str) -> str:
    text = (text or "").lower().replace("’", "").replace("'", "").replace("-", " ")
    return " ".join(text.split())


#: Shortest and longest library term allowed as a filter word ("vr", "2d" are
#: too easy to hit by accident; a long tag is a sentence, not a word).
VOCABULARY_MIN_CHARS = 3
VOCABULARY_MAX_CHARS = 30

#: A needle that starts with this matches only as a whole word in a game's own
#: genres, themes and tags ("war" is not "Star Wars"). Hand-written needles are
#: word-start stems ("platform" finds "platformer").
EXACT = "="

#: Everyday words that are also tags in some libraries. They only ever filter
#: when a hand-written synonym says so, never because a tag has that spelling.
_EVERYDAY_WORDS = frozenset("classic dark relaxing casual cute".split())


class Vocabulary(dict):
    """The filter words of one library: phrase -> needles. Library-derived
    phrases (not in the hand-written list) are kept apart because they count
    only right before "game(s)" or after "tagged"/"genre"; one compiled
    pattern per kind serves every question."""

    def __init__(self, entries: dict, library_only: frozenset[str]):
        super().__init__(entries)
        plain = sorted((k for k in entries if k not in library_only), key=len, reverse=True)
        contextual = sorted(library_only, key=len, reverse=True)
        self.plain = re.compile(r"\b(" + "|".join(map(re.escape, plain)) + r")\b") if plain else None
        alt = "|".join(map(re.escape, contextual))
        self.contextual = re.compile(
            r"(?:\b(?:tagged|tag|genre|theme)\s+(?:as\s+)?(" + alt + r")\b)"
            r"|(?:\b(" + alt + r")\s+(?:games?|titles?)\b)"
        ) if contextual else None


def _variants(term: str) -> list[str]:
    """The spellings a player might use for a tag: the tag itself, its plural
    and its singular ("Zombies" is found by "zombie games", "Strategy" by
    "strategies")."""
    out = [term]
    if re.search(r"[^aeiou]y$", term):
        out.append(term[:-1] + "ies")
    else:
        out.append(term + "s")
    if term.endswith("ies") and len(term) > 4:
        # "strategies" -> "strategy", but "zombies" -> "zombie": keep both
        out.extend([term[:-3] + "y", term[:-1]])
    elif term.endswith("s") and not term.endswith("ss") and len(term) > 3:
        out.append(term[:-1])
    return out


def library_vocabulary(rows: list[UserGame]) -> Vocabulary:
    """Filter words for this player: every genre, theme and tag in their own
    library (and its plural), then the hand-written synonyms on top, which win
    where the two disagree ("rpg" means "role playing"). Built from rows
    already in memory for the question, so it costs no query."""
    vocab: dict[str, tuple[str, ...]] = {}
    for ug in rows:
        game = ug.game
        if game is None:
            continue
        for raw in (game.genres or []) + (game.themes or []) + (game.steam_tags or []):
            term = _norm_term(raw)
            if not (VOCABULARY_MIN_CHARS <= len(term) <= VOCABULARY_MAX_CHARS):
                continue
            if term in _NOT_A_FILTER_WORDS or term in _EVERYDAY_WORDS:
                continue
            for phrase in _variants(term):
                known = vocab.get(phrase, ())
                if EXACT + term not in known:
                    vocab[phrase] = (*known, EXACT + term)
    library_only = frozenset(k for k in vocab if k not in _GENRE_TERMS)
    vocab.update(_GENRE_TERMS)
    return Vocabulary(vocab, library_only)


def detect_genre(message: str, vocabulary: Optional[dict[str, tuple[str, ...]]] = None) -> Optional[GenreMatch]:
    text = _norm_term(message)
    if not isinstance(vocabulary, Vocabulary):
        for phrase in _GENRE_PHRASES_LONGEST_FIRST:
            if re.search(rf"\b{re.escape(phrase)}\b", text):
                return GenreMatch(label=phrase, needles=_GENRE_TERMS[phrase])
        return None
    if vocabulary.plain is not None and (m := vocabulary.plain.search(text)):
        return GenreMatch(label=m.group(1), needles=vocabulary[m.group(1)])
    if vocabulary.contextual is not None and (m := vocabulary.contextual.search(text)):
        phrase = m.group(1) or m.group(2)
        return GenreMatch(label=phrase, needles=vocabulary[phrase])
    return None


def detect_status(message: str) -> Optional[str]:
    text = _norm_term(message)
    for status, phrases in _STATUS_PHRASES:
        if any(re.search(rf"\b{re.escape(p)}\b", text) for p in phrases):
            return status
    return None


def detect_subscription(message: str) -> bool:
    text = _norm_term(message)
    return any(p in text for p in _SUBSCRIPTION_PHRASES)


def detect_platforms(message: str) -> Optional[tuple[tuple[str, ...], str]]:
    """(the real per-source values this question's platform word covers,
    its human label), or None when no platform is named."""
    text = _norm_term(message)
    for phrase, values, label in _PLATFORM_GROUPS_LONGEST_FIRST:
        if re.search(rf"\b{re.escape(phrase)}\b", text):
            return values, label
    return None


#: Words that sit before "games" without naming a genre or platform. Anything
#: else there, once genre, status and platform detection all missed, is
#: probably a filter the assistant cannot apply.
_NOT_A_FILTER_WORDS = frozenset("""
    my the any all other some these those many most least more fewer few couple
    played unplayed owned own favorite favourite favorites recent recently latest
    best worst top new newest old oldest free good great long longest short shortest
    highest lowest rated completed finished beaten paused abandoned wishlist wishlisted
    backlog recommended similar popular upcoming big small hard easy fun same
    i you we game library steam what which how
""".split())
_FILTER_WORD_RE = re.compile(
    r"\b(?:my|any|which|what|the|of my)\s+([a-z0-9][a-z0-9\-']{1,24})\s+games\b", re.IGNORECASE,
)


def detect_unrecognised_filter(message: str, vocabulary: Optional[dict[str, tuple[str, ...]]] = None) -> Optional[str]:
    """The word before "games" in "my zombie games" when it is not a genre
    or platform the selectors know, so the answer can say so instead
    of quietly covering the whole library as if it had been filtered."""
    if detect_genre(message, vocabulary) or detect_platforms(message):
        return None
    for match in _FILTER_WORD_RE.finditer(message or ""):
        word = match.group(1).lower()
        if word not in _NOT_A_FILTER_WORDS and word not in (vocabulary or _GENRE_TERMS):
            return word
    return None


# ── Direct answers for a single aggregate question ─────────────────────────

#: Words that make a question more than one plain aggregate: a combination, a
#: rounding request, a comparison, advice, or a pointer back to an earlier turn.
_NOT_PLAIN_AGGREGATE = frozenset("""
    and also or round roughly approximately about compare versus vs why should
    recommend recommendations it that this those them these
""".split())
#: Words that may surround an aggregate core without changing what it asks.
_AGGREGATE_FILLER = frozenset("""
    which did hi hey hello please quick one just tell me my the a an in total overall altogether so far all
    library collection can you could would what whats is are i have ive do did of games game how many
    much number size count right now currently there own owned got thanks thank to for with am been
    gaming
""".split())
_AGGREGATE_CORES: tuple[tuple[str, re.Pattern], ...] = (
    ("wishlist", re.compile(r"how many (?:games )?(?:are )?(?:on|in) my wishlist|number of games on my wishlist")),
    ("rated", re.compile(r"how many (?:of )?(?:my )?games (?:in my library )?(?:have i rated|did i rate|have a rating|are rated)")),
    ("hours", re.compile(
        r"total (?:hours|playtime)|how many hours (?:have i|did i|do i have) (?:played|spent|put in|in total)"
        r"|how long have i (?:spent|played)|my playtime")),
    ("most_played", re.compile(
        r"most played game|which game do i have the most hours in|game do i have the most hours in"
        r"|which game have i played the most")),
    ("top_rated", re.compile(r"highest rated|top rated|best rated|rate the highest|rated the highest")),
)
_OWNED_CORE = re.compile(
    r"how many games (?:do i |have i |am i |did i )?(?:currently |actually )?(?:own|have|got)\b"
    r"|number of games|size of my (?:library|collection)|how big is my (?:library|collection)"
    r"|count my games|how many games (?:are )?in my (?:library|collection)"
)
_STATUS_CORE = re.compile(r"how many (?:of )?(?:my )?games")


def detect_aggregate_intent(message: str) -> Optional[str]:
    """The one plain aggregate a question asks ("owned", "hours", "rated",
    "wishlist", "most_played", "top_rated" or "status:<status>"), or None when
    it asks anything else or anything more. Strict on purpose: unsure means
    None, which sends the question to the model, so a missed phrasing costs
    speed and never correctness."""
    text = " ".join(re.sub(r"[^a-z0-9 ]", " ", (message or "").lower().replace("'", "")).split())
    if not text or any(ch.isdigit() for ch in text):
        return None
    tokens = set(text.split())
    if tokens & _NOT_PLAIN_AGGREGATE:
        return None

    def clean(span: re.Match, extra: frozenset = frozenset()) -> bool:
        leftover = (text[:span.start()] + " " + text[span.end():]).split()
        return all(word in _AGGREGATE_FILLER or word in extra for word in leftover)

    for intent, core in _AGGREGATE_CORES:
        match = core.search(text)
        if match:
            return intent if clean(match) else None
    status = detect_status(message)
    if status is not None:
        match = _STATUS_CORE.search(text)
        # the status words themselves are filler here, and only here: a status
        # word beside "own" or "have" would turn "how many have I played" into
        # a plain count of the whole library
        extra = frozenset(w for _s, phrases in _STATUS_PHRASES for p in phrases for w in p.split())
        return f"status:{status}" if match and clean(match, extra) else None
    match = _OWNED_CORE.search(text)
    if match and clean(match):
        return "owned"
    return None


def _games(n: int) -> str:
    return "1 game" if n == 1 else f"{n} games"


def direct_aggregate_answer(intent: str, rows: list[UserGame], wishlist: dict[int, str]) -> str:
    """The sentence for an aggregate intent, from the same rows and arithmetic
    as the fact sheet and GET /stats, with no model involved."""
    rows = [ug for ug in rows if ug.game is not None]
    if intent == "owned":
        return f"You own {_games(len(rows))} in your library."
    if intent == "hours":
        return f"You have played {_fmt_hours(sum(ug.playtime_minutes or 0 for ug in rows))[:-1]} hours in total."
    if intent == "rated":
        return f"You have rated {_games(sum(1 for ug in rows if ug.personal_rating is not None))}."
    if intent == "wishlist":
        return f"You have {_games(len(wishlist))} on your wishlist."
    if intent == "most_played":
        played = [ug for ug in rows if (ug.playtime_minutes or 0) > 0]
        if not played:
            return "You have no recorded playtime yet."
        top = max(played, key=lambda ug: ug.playtime_minutes or 0)
        return f"Your most played game is {_safe(top.game.name)} with {_fmt_hours(top.playtime_minutes)[:-1]} hours ({top.status})."
    if intent == "top_rated":
        rated = sorted((ug for ug in rows if ug.personal_rating is not None),
                       key=lambda ug: (ug.personal_rating, ug.playtime_minutes or 0), reverse=True)[:LIST_CAP]
        if not rated:
            return "You haven't rated any games yet."
        return "Your highest rated games, by your own rating: " + ", ".join(f"{_safe(ug.game.name)} ({ug.personal_rating}/10)" for ug in rated) + "."
    status = intent.split(":", 1)[1]
    n = sum(1 for ug in rows if ug.status == status)
    return {
        "backlog": f"You have {_games(n)} in your backlog.",
        "playing": f"You are playing {_games(n)} right now.",
        "played": f"{n} of your games {'is' if n == 1 else 'are'} marked played.",
        "paused": f"{n} of your games {'is' if n == 1 else 'are'} paused.",
        "abandoned": f"You have abandoned {_games(n)}.",
    }.get(status, f"{_games(n)} {'has' if n == 1 else 'have'} the status {status}.")


# ── Direct answers about one named game ─────────────────────────────────────

_FINISHED_Q = re.compile(r"\b(?:have|did) i (?:finished|completed|beaten|beat|finish|complete)\b")
_HOURS_Q = re.compile(
    r"\bhow long (?:have|did) i (?:played|spent|put)\b|\bhow many hours (?:have|did) i (?:played|spent|put in)\b"
    r"|\bmy (?:playtime|hours)\b")
_TITLE_FILLER = frozenset("""
    hi hey please quick one just tell me my the a an in on of for to it that this game is are i have did do
    ive thanks thank finished completed finish complete beaten beat how long many hours hour played spent put
    playtime total overall so far already yet ever
""".split())


def direct_title_answer(message: str, resolved: list, *, from_history: bool) -> Optional[str]:
    """The answer to "have I finished X?" or "how long have I played X?" when
    exactly one owned game is meant, built from its own row. A status is a
    fact about the row, so a model is never asked to restate it. Anything
    else in the question (a second request, a comparison, a reason) returns
    None and goes to the model."""
    if len(resolved) != 1 or resolved[0].user_game is None:
        return None
    ug = resolved[0].user_game
    text = " ".join(re.sub(r"[^a-z0-9 ]", " ", (message or "").lower().replace("'", "")).split())
    if not text or set(text.split()) & _NOT_PLAIN_AGGREGATE - {"it", "that", "this"}:
        return None
    if not from_history:
        title = normalise(resolved[0].name)
        if title not in normalise(message):
            return None  # fuzzy match only: leave it to the model
        text = text.replace(title, " ")
    leftover = set(text.split()) - _TITLE_FILLER
    if leftover:
        return None
    name = _safe(ug.game.name)
    played = _fmt_hours(ug.playtime_minutes)
    if _FINISHED_Q.search(message.lower().replace("\u2019", "'")):
        if ug.status == "played":
            return f"Yes. {name} is marked as played in your library ({played})."
        lead = "No." if ug.status == "abandoned" else "Not yet."
        return f"{lead} {name} is marked as {ug.status} in your library ({played})."
    if _HOURS_Q.search(text):
        return f"You have played {name} for {played}."
    return None


def _without_titles(message: str, resolved: list) -> str:
    """The question with every exactly-named game title taken out."""
    out = message or ""
    for r in resolved:
        if r.score == 1.0:
            out = re.sub(rf"(?<![A-Za-z0-9]){re.escape(r.name)}(?![A-Za-z0-9])", " ", out, flags=re.IGNORECASE)
    return out


# ── Direct answers for a time window ────────────────────────────────────────

_WINDOW_RES: tuple[tuple[str, re.Pattern], ...] = (
    ("2weeks", re.compile(r"\b(?:last|past|previous) (?:two|2) weeks\b|\bfortnight\b")),
    ("week", re.compile(r"\b(?:last|past) week\b|\blast 7 days\b|\bpast seven days\b")),
    ("month", re.compile(r"\b(?:last|past) month\b|\blast 30 days\b")),
)
_WINDOW_DAYS = {"week": 7, "month": 30}
_WINDOW_LABEL = {"2weeks": "the last two weeks", "week": "the last 7 days", "month": "the last 30 days"}


def _utcnow() -> datetime:
    """Now as a naive UTC time, the way last_played is stored."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _has_extra_request(message: str) -> bool:
    """True when the question carries a second request, a comparison or a
    reason ("and", "why", "should"...), which only a model can answer."""
    return bool(_NOT_PLAIN_AGGREGATE & set(_norm_term(message).split()) - {"it", "that", "this"})


def detect_time_window(message: str) -> Optional[str]:
    """"2weeks", "week" or "month" when the question names one of those
    periods, else None. "Recently" is not a window."""
    text = _norm_term(message)
    for window, pattern in _WINDOW_RES:
        if pattern.search(text):
            return window
    return None


def direct_time_window_answer(window: str, rows: list[UserGame], now: datetime) -> str:
    """Games played in a window, from the data the app really has: Steam's own
    last-two-weeks minutes for "2weeks", and each game's last-played date for
    the others (there are no hours per week, and the answer says so)."""
    rows = [ug for ug in rows if ug.game is not None]
    label = _WINDOW_LABEL[window]
    if window == "2weeks":
        # Steam's two-week figure refreshes only when the library syncs, so a
        # game is listed only when its own last-played date agrees.
        cutoff = now - timedelta(days=14)
        recent = sorted((ug for ug in rows if (ug.playtime_2weeks or 0) > 0
                         and ug.last_played is not None and ug.last_played >= cutoff),
                        key=lambda ug: ug.playtime_2weeks, reverse=True)
        if not recent:
            return f"You have no games with playtime recorded in {label}."
        total = sum(ug.playtime_2weeks for ug in recent)
        items = ", ".join(f"{_safe(ug.game.name)} ({_fmt_hours(ug.playtime_2weeks)})" for ug in recent[:LIST_CAP])
        more = f" and {len(recent) - LIST_CAP} more" if len(recent) > LIST_CAP else ""
        noun = "game" if len(recent) == 1 else "games"
        return (f"You played {len(recent)} {noun} in {label}, {_fmt_hours(total)[:-1]} hours in total: "
                f"{items}{more}.")
    cutoff = now - timedelta(days=_WINDOW_DAYS[window])
    recent = sorted((ug for ug in rows if ug.last_played is not None and ug.last_played >= cutoff),
                    key=lambda ug: ug.last_played, reverse=True)
    if not recent:
        return f"You have no games last played in {label}."
    items = ", ".join(f"{_safe(ug.game.name)} ({_fmt_date(ug.last_played)})" for ug in recent[:LIST_CAP])
    more = f" and {len(recent) - LIST_CAP} more" if len(recent) > LIST_CAP else ""
    verb = "game was" if len(recent) == 1 else "games were"
    return (f"{len(recent)} {verb} last played in {label}: {items}{more}. "
            "I only have the date each game was last played, not hours per week.")


# ── Direct answers for lists ────────────────────────────────────────────────

_NUMBER_WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten".split())}
_TOP_N_RE = re.compile(
    r"\b(?:top|list|show|give)?\s*(?:my\s+)?(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)\s+"
    r"(?:most played|most-played|longest played)(?:\s+games?)?\b")
_TOP_N_FILLER = frozenset("""
    what which are is my the a an of list show give me top games game please tell i have
""".split())
_GENRES_Q_RE = re.compile(
    r"\b(?:which|what) genres? do i (?:play|spend (?:the )?(?:most )?(?:time|hours) (?:on|in))(?: the)? most\b"
    r"|\bmy (?:most played|top|favou?rite) genres?\b")
_THOSE_RE = re.compile(r"\b(?:those|these|them)\b")
TOP_N_CAP = 10


def detect_top_n(message: str) -> Optional[int]:
    """N in "my top 5 most played games", else None. Anything more in the
    question (a genre, a reason, a second request) is left to the model."""
    text = _norm_term(re.sub(r"[?!.,]", " ", message or ""))
    match = _TOP_N_RE.search(text)
    if not match:
        return None
    leftover = (text[:match.start()] + " " + text[match.end():]).split()
    if any(w not in _TOP_N_FILLER for w in leftover):
        return None
    word = match.group(1)
    n = int(word) if word.isdigit() else _NUMBER_WORDS[word]
    return n if 1 <= n <= TOP_N_CAP else None


def direct_top_n_answer(n: int, rows: list[UserGame]) -> str:
    rows = [ug for ug in rows if ug.game is not None and (ug.playtime_minutes or 0) > 0]
    # Equal minutes are ordered by name, so the same library always gives the
    # same list.
    top = sorted(rows, key=lambda ug: (-(ug.playtime_minutes or 0), _safe(ug.game.name).lower()))[:n]
    if not top:
        return "You have no recorded playtime yet."
    items = ", ".join(f"{_safe(ug.game.name)} ({_fmt_hours(ug.playtime_minutes)})" for ug in top)
    if len(top) == 1:
        return f"Your most played game: {items}."
    return f"Your top {len(top)} most played games: {items}."


def detect_genres_question(message: str) -> bool:
    """"Which genres do I play most?" and nothing else: a second request in the
    same message is left to the model."""
    text = _norm_term(re.sub(r"[?!.,]", " ", message or ""))
    match = _GENRES_Q_RE.search(text)
    if not match:
        return False
    leftover = (text[:match.start()] + " " + text[match.end():]).split()
    return all(w in _TOP_N_FILLER for w in leftover)


def direct_genres_answer(rows: list[UserGame]) -> str:
    """Hours per genre. A game with several genres counts toward each, so the
    figures can add up to more than the total, and the answer says so."""
    minutes: dict[str, int] = {}
    for ug in rows:
        if ug.game is None:
            continue
        for genre in ug.game.genres or []:
            minutes[genre] = minutes.get(genre, 0) + (ug.playtime_minutes or 0)
    ranked = sorted((g for g in minutes.items() if g[1] > 0), key=lambda g: (-g[1], g[0].lower()))[:5]
    if not ranked:
        return "You have no recorded playtime with a genre yet."
    items = ", ".join(f"{_safe(g)} ({_fmt_hours(m)})" for g, m in ranked)
    return f"Your most played genres by hours: {items}. A game with several genres counts toward each."


def _pretty_label(label: str) -> str:
    """"rpgs" reads as "RPGs"; other words keep their case."""
    return {"rpg": "RPG", "rpgs": "RPGs", "fps": "FPS", "rts": "RTS", "tbs": "TBS", "moba": "MOBA"}.get(label, label)


# What may follow a title without making it a different (unowned) title: a
# number or roman numeral ("Hades II", "Portal 3"), or a subtitle after a colon
# or dash that starts with a capital or digit ("Half-Life 2: Episode One").
_CONTINUES_TITLE = re.compile(
    r"\s*[:\-\u2013\u2014]\s*[A-Z]"                     # a subtitle: "Half-Life 2: Episode One"
    r"|\s(?:II|III|IV|VI|VII|VIII|IX|XI|XII|V|X)\b"        # a roman numeral ("I" is a pronoun)
    r"|\s\d{1,3}\b(?![/.]\d)(?!\s*(?:h\b|hours?\b|hrs?\b|%|/))"  # "Portal 3", not "9/10" or "12.5h"
)
# A single-word title is also an ordinary word ("Control", "It", "Inside").
# It only counts when written exactly as titled, and not as the first word of
# a sentence or list item, unless the answer quotes or bolds it.
_SENTENCE_START = re.compile(r"(?:^|[.!?:\n]\s*|^\s*(?:[-*\u2022]|\d+[.)])\s*)$")
_QUOTES = "\"'\u201c\u2018*_`"


def _is_plain_word_title(name: str) -> bool:
    return len(name.split()) == 1 and name.isalpha()


# One-word titles that are also everyday words. At the start of a sentence they
# are far more likely to be the word than the game, so they get no card there.
# Extend this list when a real title turns out to read as a plain word.
_COMMON_TITLE_WORDS = frozenset("""
    it inside control journey limbo return unpacked firewatch stray flow inscryption observation
    dishonored remember alone them us tomorrow before after again always never together
    life dust fuel hunt pressure rise brothers
""".split())


def games_named_in(text: str, rows: list[UserGame], cap: Optional[int] = None) -> list[UserGame]:
    """Library games named in `text`, in the order they appear. Longer names
    are matched first and their text blanked out, so "Portal" is not found
    inside "Portal 2". A name followed by what reads as a longer title ("Hades
    II") is not that game, and a one-word title that is also an everyday word
    only counts when it is written like a title."""
    content = text or ""
    lowered = content.lower()
    candidates = sorted(
        (ug for ug in rows if ug.game is not None and _safe(ug.game.name).lower() in lowered),
        key=lambda ug: len(_safe(ug.game.name)), reverse=True)
    found: list[tuple[int, UserGame]] = []
    for ug in candidates:
        name = _safe(ug.game.name)
        plain = _is_plain_word_title(name)
        pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", 0 if plain else re.IGNORECASE)
        hit = None
        for match in pattern.finditer(content):
            if _CONTINUES_TITLE.match(content, match.end()):
                continue
            before = content[:match.start()]
            quoted = bool(before) and before[-1] in _QUOTES
            label = content[match.end():match.end() + 1] == ":"  # "- Control: 12.5h", the app's own list line
            if plain and not quoted and not label and name.lower() in _COMMON_TITLE_WORDS and _SENTENCE_START.search(before):
                continue
            hit = match
            break
        if hit is not None:
            found.append((hit.start(), ug))
            content = pattern.sub(lambda m: " " * len(m.group(0)), content)
    found.sort(key=lambda item: item[0])
    games = [ug for _pos, ug in found]
    return games[:cap] if cap is not None else games


def _names_in_last_answer(history: Optional[list], rows: list[UserGame]) -> list[UserGame]:
    """Library games named in the assistant's latest reply."""
    for turn in reversed(history or []):
        if isinstance(turn, dict) and turn.get("role") == "assistant":
            return games_named_in(turn.get("content") or "", rows)
    return []


_SUBSET_FILLER = frozenset("""
    which of those these them are is the my games game ones one that do any what
""".split())


def direct_subset_answer(message: str, genre: GenreMatch, history: Optional[list], rows: list[UserGame]) -> Optional[str]:
    """"Which of those are RPGs?": the games named in the previous answer that
    carry the genre, never the whole library. None when there was no list."""
    text = _norm_term(re.sub(r"[?!.,]", " ", message or ""))
    if not _THOSE_RE.search(text):
        return None
    # Only "which of those are <genre>?" is a plain subset question; a
    # negation, a count, hours or a recommendation is the model's.
    rest = set(text.split()) - _SUBSET_FILLER - set(_norm_term(genre.label).split())
    if rest or _NOT_PLAIN_AGGREGATE & set(text.split()) - {"those", "these", "them", "it", "that", "this"}:
        return None
    previous = _names_in_last_answer(history, rows)
    if len(previous) < 2:
        return None
    matched = [ug for ug in previous if _game_matches(ug.game, genre.needles)]
    label = _pretty_label(genre.label)
    if not matched:
        return f"None of those are {label}."
    return f"Of those, {label}: " + ", ".join(_safe(ug.game.name) for ug in matched) + "."


# ── Recommendations ─────────────────────────────────────────────────────────

_RECOMMEND_RE = re.compile(
    r"\bwhat (?:should|shall|can) i (?:play|start|pick)\b|\bwhich (?:games? )?(?:should|shall) i (?:play|start|pick)\b"
    r"|\brecommend\b|\bsuggest(?:ion|ions)?\b|\bwhat to play\b|\bplay next\b|\bsomething (?:to play|like)\b"
    r"|\bwhat(?:'s| is) next\b", re.IGNORECASE)
CANDIDATE_CAP = 10
_CANDIDATE_ORDER = {"playing": 0, "paused": 1, "backlog": 2}


def asks_for_recommendation(message: str) -> bool:
    return bool(_RECOMMEND_RE.search((message or "").replace("\u2019", "'")))


def recommendation_candidates(rows: list[UserGame], exclude_ids: frozenset[int] = frozenset(), *,
                              genre: Optional["GenreMatch"] = None, status: Optional[str] = None,
                              platform_values: Optional[tuple[str, ...]] = None) -> list[UserGame]:
    """Games worth suggesting: started or waiting, never finished or dropped,
    never the game the question is "like". Ordered by status, then name, so
    the same library always gives the same list."""
    picks = [ug for ug in rows if ug.game is not None and ug.status in _CANDIDATE_ORDER and ug.game_id not in exclude_ids
             and (status is None or ug.status == status)
             and (genre is None or _game_matches(ug.game, genre.needles))
             and (platform_values is None or set(ug.platforms) & set(platform_values))]
    picks.sort(key=lambda ug: (_CANDIDATE_ORDER[ug.status], _safe(ug.game.name).lower()))
    return picks


def requests_recency(message: str) -> bool:
    return bool(_RECENCY_RE.search(message or ""))


#: "Do I have any RPGs in my backlog" is a genre/status question, not a
#: title lookup — a captured object that starts like this is not a name.
_NOT_A_TITLE_RE = re.compile(r"^(in|on|any|a|an|the|some|more|many|games?)\b", re.IGNORECASE)


#: A bare pronoun after "do I own" points at a title named elsewhere in the
#: message ("Elden Ring, do I own it?"), it is not a title itself.
_PRONOUNS = frozenset({"it", "that", "this", "them", "those", "these", "that one", "this one"})


def detect_ownership_question(message: str) -> Optional[str]:
    for pattern in _OWNERSHIP_RES:
        match = pattern.search(message or "")
        if match:
            phrase = re.split(r"[?.!,]| and | or ", match.group(1))[0].strip(" \"'“”‘’")
            if not phrase or _NOT_A_TITLE_RE.match(phrase) or phrase.lower() in _PRONOUNS:
                return None
            return phrase
    return None


@lru_cache(maxsize=512)
def _needle_re(needle: str) -> re.Pattern:
    if needle.startswith(EXACT):
        return re.compile(rf"\b{re.escape(needle[len(EXACT):])}\b")
    return re.compile(rf"\b{re.escape(needle)}")


def _game_matches(game, needles: tuple[str, ...]) -> bool:
    haystack = [_norm_term(x) for x in (game.genres or []) + (game.themes or []) + (game.steam_tags or [])]
    return any(_needle_re(n).search(h) for n in needles for h in haystack)


def filtered_library(rows: list[UserGame], *, genre: Optional[GenreMatch],
                     status: Optional[str], platform_values: Optional[tuple[str, ...]] = None,
                     sort_by_recency: bool = False) -> list[UserGame]:
    """Rows matching the genre, status and/or platform asked about. Sorted
    most played first by default; by most recently played first when the
    question itself asked "recently"/"lately" — the two are different
    questions ("what have I played most on PlayStation" vs. "what did I
    play recently on PlayStation") and only one has a real answer for the
    other's sort order."""
    out = [
        ug for ug in rows
        if ug.game is not None
        and (status is None or ug.status == status)
        and (genre is None or _game_matches(ug.game, genre.needles))
        and (platform_values is None or set(ug.platforms) & set(platform_values))
    ]
    if sort_by_recency:
        return sorted(out, key=lambda ug: ug.last_played or datetime.min, reverse=True)
    return sorted(out, key=lambda ug: ug.playtime_minutes or 0, reverse=True)


#: Ordinary question words. A title that shares only one of these with the
#: question ("How long have I played it?" and "The Long Dark") is not named by
#: it; a title written out in full is still found by the exact match.
_QUESTION_WORDS = frozenset("""
    long many much play played playing hours hour times games most
    have been does with what that this which when where finish finished
    complete completed beat beaten tell about from there their they them
""".split())


def _score_name_against_message(name: str, msg: str, msg_words: list[str], msg_tokens: set[str]) -> Optional[float]:
    """1.0 for an exact word-boundary containment match ("Elden Ring" is
    literally in the question); else the best n-gram similarity score if
    it clears MIN_CONFIDENCE (igdb_match's own confidence bar, including
    its series-number guard — "Hades" never matches "Hades II"); else
    None. Shared by every title resolver below, library and catalog
    alike, so "does this candidate name match this question" is answered
    exactly one way."""
    norm = normalise(name)
    if len(norm) < 4:
        return None
    if re.search(rf"(?<![a-z0-9]){re.escape(norm)}(?![a-z0-9])", msg):
        return 1.0
    name_words = norm.split()
    if not (msg_tokens & {w for w in name_words if len(w) >= 4}):
        return None
    best = 0.0
    for n in {max(1, len(name_words) - 1), len(name_words), len(name_words) + 1}:
        for i in range(0, max(0, len(msg_words) - n) + 1):
            best = max(best, similarity(norm, " ".join(msg_words[i:i + n])))
    return best if best >= MIN_CONFIDENCE else None


def _rank_and_dedupe(hits: list[tuple[str, str, int, float]], max_hits: int) -> list[tuple[str, float]]:
    """hits: (normalised_name, sort_key_extra_true_first, game_id, score).
    Only another EXACT hit outranks a shorter contained name ("Hades"
    inside a matched "Hades II"); a fuzzy longer hit never displaces an
    exact shorter one ("Elden Ring" when "Elden Ring Nightreign" merely
    scores above the bar). Returns (game_id_str, score) pairs — callers
    map back to their own richer type; game_id is stringified only so
    this helper stays type-agnostic between UserGame ids and Game ids."""
    exact_norms = [norm for norm, _, _, score in hits if score == 1.0]
    hits = [h for h in hits if not any(other != h[0] and h[0] in other for other in exact_norms)]
    hits.sort(key=lambda h: (h[3], h[1]), reverse=True)
    out: list[tuple[str, float]] = []
    taken: set[int] = set()
    for _, _, game_id, score in hits:
        if game_id in taken:
            continue
        taken.add(game_id)
        out.append((game_id, score))
        if len(out) >= max_hits:
            break
    return out


def resolve_library_games(message: str, rows: list[UserGame], wishlist: dict[int, str],
                          max_hits: int = MAX_TITLE_HITS) -> list[ResolvedTitle]:
    """Titles the question names, resolved against the library and the
    wishlist. Library hits outrank wishlist hits at an equal score."""
    msg = normalise(message)
    if not msg:
        return []
    msg_words = msg.split()
    msg_tokens = {w for w in msg_words if len(w) >= 4 and w not in _QUESTION_WORDS}

    candidates: list[tuple[int, str, Optional[UserGame], bool]] = [
        (ug.game_id, _safe(ug.game.name), ug, ug.game_id in wishlist) for ug in rows if ug.game is not None
    ]
    seen_ids = {c[0] for c in candidates}
    candidates.extend((gid, name, None, True) for gid, name in wishlist.items() if gid not in seen_ids)

    by_id = {c[0]: c for c in candidates}
    hits = []
    for game_id, name, ug, _on_wishlist in candidates:
        score = _score_name_against_message(name, msg, msg_words, msg_tokens)
        if score is not None:
            hits.append((normalise(name), ug is not None, game_id, score))

    ranked = _rank_and_dedupe(hits, max_hits)
    return [
        ResolvedTitle(game_id, by_id[game_id][1], by_id[game_id][2], by_id[game_id][3], score)
        for game_id, score in ranked
    ]


def resolve_catalog_game(message: str, db: Session, *, exclude_ids: frozenset[int] = frozenset(),
                         max_hits: int = 1) -> list[Game]:
    """A game named in the question that is not already in the library or
    wishlist — resolved against the whole catalog, not just the small set
    resolve_library_games already covers. Only worth calling once that
    resolver (and resolve_referent) have both come up empty: the catalog
    is orders of magnitude larger than a library, so this trades an exact
    in-memory pass for a bounded SQL prefilter (the same Game.name.ilike
    pattern api/catalog.py's own search already uses) before applying the
    identical scoring _score_name_against_message uses everywhere else."""
    msg = normalise(message)
    if not msg:
        return []
    msg_words = msg.split()
    msg_tokens = {w for w in msg_words if len(w) >= 4 and w not in _QUESTION_WORDS}
    if not msg_tokens:
        return []

    query = db.query(Game).filter(or_(*[Game.name.ilike(f"%{t}%") for t in msg_tokens]))
    if exclude_ids:
        query = query.filter(~Game.id.in_(exclude_ids))
    candidates = query.limit(CATALOG_LOOKUP_CANDIDATE_CAP).all()

    by_id = {g.id: g for g in candidates}
    hits = []
    for game in candidates:
        score = _score_name_against_message(game.name, msg, msg_words, msg_tokens)
        if score is not None:
            hits.append((normalise(game.name), True, game.id, score))

    ranked = _rank_and_dedupe(hits, max_hits)
    return [by_id[game_id] for game_id, _score in ranked]


def catalog_game_fact_lines(game: Game, on_wishlist: bool) -> str:
    """A catalog game's real facts for a player who does not own it —
    genre/rating/length/where it's released, from the same IGDB/HLTB data
    already shown elsewhere in this app, never anything personal (no
    status/hours/rating-by-you, since there is none)."""
    parts = [f"{_safe(game.name)} — owned: no"]
    if game.genres:
        parts.append(f"genres: {_safe(', '.join(game.genres), 300)}")
    if game.themes:
        parts.append(f"themes: {_safe(', '.join(game.themes), 300)}")
    if game.developer:
        parts.append(f"developer: {_safe(game.developer)}")
    if game.release_year:
        parts.append(f"released: {game.release_year}")
    if game.igdb_rating is not None:
        parts.append(f"IGDB rating: {round(game.igdb_rating)}/100")
    if game.hltb_main:
        parts.append(f"main story length: ~{round(game.hltb_main)}h")
    if game.igdb_platforms:
        parts.append(f"available on: {_safe(', '.join(game.igdb_platforms), 300)}")
    parts.append(f"on wishlist: {'yes' if on_wishlist else 'no'}")
    if game.description:
        parts.append(f"description: {_safe(game.description[:CATALOG_DESCRIPTION_CHARS], CATALOG_DESCRIPTION_CHARS)}")
    return "; ".join(parts)


# ── Assembly ───────────────────────────────────────────────────────────────

def referent_is_unambiguous(history: Optional[list], resolved: list, rows: list[UserGame],
                            wishlist: dict[int, str]) -> bool:
    """True when "it" can only mean `resolved`: the latest user turn that names
    a game names exactly those games, and the assistant's latest reply names
    no other game. A model answers an ambiguous follow-up; a direct answer
    must not guess which game was meant."""
    wanted = {r.game_id for r in resolved}
    for turn in reversed((history or [])[-REFERENT_HISTORY_TURNS:]):
        if turn.get("role") != "user":
            continue
        found = resolve_library_games(turn.get("content") or "", rows, wishlist)
        if found:
            if {r.game_id for r in found} != wanted:
                return False
            break
    else:
        return False
    for turn in reversed(history or []):
        if turn.get("role") == "assistant":
            named = {r.game_id for r in resolve_library_games(turn.get("content") or "", rows, wishlist)}
            return named <= wanted
    return True


def resolve_referent(message: str, history: Optional[list], rows: list[UserGame],
                     wishlist: dict[int, str]) -> list[ResolvedTitle]:
    """The game(s) a pronoun in the question points back at, from the most
    recent turn that names any — empty when the question has no pronoun
    or nothing earlier names a game."""
    if not history or not _ANAPHORA_RE.search(message or ""):
        return []
    for turn in reversed(history[-REFERENT_HISTORY_TURNS:]):
        found = resolve_library_games(turn.get("content") or "", rows, wishlist)
        if found:
            return found
    return []


#: Selectors whose block holds this player's own rows. A question that fires
#: one of them is about the player's data even with no first-person word
#: ("Which of those are RPGs?"). A catalog lookup is general knowledge.
_PERSONAL_SELECTORS = frozenset({
    "title_lookup", "history_referent", "title_not_found", "subscription", "context_game_ids", "recommendation",
})


def _is_personal(message: str, fired: list[str], history: Optional[list],
                 library_scoped: bool = False) -> bool:
    """Personal when the question says so, when a selector pulled the
    player's own rows in, or when the previous question in the thread was
    personal (a follow-up inherits it)."""
    # A genre alone ("fun facts about RPGs") is general knowledge; a status or
    # platform ("paused", "on Switch") only means something for this library.
    if is_personal_data_question(message) or _PERSONAL_SELECTORS & set(fired) or library_scoped:
        return True
    for turn in reversed(history or []):
        if turn.get("role") == "user":
            return is_personal_data_question(turn.get("content") or "")
    return False


def _catalog_referent(history: list, rows: list[UserGame], wishlist: dict[int, str], db: Session) -> list[Game]:
    """The catalog game (not in the library or wishlist) the most recent turn
    naming one is about, for a pronoun with no library game to point at."""
    exclude_ids = frozenset(ug.game_id for ug in rows if ug.game is not None) | frozenset(wishlist.keys())
    for turn in reversed(history[-REFERENT_HISTORY_TURNS:]):
        if turn.get("role") != "user":
            continue
        found = resolve_catalog_game(turn.get("content") or "", db, exclude_ids=exclude_ids)
        if found:
            return found
    return []


def _names_a_game_or_developer(word: str, rows: list[UserGame], db: Session) -> bool:
    """Whether `word` is part of a game's name or a developer's, in the
    library or the catalog."""
    needle = word.lower()
    for ug in rows:
        game = ug.game
        if game is not None and (needle in (game.name or "").lower() or needle in (game.developer or "").lower()):
            return True
    return db.query(Game.id).filter(
        or_(Game.name.ilike(f"%{needle}%"), Game.developer.ilike(f"%{needle}%"))
    ).first() is not None


def topics_so_far(history: Optional[list], rows: list[UserGame], wishlist: dict[int, str]) -> Optional[tuple[str, list[str]]]:
    """(one line, game names in it) naming what the older turns of a long
    thread were about, or None when the model still sees the whole thread.
    Deterministic: library games found by name in the player's own older
    questions and the genre, status and platform words they used. Never any
    number, so there is nothing for the model to copy wrongly."""
    older = [t for t in (history or [])][:-HISTORY_SHOWN_TURNS] if history and len(history) > HISTORY_SHOWN_TURNS else []
    user_turns = [t.get("content") or "" for t in older if t.get("role") == "user"]
    if not user_turns:
        return None
    games: list[str] = []
    filters: list[str] = []
    for content in reversed(user_turns):  # newest first
        for hit in resolve_library_games(content, rows, wishlist):
            name = _safe(hit.name)
            if name not in games:
                games.append(name)
        for label in (
            (detect_genre(content).label if detect_genre(content) else None),
            detect_status(content),
            (detect_platforms(content)[1] if detect_platforms(content) else None),
        ):
            if label and label not in filters:
                filters.append(label)
    games, filters = games[:TOPICS_MAX_GAMES], filters[:TOPICS_MAX_FILTERS]
    if not games and not filters:
        return None
    parts = []
    if games:
        parts.append("games asked about: " + ", ".join(games))
    if filters:
        parts.append("filters used: " + ", ".join(filters))
    return "Earlier in this conversation (older turns are no longer shown): " + "; ".join(parts) + ".", games


def build_grounding(
    user: User,
    db: Session,
    message: str,
    context_game_ids: Optional[list[int]] = None,
    history: Optional[list] = None,
    now: Optional[datetime] = None,
    thread_id: Optional[str] = None,
) -> GroundingContext:
    rows = load_library_snapshot(user, db)
    wishlist = load_wishlist_names(user, db)

    # The reply to "what are you in the mood for" stands for the original
    # question: only the player's own genre is added to it, never their words.
    from services import chat_questions as _questions
    play = _questions.play_answer(history, message, rows)
    effective_message, answer_note = (play.message, play.note) if play else (None, "")
    if play:
        message = play.message

    # The player's own glossary phrases become the words the chat already
    # understands, for choosing facts only; the model still gets the question
    # as written. With learning off or no entries this changes nothing.
    from services.chat_glossary import rewrite as apply_glossary
    message, glossary_used = apply_glossary(db, user, message, rows)

    sheet, names = render_fact_sheet(rows, wishlist)
    blocks = [sheet]
    fired = ["fact_sheet"]
    if glossary_used:
        fired.append("glossary")
    direct: list[str] = []

    vocabulary = library_vocabulary(rows)
    resolved = resolve_library_games(message, rows, wishlist)
    # A word inside a game's own name ("Simulator" in "American Truck
    # Simulator") is part of the title, not a request to filter by genre.
    without_titles = _without_titles(message, resolved)
    genre = detect_genre(without_titles, vocabulary)
    status = detect_status(message)
    header = "Lookup for games named in the question:"
    if not resolved:
        resolved = resolve_referent(message, history, rows, wishlist)
        if resolved:
            header = "Games referred to earlier in this conversation (what \"it\"/\"that\" means here):"
            fired.append("history_referent")
    if resolved:
        owned_ids = [r.game_id for r in resolved if r.user_game is not None]
        sub_sources = load_subscription_sources(db, user, owned_ids)
        cards = [
            game_fact_lines(r.user_game, sub_sources.get(r.game_id), on_wishlist=r.on_wishlist)
            if r.user_game is not None else f"{r.name} — owned: no; on wishlist: yes"
            for r in resolved
        ]
        blocks.append(header + "\n" + "\n".join(f"- {c}" for c in cards))
        names.extend(r.name for r in resolved)
        if "history_referent" not in fired:
            fired.append("title_lookup")
        # A question about one specific game ("have I finished it?") is not
        # a request for every game with that status — the card answers it,
        # and a status list would only offer the model other games to pick.
        if genre is None:
            status = None
    elif genre is None and status is None and history and _ANAPHORA_RE.search(message or "") and (
        referent_catalog := _catalog_referent(history, rows, wishlist, db)
    ):
        blocks.append(
            "Catalog game referred to earlier in this conversation (what \"it\"/\"that\" means here, "
            "not in your library or wishlist):\n"
            + "\n".join(f"- {catalog_game_fact_lines(g, on_wishlist=False)}" for g in referent_catalog)
        )
        names.extend(_safe(g.name) for g in referent_catalog)
        fired.append("catalog_referent")
    elif genre is None and status is None:
        # A genre/status question ("any RPGs in my backlog?") is answered by
        # the filtered block below, never reported as a title that wasn't found.
        # A title named in the question but absent from the library/wishlist
        # may still be a real catalog game — checked before reporting it as
        # not found at all, so "what do you know about X" gets a real answer.
        exclude_ids = frozenset(ug.game_id for ug in rows if ug.game is not None) | frozenset(wishlist.keys())
        catalog_hits = resolve_catalog_game(message, db, exclude_ids=exclude_ids)
        if catalog_hits:
            cards = [catalog_game_fact_lines(g, on_wishlist=False) for g in catalog_hits]
            blocks.append(
                "Catalog lookup for games named in the question (not in your library or wishlist):\n"
                + "\n".join(f"- {c}" for c in cards)
            )
            names.extend(_safe(g.name) for g in catalog_hits)
            fired.append("catalog_lookup")
        else:
            asked = detect_ownership_question(message)
            if asked:
                line = f"No game matching '{asked}' found in your library or wishlist."
                blocks.append("Lookup for games named in the question:\n- " + line)
                direct.append(line)
                fired.append("title_not_found")

    platform = detect_platforms(message)
    recency = requests_recency(message)
    unrecognised_word: Optional[str] = None
    if genre is None and platform is None:
        unknown = detect_unrecognised_filter(message, vocabulary)
        if unknown and _names_a_game_or_developer(unknown, rows, db):
            unknown = None  # a series or developer ("Zelda", "FromSoftware"), not a missing filter
        if unknown:
            blocks.append(
                f"Note: '{unknown}' is not a genre, status or platform this assistant can filter by, "
                "so the facts here cover the whole library, not a '" + unknown + "' subset."
            )
            direct.append(
                f"I don't recognise '{unknown}' as a genre or platform, so I can't filter your library by it."
            )
            fired.append("unrecognised_filter")
            unrecognised_word = unknown
    # None: the question is broad, so any real name in facts_text is fair
    # game. Set below the moment a genre/status/platform filter scopes the
    # question to a subset — from then on, a name outside that subset is
    # not a legitimate answer, however real the game is elsewhere in the
    # sheet.
    restricted: Optional[set[str]] = None
    recommendation_block: Optional[str] = None
    recommendation_empty: Optional[str] = None
    # Built now but appended to blocks last (see below, after subscription/
    # context_game_ids) — right next to the question, since this is the
    # single most relevant block for a scoped question and a small local
    # model follows the facts closest to the question far more reliably
    # than ones separated from it by the general, whole-library lists.
    filtered_block: Optional[str] = None
    if genre is not None or status is not None or platform is not None:
        restricted = {r.name for r in resolved}
        platform_values, platform_label = platform if platform is not None else (None, None)
        matches = filtered_library(
            rows, genre=genre, status=status, platform_values=platform_values, sort_by_recency=recency,
        )
        label = "Games"
        if genre is not None:
            label += f" matching '{genre.label}'"
        if platform_label is not None:
            label += f" on {platform_label}"
        label += f" with status {status}" if status is not None else " you own"
        lines = [f"{label}: {len(matches)}" + (" (examples, not all):" if matches else "")]
        # A platform or "recently" question is answered by when it was last
        # played as much as by how much was played — shown for those
        # questions only, so a plain genre/status list's format (and its
        # existing test coverage) stays unchanged.
        show_date = platform_values is not None or recency
        # A "recently" question wants a short, ordered list read back
        # faithfully — the same LIST_CAP the always-on recent-played list
        # already uses. A longer list leaves the model to pick its own
        # subset, which is not reliably the true most-recent entries.
        cap = LIST_CAP if recency else FILTER_LIST_CAP
        for ug in matches[:cap]:
            line = f"- {_safe(ug.game.name)} ({ug.status}, {_fmt_hours(ug.playtime_minutes)}"
            if show_date:
                line += f", last played {_fmt_date(ug.last_played)}"
            line += ")"
            lines.append(line)
            names.append(_safe(ug.game.name))
            restricted.add(_safe(ug.game.name))
        filtered_block = "\n".join(lines)
        fired.append("filtered_library")
        # Built straight from the same matches, not from anything the model
        # says — the fallback this app actually gives when its own answer
        # gets fully discarded (see llm.ollama_client.chat), so a scoped
        # question still gets a real, correct answer rather than only an
        # apology when the model reaches for the wrong block anyway.
        if matches:
            detail = (
                (lambda ug: f"last played {_fmt_date(ug.last_played)}") if show_date
                else (lambda ug: _fmt_hours(ug.playtime_minutes))
            )
            items = "; ".join(f"{_safe(ug.game.name)} ({detail(ug)})" for ug in matches[:cap])
            more = f", and {len(matches) - cap} more" if len(matches) > cap else ""
            direct.append(f"{label} ({len(matches)} total): {items}{more}.")
        else:
            direct.append(f"{label}: none.")

    if detect_subscription(message):
        sub_sources = load_subscription_sources(db, user, [ug.game_id for ug in rows])
        in_sub = [ug for ug in rows if ug.game is not None and ug.game_id in sub_sources]
        in_sub.sort(key=lambda ug: ug.playtime_minutes or 0, reverse=True)
        lines = [f"Owned games currently in a subscription catalog: {len(in_sub)}"
                 + (" (examples, not all):" if in_sub else "")]
        for ug in in_sub[:FILTER_LIST_CAP]:
            labels = ", ".join(subscriptions.LABELS.get(s, s) for s in sub_sources[ug.game_id])
            lines.append(f"- {_safe(ug.game.name)} ({labels}; {ug.status})")
            names.append(_safe(ug.game.name))
            if restricted is not None:
                restricted.add(_safe(ug.game.name))
        blocks.append("\n".join(lines))
        fired.append("subscription")

    topics = topics_so_far(history, rows, wishlist)
    if topics is not None:
        blocks.append(topics[0])
        names.extend(topics[1])
        fired.append("topics_so_far")

    if context_game_ids:
        wanted = set(context_game_ids)
        selected = [ug for ug in rows if ug.game_id in wanted and ug.game is not None]
        if selected:
            blocks.append("Selected games:\n" + "\n".join(f"- {game_fact_lines(ug)}" for ug in selected))
            names.extend(_safe(ug.game.name) for ug in selected)
            fired.append("context_game_ids")

    if asks_for_recommendation(message):
        # Every valid candidate may be named; ten are shown. The filtered
        # block (which lists played games too) is replaced by the candidates.
        platform_values = platform[0] if platform is not None else None
        candidates = recommendation_candidates(
            rows, frozenset(r.game_id for r in resolved), genre=genre, status=status, platform_values=platform_values)
        shown = candidates[:CANDIDATE_CAP]
        lines = [f"- {_safe(ug.game.name)} ({ug.status}, {_fmt_hours(ug.playtime_minutes)})" for ug in shown]
        more = f"\n({len(candidates) - len(shown)} more not shown)" if len(candidates) > len(shown) else ""
        recommendation_block = (
            "Games you could pick next (in your library and not finished or dropped; choose only from this list, "
            "never a game marked played or abandoned):\n" + ("\n".join(lines) if lines else "- none") + more
        )
        filtered_block = None
        restricted = {r.name for r in resolved} | {_safe(ug.game.name) for ug in candidates}
        direct.clear()
        if shown:
            direct.append("You could pick one of these next: " + ", ".join(_safe(ug.game.name) for ug in shown) + ".")
        fired.append("recommendation")
        if not candidates:
            scoped = genre is not None or status is not None or platform is not None
            recommendation_empty = ("Nothing unfinished in your library matches that right now."
                                    if scoped else "Nothing unfinished in your library right now.")
    if filtered_block is not None:
        blocks.append(filtered_block)
    if recommendation_block is not None:
        blocks.append(recommendation_block)

    aggregate_answer = recommendation_empty
    window = detect_time_window(message)
    if window is not None and not resolved and genre is None and platform is None and not _has_extra_request(message):
        aggregate_answer = direct_time_window_answer(window, rows, now or _utcnow())
        fired.append("direct_time_window")
    if genre is not None and platform is None and (not resolved or "history_referent" in fired):
        aggregate_answer = direct_subset_answer(message, genre, history, rows)
        if aggregate_answer is not None:
            fired.append("direct_subset")
    if aggregate_answer is None and not resolved and platform is None:
        top_n = detect_top_n(message) if genre is None else None
        if top_n is not None:
            aggregate_answer = direct_top_n_answer(top_n, rows)
            fired.append("direct_top_n")
        elif genre is None and detect_genres_question(message):
            aggregate_answer = direct_genres_answer(rows)
            fired.append("direct_genres")
    if aggregate_answer is None and resolved and genre is None and platform is None:
        from_history = "history_referent" in fired
        if not from_history or referent_is_unambiguous(history, resolved, rows, wishlist):
            aggregate_answer = direct_title_answer(message, resolved, from_history=from_history)
        if aggregate_answer is not None:
            fired.append("direct_title")
    # One plain aggregate, with no title, filter or earlier turn involved.
    if aggregate_answer is None and genre is None and platform is None and set(fired) <= {"fact_sheet", "filtered_library"}:
        intent = detect_aggregate_intent(message)
        if intent is not None:
            aggregate_answer = direct_aggregate_answer(intent, rows, wishlist)
            fired.append("direct_aggregate")

    # Gift/buy/new picks and the profile are written from the rows, so the
    # count, the exclusions and the facts cannot drift (services/chat_picks).
    from services import chat_picks, chat_questions
    paragraphs = chat_picks.detect_profile_question(message)
    parts = []
    if paragraphs is not None:
        parts.append(chat_picks.profile_answer(rows, paragraphs))
        fired.append("direct_profile")
    chips: tuple = ()
    question = None
    if paragraphs is None and chat_picks.is_fresh_request(message, history, rows):
        question = chat_questions.clarification(rows, message, history, fresh_gift_request=True)
    if question is not None:
        parts.append(question.text)
        chips = question.chips
        fired.append("direct_question")
    else:
        picks = chat_picks.picks_answer(user, db, rows, message, history, with_profile=paragraphs is not None,
                                        thread_id=thread_id)
        if picks is not None:
            parts.append(picks)
            fired.append("direct_picks")
    if not parts and paragraphs is None:
        play_question = chat_questions.play_clarification(rows, message, history)
        if play_question is not None:
            parts.append(play_question.text)
            chips = play_question.chips
            fired.append("direct_question")
    if parts:
        aggregate_answer = "\n\n".join(parts)

    facts_text = "\n\n".join(blocks)
    counts, hours_, ratings = numbers_in(facts_text, names)
    by_name, sheet_hours = hours_by_game(facts_text, names)
    return GroundingContext(
        unrecognised=unrecognised_word,
        facts_text=facts_text,
        known_counts=counts,
        known_hours=hours_,
        known_ratings=ratings,
        injected_names=list(dict.fromkeys(names)),
        direct_answers=direct,
        selectors_fired=fired,
        restricted_names=frozenset(restricted) if restricted is not None else None,
        is_personal=_is_personal(message, fired, history, library_scoped=status is not None or platform is not None),
        aggregate_answer=aggregate_answer,
        chips=chips,
        effective_message=effective_message,
        answer_note=answer_note,
        hours_by_name=by_name,
        sheet_hours=sheet_hours,
    )
