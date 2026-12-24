"""Gift, buy and "something new" answers, and the profile answer
(specs/grounded-chat-picks.md).

Both are written here from the player's own rows, never by the model. A 7B
local model cannot be trusted to count a list, to remember what it already
said, or to know which games the player owns, and each of those failed in the
transcripts this module comes from. Every sentence is a fact from the rows or
a plainly stated gap, so there is nothing for a validator to catch.

When to ask the player a question first lives in services/chat_questions.py;
this module only says whether a message opens a fresh request and applies the
answer (platform, genre) to the list.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Callable, Optional

from sqlalchemy.orm import Session

import platforms as platform_defs
from models import Game, User, UserGame
from services import chat_learning, chat_pick_tracking, chat_questions
from services.chat_grounding import _fmt_date, _fmt_hours, _norm_term, _safe, games_named_in

logger = logging.getLogger(__name__)

NOT_OWNED_LABEL = "not in your library"
DEFAULT_PICK_COUNT = 5
FOLLOW_UP_DEFAULT_MORE = 3
PICK_CAP = 10
#: How many games to ask the ranker for when the player's platform or genre
#: answer is applied after it (the ranker cannot filter by either).
NARROWED_ASK = 80

_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}
_NUM = r"(\d{1,2}|" + "|".join(_NUMBER_WORDS) + r")"

_PICK_INTENT_RE = re.compile(
    r"\bgift(?:ed|ing|s)?\b|\bpresent for me\b"
    r"|\bwhat (?:game )?should i buy\b|\bbuy (?:me )?(?:next|something|a game)\b"
    r"|\bnew games? (?:to (?:buy|get)|for me)\b|\bsomething new\b"
    r"|\bgames? i (?:don'?t|do not) (?:own|have)\b|\boutside (?:of )?my library\b"
    r"|\bnot in my library\b|\bwishlist (?:ideas|suggestions)\b"
    r"|\bpresent for\b|\bto ask for\b|\bask(?:ing)? for\b.{0,30}\bgames?\b"
    r"|\bask(?:ing)? for\b.{0,25}\b(?:birthday|christmas)\b|\b(?:birthday|christmas) (?:gift|present)s?\b",
    re.IGNORECASE,
)
_COUNT_RES = [re.compile(p, re.IGNORECASE) for p in (
    rf"\b(?:top|best)\s+{_NUM}\b",
    rf"\bgive me\s+{_NUM}\b",
    rf"\b{_NUM}\s+(?:games?|ideas?|recommendations?|suggestions?|titles?)\b",
)]
#: A second request in the same message ("which genres do I play most, and
#: what should I buy next?") is the model's, which can answer both.
_OTHER_REQUEST_RE = re.compile(
    r"\b(?:genres?|hours?|how (?:many|much|long)|backlog|most played|highest rated|stats|statistics)\b", re.IGNORECASE)
_ASKED_RE = re.compile(rf"\bi asked(?: for)?\s+{_NUM}\b", re.IGNORECASE)
_MORE_N_RE = re.compile(rf"\b{_NUM}\s+more\b|\bmore\s+{_NUM}\b|\banother\s+{_NUM}\b", re.IGNORECASE)
_OWNED_FEEDBACK_RE = re.compile(r"^\W*i (?:already )?(?:have|own|owned|played|finished)\b", re.IGNORECASE)
#: A follow-up is a short message that starts like one; "tell me more about my
#: backlog" is a new question, not a request for more picks.
FOLLOW_UP_MAX_WORDS = 10
#: Words that may follow "more"/"another" and still leave a plain request for
#: more picks; anything else ("more of my backlog", "more details on Hades")
#: is a new question for the model.
_MORE_TAIL = rf"(?:\s+{_NUM})?(?:\s+(?:games?|picks?|ideas?|suggestions?|recommendations?|titles?|please|of (?:those|these|them)))*\W*$"
_MORE_RE = re.compile(
    rf"^\W*(?:please |ok |ok, )?(?:(?:give|show) me |can i (?:have|get) |i want )?(?:(?:{_NUM}) )?(?:more|another)\b{_MORE_TAIL}",
    re.IGNORECASE)
#: Each opening must be the whole message ("the rest of my RPGs?" and "you are
#: right about Hades" are new questions, not "finish the list").
_FOLLOW_UP_RE = re.compile(
    rf"^\W*(?:i asked(?: for)?\s+{_NUM}\b"
    r"|you(?:'re| are) right\W*$"
    rf"|that(?:'s| is)? (?:only|just)\s+{_NUM}(?:\s+(?:games?|picks?|ideas?|titles?))?\W*$"
    r"|complete (?:the|that) (?:list|top)\W*$|the rest\W*$|keep going\W*$)",
    re.IGNORECASE,
)
#: "you're right, more please": the agreement is not the request. It is
#: dropped only when something follows, so "you're right" alone still means
#: "finish the list" and "you're right about Hades" stays a new question.
_AGREEMENT_RE = re.compile(r"^\W*you(?:'re| are) right\W+(?=\w)", re.IGNORECASE)
#: Words that make "i have X" a question or a plan, not feedback on a pick.
_QUESTION_RE = re.compile(r"\?|\b(?:should|could|would|why|how|which|what|when|whether)\b", re.IGNORECASE)
_FEEDBACK_FILLER = frozenset({
    "and", "the", "in", "it", "them", "both", "too", "also", "already", "played", "finished", "have", "own",
    "owned", "thanks", "thank", "you", "please", "anymore", "either", "of", "those", "that", "this", "one", "all",
})
_NOT_INTERESTED_RE = re.compile(
    r"^\W*(?:i(?:'m| am) )?not interested\b|^\W*no thanks?\b|^\W*i (?:don'?t|do not) (?:want|like)\b|^\W*skip\b",
    re.IGNORECASE)
_PICK_LINE_RE = re.compile(r"^\s*\d+\.\s+(.+?)\s+\(" + NOT_OWNED_LABEL + r"\)", re.IGNORECASE | re.MULTILINE)

#: What the Discover recommender gives: rows with a "game_id", best first.
Candidates = Callable[..., list[dict]]

#: How many times the chat asks the ranker for a gap left by a late check
#: (see picks_answer). Each round asks only for the missing count.
REFILL_ROUNDS = 2
#: Below this many seed games (played or rated with playtime) the ranker has
#: little taste to go on; with none it returns nothing at all
#: (specs/grounded-chat-picks.md, "Cold start").
COLD_START_SEEDS = 3


def discover_candidates(user: User, db: Session, n: int, exclude_game_ids: frozenset = frozenset()) -> list[dict]:
    """Games outside the library, best match first. Any failure of the
    recommender (no catalog, no model) is an empty list, never an error in the
    chat."""
    try:
        from recommender.hybrid import generate_discover_recommendations
        return generate_discover_recommendations(user, db, n=n, exclude_game_ids=exclude_game_ids)
    except Exception:  # noqa: BLE001 - the chat must answer even if the recommender cannot
        logger.warning("[llm] chat_picks discover_failed", exc_info=True)
        return []


def cold_start_candidates(user: User, db: Session, n: int, exclude_game_ids: frozenset = frozenset()) -> list[dict]:
    """Games outside the library for a player with nothing played, where the
    ranker has no taste to rank by. Genres already in the library come first,
    then everything else, each group best IGDB rating first. Uses the same
    candidate pool as Discover, so dismissed, hidden and edition-of-owned
    games stay out. Any failure is an empty list, like `discover_candidates`."""
    try:
        from recommender.hybrid import get_discover_candidate_game_ids
        ids = get_discover_candidate_game_ids(user, db) - set(exclude_game_ids)
        if not ids:
            return []
        library_genres = {genre for (genres,) in db.query(Game.genres).join(UserGame, UserGame.game_id == Game.id)
                          .filter(UserGame.user_id == user.id, UserGame.hidden.is_(False)).all()
                          for genre in (genres or [])}
        games = db.query(Game).filter(Game.id.in_(ids)).all()
        games.sort(key=lambda g: (not (set(g.genres or []) & library_genres), -(g.igdb_rating or 0), g.name or ""))
        return [{"game_id": g.id, "name": g.name} for g in games[:n]]
    except Exception:  # noqa: BLE001 - the chat must answer even if the catalog cannot be read
        logger.warning("[llm] chat_picks cold_start_failed", exc_info=True)
        db.rollback()
        return []


def _number(token: str) -> int:
    token = token.lower()
    return int(token) if token.isdigit() else _NUMBER_WORDS[token]


def _first_number(patterns, text: str) -> Optional[int]:
    for pattern in patterns:
        match = pattern.search(text)
        if match:
            token = next(g for g in match.groups() if g)
            return _number(token)
    return None


def _assistant_turns(history: Optional[list]) -> list[str]:
    return [t.get("content") or "" for t in history or [] if isinstance(t, dict) and t.get("role") == "assistant"]


def names_already_shown(history: Optional[list]) -> list[str]:
    """Every game a previous picks answer in this thread named, in order."""
    seen: list[str] = []
    for text in _assistant_turns(history):
        for name in _PICK_LINE_RE.findall(text):
            if name not in seen:
                seen.append(name)
    return seen


def _in_pick_thread(history: Optional[list]) -> bool:
    """The last answer was one of our pick lists, or the question just before
    it was a gift/buy/new request (the answer was written by the model)."""
    turns = [t for t in history or [] if isinstance(t, dict)]
    last_assistant = next((i for i in range(len(turns) - 1, -1, -1) if turns[i].get("role") == "assistant"), None)
    if last_assistant is None or last_assistant != len(turns) - 1:
        return False
    if _PICK_LINE_RE.search(turns[last_assistant].get("content") or ""):
        return True
    before = turns[last_assistant - 1] if last_assistant > 0 else None
    return bool(before and before.get("role") == "user" and _PICK_INTENT_RE.search(before.get("content") or ""))


def _original_count(history: Optional[list]) -> Optional[int]:
    for turn in history or []:
        if isinstance(turn, dict) and turn.get("role") == "user":
            text = turn.get("content") or ""
            if _PICK_INTENT_RE.search(text):
                return _first_number(_COUNT_RES, text)
    return None


@dataclass(frozen=True)
class PickRequest:
    total: int          # how many games the answer must list
    keep: tuple         # earlier picks kept at the top (completing a short list)
    exclude: tuple      # every game already named in the thread
    requested: int = 0  # what the player asked for, before the cap
    feedback: Optional["PickFeedback"] = None  # "i already have X" / "not interested in X"


@dataclass(frozen=True)
class PickFeedback:
    """What the player said about picks already shown: they own them
    ("owned") or do not want them ("not_interested")."""
    kind: str
    names: tuple


def detect_pick_feedback(message: str, shown: list) -> Optional[PickFeedback]:
    """Feedback on earlier picks, when the message names at least one of them.
    A question or a plan ("should I start it?") is not feedback."""
    text = (message or "").replace("\u2019", "'")
    if _QUESTION_RE.search(text):
        return None
    if _OWNED_FEEDBACK_RE.search(text):
        kind = "owned"
    elif _NOT_INTERESTED_RE.search(text):
        kind = "not_interested"
    else:
        return None
    phrase = _OWNED_FEEDBACK_RE.search(text) or _NOT_INTERESTED_RE.search(text)
    remainder = _norm_term(text[phrase.end():])
    names = tuple(n for n in shown if _norm_term(n) in remainder)
    if not names:
        return None
    # Only the phrase, the names and filler: "skip to Hades" or "i don't want
    # to wait, tell me more about Hades" are new questions, not feedback.
    for name in sorted(names, key=len, reverse=True):
        remainder = remainder.replace(_norm_term(name), " ")
    leftover = set(re.sub(r"[^a-z0-9 ]", " ", remainder).split())
    return PickFeedback(kind, names) if leftover <= _FEEDBACK_FILLER else None


def is_fresh_request(message: str, history: Optional[list], rows: Optional[list] = None) -> bool:
    """The message opens a new gift, buy or "something new" request: it says
    so itself, nothing was listed yet in the thread, and it is not feedback or
    a follow-up. Only such a request can get a clarifying question."""
    text = (message or "").replace("\u2019", "'")
    if not _PICK_INTENT_RE.search(text) or _OTHER_REQUEST_RE.search(text) or names_already_shown(history):
        return False
    request = detect_pick_request(message, history, rows)
    return request is not None and not request.keep and request.feedback is None


def _capped(count: int, **kw) -> "PickRequest":
    return PickRequest(total=min(count, PICK_CAP), requested=count, **kw)


def detect_pick_request(message: str, history: Optional[list], rows: Optional[list] = None,
                        *, with_profile: bool = False) -> Optional[PickRequest]:
    """`rows` lets "i already have <game>" be told from "i have 3 hours a week":
    only a message that names an owned game counts. `with_profile` is a message
    that also asks for the profile, whose genre and hour words are answered by
    the profile itself."""
    text = (message or "").replace("\u2019", "'")
    shown = names_already_shown(history)
    short = len(text.split()) <= FOLLOW_UP_MAX_WORDS
    if short and _in_pick_thread(history) and not _PICK_INTENT_RE.search(text):
        request_text = _AGREEMENT_RE.sub("", text)
        asked = _ASKED_RE.search(request_text) if _FOLLOW_UP_RE.search(request_text) else None
        more = _MORE_N_RE.search(request_text) if _MORE_RE.search(request_text) else None
        total_before = _original_count(history) or len(shown) or DEFAULT_PICK_COUNT
        if asked:
            total = _number(asked.group(1))
            return _capped(total, keep=tuple(shown[:min(total, PICK_CAP)]), exclude=tuple(shown))
        if more:
            return _capped(_number(next(g for g in more.groups() if g)), keep=(), exclude=tuple(shown))
        feedback = detect_pick_feedback(text, shown)
        if feedback is not None:
            # A pick the player owns or does not want: drop it, refill the list.
            kept = tuple(n for n in shown if n not in feedback.names)
            return _capped(total_before, keep=kept, exclude=tuple(shown), feedback=feedback)
        if _OWNED_FEEDBACK_RE.search(text) and not _QUESTION_RE.search(text) and rows and games_named_in(text, rows):
            # "i already have X": drop what the message names, then refill the list.
            lowered = _norm_term(text)
            kept = tuple(n for n in shown if _norm_term(n) not in lowered)
            return _capped(total_before, keep=kept, exclude=tuple(shown))
        if _MORE_RE.search(request_text):
            return _capped(FOLLOW_UP_DEFAULT_MORE, keep=(), exclude=tuple(shown))
        if _FOLLOW_UP_RE.search(text):
            # "you're right": finish the list that was asked for.
            return _capped(total_before, keep=tuple(shown[:min(total_before, PICK_CAP)]), exclude=tuple(shown))
    if _PICK_INTENT_RE.search(text) and (with_profile or not _OTHER_REQUEST_RE.search(text)):
        count = _first_number(_COUNT_RES, text) or DEFAULT_PICK_COUNT
        return _capped(count, keep=(), exclude=tuple(shown))
    return None


# ── Reasons, from the player's own rows ────────────────────────────────────

@dataclass
class _GenreFact:
    minutes: int
    games: list


def _genre_facts(rows: list[UserGame]) -> dict[str, _GenreFact]:
    facts: dict[str, _GenreFact] = {}
    for ug in rows:
        if ug.game is None:
            continue
        for genre in ug.game.genres or []:
            fact = facts.setdefault(genre, _GenreFact(0, []))
            fact.minutes += ug.playtime_minutes or 0
            fact.games.append(ug)
    return facts


def _closest_owned(fact: _GenreFact) -> Optional[UserGame]:
    played = [ug for ug in fact.games if (ug.playtime_minutes or 0) > 0]
    if not played:
        return None
    return max(played, key=lambda ug: (ug.playtime_minutes or 0, _safe(ug.game.name).lower()))


@dataclass(frozen=True)
class RankerReason:
    """What the ranker's own explanation says about one pick (the comparison
    the Discover "why you'd like this" cites, and its match strength)."""
    seed_game_id: Optional[int]
    comparison: Optional[str]  # "strong", "weak" or "ungrounded"
    strength: Optional[float]  # 0-100


@dataclass(frozen=True)
class _UserFit:
    """Per-user inputs of the match strength, read once per answer."""
    average_playtime_hours: Optional[float]
    questionnaire: Optional[dict]


def _user_fit(user: User, db: Session) -> _UserFit:
    from sqlalchemy import func

    from models import UserProfile
    average = db.query(func.avg(UserGame.playtime_minutes)).filter(
        UserGame.user_id == user.id, UserGame.playtime_minutes > 0).scalar()
    profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    return _UserFit(float(average) / 60.0 if average else None,
                    profile.questionnaire_responses if profile else None)


def ranker_reason(user: User, db: Session, game: Game, fit: Optional[_UserFit] = None,
                  seed_ids: Optional[list] = None) -> Optional[RankerReason]:
    """The ranker's closest library game for `game`, how good that comparison
    is, and the strength Discover cards show. `fit` and `seed_ids` are the
    per-user parts, passed in so a list of picks reads them once."""
    from recommender.features import calculate_questionnaire_match_score
    from recommender.hybrid import get_seed_game_ids, top_similar_seed_and_strength
    from recommender.rec_strength import calculate_strength_score

    fit = fit or _user_fit(user, db)
    seed_ids = get_seed_game_ids(user, db) if seed_ids is None else seed_ids
    seed_id, comparison = top_similar_seed_and_strength(db, game.id, seed_ids)
    strength, _ = calculate_strength_score(
        igdb_rating=game.igdb_rating,
        sentiment_score=game.review_sentiment_score,
        hltb_main=game.hltb_main,
        user_avg_playtime=fit.average_playtime_hours,
        questionnaire_match=calculate_questionnaire_match_score(
            fit.questionnaire, game.genres, game.themes, game.game_modes,
            game_hltb_main=game.hltb_main, game_steam_tags=game.steam_tags,
        ),
    )
    return RankerReason(seed_id, comparison, strength)


def _shared_ranker_inputs(user: User, db: Session) -> tuple:
    """The per-user parts of every pick's explanation, read once. Empty when
    they cannot be read: each pick then falls back to reading its own."""
    try:
        from recommender.hybrid import get_seed_game_ids
        return (_user_fit(user, db), get_seed_game_ids(user, db))
    except Exception:  # noqa: BLE001
        logger.warning("[llm] chat_picks ranker_inputs_failed", exc_info=True)
        db.rollback()
        return ()


def _safe_ranker_reason(user: User, db: Session, game: Game, *shared) -> Optional[RankerReason]:
    try:
        return ranker_reason(user, db, game, *shared)
    except Exception:  # noqa: BLE001 - the genre sentence is the fallback
        logger.warning("[llm] chat_picks ranker_reason_failed", exc_info=True)
        # A failed query leaves the session unusable until rolled back; without
        # this every later pick would lose its explanation too.
        db.rollback()
        return None


def _reason(game: Game, genre_facts: dict[str, _GenreFact],
            ranker: Optional[RankerReason] = None, owned: Optional[dict] = None) -> str:
    """The ranker's explanation when it gave one, else the genre sentence.
    "Closest to" is said only for a graded comparison: with no theme data
    ("ungrounded") the ranker could not compare, so nothing is claimed."""
    base = _genre_reason(game, genre_facts)
    seed = (owned or {}).get(ranker.seed_game_id) if ranker else None
    if ranker is not None and ranker.comparison in ("strong", "weak") and seed is not None and seed.game is not None:
        loose = "only a loose match to" if ranker.comparison == "weak" else "closest to"
        mine = f", you rated it {seed.personal_rating}/10" if seed.personal_rating else ""
        base = f"{loose} your {_safe(seed.game.name)} ({_fmt_hours(seed.playtime_minutes)}, {seed.status}{mine})"
        if game.igdb_rating:
            base += f". IGDB rating {game.igdb_rating:.0f}"
        base += "."
    if ranker is not None and ranker.strength is not None:
        # Discover's own label: a quality and preference-fit score, not
        # similarity to the game named above.
        base += f" Strength {ranker.strength:.0f}%."
    return base


def _genre_reason(game: Game, genre_facts: dict[str, _GenreFact]) -> str:
    shared = [g for g in (game.genres or []) if g in genre_facts and genre_facts[g].minutes > 0]
    if not shared:
        rating = f" It has an IGDB rating of {game.igdb_rating:.0f}." if game.igdb_rating else ""
        return ("none of its genres overlap with a game you have played, so this is a wider pick "
                f"rather than a match to your habits.{rating}")
    genre = max(shared, key=lambda g: (genre_facts[g].minutes, g))
    fact = genre_facts[genre]
    closest = _closest_owned(fact)
    text = f"{genre}: you have {_fmt_hours(fact.minutes)} across {len(fact.games)} {genre} games"
    if closest is not None:
        text += f", the closest being {_safe(closest.game.name)} ({_fmt_hours(closest.playtime_minutes)}, {closest.status})"
    rated = [ug.personal_rating for ug in fact.games if ug.personal_rating]
    if rated:
        text += f"; you rated {len(rated)} of {len(fact.games)}, averaging {round(sum(rated) / len(rated), 1):g}/10"
    if game.igdb_rating:
        text += f". IGDB rating {game.igdb_rating:.0f}"
    return text + "."


def _seed_ids(user: User, db: Session) -> list:
    """The games the ranker learns taste from. If they cannot be read the
    ranker's own path is assumed, never the cold one."""
    try:
        from recommender.hybrid import get_seed_game_ids
        return get_seed_game_ids(user, db)
    except Exception:  # noqa: BLE001
        logger.warning("[llm] chat_picks seeds_failed", exc_info=True)
        db.rollback()
        return [0] * COLD_START_SEEDS


def _cold_state(user: User, db: Session, rows: list[UserGame]) -> str:
    """Why the ranker has no taste to go on, so the note says only what is true:
    "empty" (nothing in the library), "hidden" (the only games with play time
    are hidden ones, which never feed taste), "thin" (some play time or a
    played status, but below what the ranker learns from) or "untouched"."""
    if not rows:
        return "empty"
    if any((ug.playtime_minutes or 0) > 0 or ug.status in ("played", "playing") for ug in rows):
        return "thin"
    hidden_played = db.query(UserGame.id).filter(
        UserGame.user_id == user.id, UserGame.hidden.is_(True), UserGame.playtime_minutes > 0).first()
    return "hidden" if hidden_played else "untouched"


_COLD_NOTES = {
    "empty": "Your library is empty, so I can't match your taste. These are well-rated games from the catalog; "
             "suggestions get more personal once you add and play some.",
    "hidden": "The only games with play time in your library are hidden, and hidden games are left out of taste "
              "matching, so I can't match your taste yet.",
    "thin": "None of your games has enough recorded play time to learn from, so I can't match your taste yet.",
    "untouched": "You haven't played any of the games in your library yet, so I can't match your taste.",
}
_COLD_NOTE_TAIL = " suggestions get more personal once you play and rate a few."


def _cold_note(state: str, genre_match: bool) -> str:
    if state == "empty":
        return _COLD_NOTES["empty"]
    lead = "These are well-rated games, starting with genres you already own;" if genre_match else \
        "These are well-rated games;"
    return f"{_COLD_NOTES[state]} {lead}{_COLD_NOTE_TAIL}"


def _cold_reason(game: Game, genre_facts: dict[str, _GenreFact], state: str = "untouched") -> str:
    """Only what is true: the IGDB rating and what the library holds in the
    genre. No similarity, rating of the player's or strength is claimed."""
    rating = f"IGDB rating {game.igdb_rating:.0f}. " if game.igdb_rating else ""
    owned = [g for g in (game.genres or []) if g in genre_facts]
    if state == "empty":
        return f"{rating}Broad pick, not a match to your taste.".strip()
    if owned:
        genre = max(owned, key=lambda g: (len(genre_facts[g].games), g))
        count = len(genre_facts[genre].games)
        mine = f"You own {count} {genre} game{'s' if count != 1 else ''}"
        if state == "untouched":
            mine += ", none played yet"
    else:
        mine = "None of its genres are in your library"
    return f"{rating}{mine}, so this is a broad pick, not a match to your taste."


def _usable(game: Optional[Game], owned_ids: set, owned_names: set, blocked: set, earlier_text: str) -> bool:
    if game is None or game.id in owned_ids:
        return False
    key = _norm_term(_safe(game.name))
    return key not in owned_names and key not in blocked and not (len(key) > 3 and key in earlier_text)


def _track(db: Session, user: User, request: PickRequest, kept: list[Game], chosen: list[Game],
           strengths: Optional[dict] = None, thread_id: Optional[str] = None) -> None:
    """Feed the answer into the learning loop (services/chat_pick_tracking).
    Only the new picks are delivered; kept ones were delivered when first shown."""
    if not chat_learning.is_on(user):
        return  # learning off: nothing about the chat is kept, picks included
    try:
        if request.feedback is not None:
            chat_pick_tracking.record_pick_feedback(db, user, request.feedback.names)
        chat_pick_tracking.record_chat_deliveries(db, user, chosen, first_rank=len(kept) + 1,
                                                 strengths=strengths, thread_id=thread_id)
    except Exception:  # noqa: BLE001 - the answer must never depend on tracking
        logger.warning("[llm] chat_picks tracking_failed", exc_info=True)


def picks_answer(user: User, db: Session, rows: list[UserGame], message: str, history: Optional[list],
                 candidates: Optional[Candidates] = None, *, with_profile: bool = False,
                 thread_id: Optional[str] = None) -> Optional[str]:
    # The player answered a clarifying question: answer the request it was
    # about, narrowed by what they said (services/chat_questions).
    answered = chat_questions.round_answer(history, message, rows)
    narrowing = answered.narrowing if answered else None
    request = detect_pick_request(answered.original if answered else message, history, rows, with_profile=with_profile)
    if request is None:
        return None
    seed_ids = _seed_ids(user, db)
    # With no seed the ranker returns nothing; a library with 1-2 gets a rough
    # ranking and a note saying so.
    cold = not seed_ids
    cold_state = _cold_state(user, db, rows) if cold else ""
    provider = candidates or (cold_start_candidates if cold else discover_candidates)
    owned_ids = {gid for (gid,) in db.query(UserGame.game_id).filter(UserGame.user_id == user.id).all()}
    owned_names = {_norm_term(_safe(ug.game.name)) for ug in rows if ug.game is not None}
    blocked = {_norm_term(n) for n in request.exclude}
    earlier_text = _norm_term(" ".join(_assistant_turns(history)))

    # Kept names come from the browser: one stays only if it is a catalog game
    # that is still not owned; any other is dropped and its place refilled.
    kept: list[Game] = []
    if request.keep:
        by_name = {_norm_term(_safe(g.name)): g for g in db.query(Game).filter(Game.name.in_(list(request.keep))).all()}
        kept = [g for g in (by_name.get(_norm_term(n)) for n in request.keep)
                if _usable(g, owned_ids, owned_names, set(), "")]
    kept_keys = {_norm_term(_safe(g.name)) for g in kept}
    wanted = request.total - len(kept)

    chosen: list[Game] = []
    unknown_platform = 0
    narrows = narrowing is not None and (narrowing.genre is not None or bool(narrowing.platform_needles()))
    if wanted > 0:
        # Exactly the games still missing are asked for, with the games the
        # chat already knows it must skip taken out of the pool up front
        # (specs/grounded-chat-picks.md, "Exact count from the ranker"), so
        # the ranker's own order and diversity decide the list, as in Discover.
        # A late check below (title twins, names in earlier model text) can
        # still reject a game; then only the gap is asked for again.
        skip_ids = set(owned_ids) | {g.id for g in kept}
        if blocked:
            skip_ids |= {g.id for g in db.query(Game).filter(Game.name.in_(list(request.exclude))).all()}
        for _ in range(1 + REFILL_ROUNDS):
            gap = wanted - len(chosen)
            if gap <= 0:
                break
            # A platform or genre answer filters after the ranker, so ask for more.
            asked = NARROWED_ASK if narrows else gap
            ranked = provider(user, db, asked, frozenset(skip_ids))
            ids = [r["game_id"] for r in ranked if r.get("game_id") is not None and r["game_id"] not in skip_ids]
            if not ids:
                break  # the ranker has nothing new: say so below instead of asking again
            games = {g.id: g for g in db.query(Game).filter(Game.id.in_(ids)).all()}
            skip_ids |= set(ids)  # a rejected game is not asked for again
            exhausted = len(ranked) < asked  # fewer than asked for: nothing is left to ask for
            for gid in ids:
                game = games.get(gid)
                if not _usable(game, owned_ids, owned_names, blocked | kept_keys, earlier_text):
                    continue
                if any(_norm_term(_safe(c.name)) == _norm_term(_safe(game.name)) for c in chosen):
                    continue
                if narrows:
                    fits, unknown = chat_questions.narrow_games([game], narrowing)
                    if not fits:
                        continue
                    unknown_platform += unknown
                chosen.append(game)
                if len(chosen) == wanted:
                    break
            if exhausted:
                break

    genre_facts = _genre_facts(rows)
    owned_by_game = {ug.game_id: ug for ug in rows}
    shared = _shared_ranker_inputs(user, db)
    rankers = {g.id: (None if cold else _safe_ranker_reason(user, db, g, *shared)) for g in kept + chosen}
    # The strength shown is the strength saved, so calibration compares
    # outcomes with what the player actually saw.
    # Cold picks are not ranker output; outcomes measured from them would skew
    # calibration, so only the feedback phrase is kept (spec, "Cold start").
    _track(db, user, request, kept, [] if cold else chosen,
           {gid: r.strength for gid, r in rankers.items() if r is not None and r.strength is not None},
           thread_id)
    lines = [(_safe(g.name), _cold_reason(g, genre_facts, cold_state) if cold else _reason(g, genre_facts, rankers[g.id], owned_by_game))
             for g in kept + chosen]
    if not lines:
        return ("I found no games outside your library to suggest right now. The catalog may be empty, "
                "or everything in it is already in your library or already suggested here.")
    notes = []
    if cold:
        picked = [g for g in kept + chosen if set(g.genres or []) & set(genre_facts)]
        notes.append(_cold_note(cold_state, bool(picked)))
    elif len(seed_ids) < COLD_START_SEEDS:
        count = len(seed_ids)
        notes.append(f"I'm going on only {count} game{'s' if count != 1 else ''} you have played, "
                     "so these matches are rough; they sharpen as you play and rate more.")
    if request.requested > request.total:
        notes.append(f"I list at most {PICK_CAP} at a time, so here are {len(lines)} of the {request.requested} you asked for; "
                     "ask for more to continue.")
    elif len(lines) < request.total:
        notes.append(f"I only found {len(lines)} game{'s' if len(lines) != 1 else ''} outside your library that fit, "
                     f"so here {'are' if len(lines) != 1 else 'is'} {len(lines)} instead of {request.total}.")
    body = "\n".join(
        f"{i}. {name} ({NOT_OWNED_LABEL}): {reason}".rstrip(": ") for i, (name, reason) in enumerate(lines, 1)
    )
    answer = ("\n".join(notes) + "\n\n" if notes else "") + body
    if narrowing is not None:
        answer += "\n\n" + chat_questions.assumptions_line(narrowing, unknown_platform)
    return answer


# ── Profile ────────────────────────────────────────────────────────────────

_PROFILE_RE = re.compile(
    r"\b(?:game|gaming|player) profile\b|\bhow do you see (?:me|my)\b|\bdescribe (?:me|my (?:games|library|taste))\b"
    r"|\bwhat (?:kind|type) of (?:gamer|player) am i\b|\bsummari[sz]e my (?:library|games)\b",
    re.IGNORECASE,
)
_PARAGRAPHS_RE = re.compile(rf"\b(?:(at least)\s+)?{_NUM}\s+paragraphs?\b", re.IGNORECASE)
DEFAULT_PROFILE_PARAGRAPHS = 2
PROFILE_PARAGRAPH_CAP = 8


def detect_profile_question(message: str) -> Optional[int]:
    """The paragraph count asked for, or None when this is not a profile question."""
    if not _PROFILE_RE.search(message or ""):
        return None
    match = _PARAGRAPHS_RE.search(message or "")
    if not match:
        return DEFAULT_PROFILE_PARAGRAPHS
    return min(_number(match.group(2)), PROFILE_PARAGRAPH_CAP)


def _join(items: list[str]) -> str:
    return ", ".join(items[:-1]) + f" and {items[-1]}" if len(items) > 1 else (items[0] if items else "")


def _profile_sections(rows: list[UserGame]) -> list[str]:
    rows = [ug for ug in rows if ug.game is not None]
    total = len(rows)
    minutes = sum(ug.playtime_minutes or 0 for ug in rows)
    played_any = [ug for ug in rows if (ug.playtime_minutes or 0) > 0]
    sections: list[str] = []

    top = sorted(played_any, key=lambda ug: (-(ug.playtime_minutes or 0), _safe(ug.game.name).lower()))[:3]
    text = f"You own {total} games and have logged {_fmt_hours(minutes)} in total; {len(played_any)} of them have any playtime and {total - len(played_any)} have none."
    if top:
        text += " Your most played are " + _join([f"{_safe(ug.game.name)} ({_fmt_hours(ug.playtime_minutes)}, {ug.status})" for ug in top]) + "."
    sections.append(text)

    genres = sorted(((g, f) for g, f in _genre_facts(rows).items() if f.minutes > 0), key=lambda kv: (-kv[1].minutes, kv[0]))[:3]
    if genres:
        text = "By hours, your time goes to " + _join([f"{g} ({_fmt_hours(f.minutes)} across {len(f.games)} games)" for g, f in genres]) + "."
        text += " A game with several genres counts toward each, so these hours can add up to more than the total."
        themes: dict[str, int] = {}
        for ug in played_any:
            for theme in ug.game.themes or []:
                themes[theme] = themes.get(theme, 0) + (ug.playtime_minutes or 0)
        top_themes = sorted(themes.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
        if top_themes:
            text += " The themes with the most hours are " + _join([f"{t} ({_fmt_hours(m)})" for t, m in top_themes]) + "."
        sections.append(text)

    counts = {s: sum(1 for ug in rows if ug.status == s) for s in ("backlog", "playing", "paused", "played", "abandoned")}
    text = (f"By status: {counts['backlog']} in the backlog, {counts['playing']} playing, {counts['paused']} paused, "
            f"{counts['played']} played and {counts['abandoned']} abandoned.")
    backlog_genres: dict[str, int] = {}
    for ug in rows:
        if ug.status == "backlog":
            for genre in ug.game.genres or []:
                backlog_genres[genre] = backlog_genres.get(genre, 0) + 1
    top_backlog = sorted(backlog_genres.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    if top_backlog:
        text += " The biggest backlog genres are " + _join([f"{g} ({n})" for g, n in top_backlog]) + "."
    sections.append(text)

    rated = [ug for ug in rows if ug.personal_rating is not None]
    text = ""
    if rated:
        best = max(rated, key=lambda ug: (ug.personal_rating, ug.playtime_minutes or 0))
        text = f"You have rated {len(rated)} of {total} games; the highest is {_safe(best.game.name)} at {best.personal_rating}/10."
    else:
        text = "You have not rated any games yet, so I cannot say which ones you rate highest."
    recent = sorted((ug for ug in rows if ug.last_played is not None), key=lambda ug: ug.last_played, reverse=True)[:3]
    if recent:
        text += " Most recently played: " + _join([f"{_safe(ug.game.name)} on {_fmt_date(ug.last_played)}" for ug in recent]) + "."
    else:
        text += " No game has a last-played date yet."
    sections.append(text)

    by_platform: dict[str, int] = {}
    for ug in rows:
        for platform in ug.platforms:
            by_platform[platform] = by_platform.get(platform, 0) + 1
    if by_platform:
        ordered = sorted(by_platform.items(), key=lambda kv: (-kv[1], kv[0]))
        sections.append("By platform: " + _join([f"{platform_defs.label(p)} ({n})" for p, n in ordered]) + ".")

    sections.append(
        "What I cannot tell from this data: when you play, what mood you play in, or why you pick a game. "
        "Only hours, status, ratings, genres and last-played dates are recorded, so I leave those out."
    )
    return sections


def profile_answer(rows: list[UserGame], paragraphs: int) -> str:
    rows = [ug for ug in rows if ug.game is not None]
    if not rows:
        return "You have no games in your library yet, so there is no profile to describe. Sync a platform or add a game first."
    sections = _profile_sections(rows)
    if paragraphs >= len(sections):
        return "\n\n".join(sections)
    # Fewer paragraphs than facts: group neighbouring sections, never drop one.
    size, extra = divmod(len(sections), paragraphs)
    out, start = [], 0
    for i in range(paragraphs):
        end = start + size + (1 if i < extra else 0)
        out.append(" ".join(sections[start:end]))
        start = end
    return "\n\n".join(out)
