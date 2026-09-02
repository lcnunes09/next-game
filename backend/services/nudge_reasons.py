"""
Deterministic "reasons to pick this back up" for the Continue Playing nudge.

Round 3 of the grounded-nudge work (specs/enhanced-recommendations.md,
Phase 7). Until now the local 7B model was handed raw facts — genres,
tags, a description snippet, a rating line, review quotes, the player's
own taste_description — and asked to "argue why". Confirmed live, it
produced filler ("rich narrative and endless possibilities") and parroted
the taste_description's own adjectives back as if they described the
game. The reasoning now happens here, in Python, against real data; the
model's only job is to phrase the top few reasons in a friendly voice.

DB-free by design, same convention as services/completion.py: the caller
(recommender/nudge_inputs.py) gathers everything from the database and
passes plain values in. Every reason carries the numbers and trait words
it licenses, so the existing grounding guards in llm/ollama_client.py
(Tier A cross-attribution, Tier A2 taste-only traits, Tier B numeric
claims) can verify the model's output against exactly what it was given.

Hard rule inherited from the previous rounds and preserved here: a
comparison game's hours are never a reason to return to a different one.
ComparisonSeed deliberately has no hours field at all.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional, Sequence

MAX_NUDGE_REASONS = 3

# A rating backed by fewer votes than this isn't a settled verdict (same
# floor _nudge_quality_line used before this module existed).
RATING_COUNT_FLOOR = 10
# rec_strength.py's own ladders, reused rather than reinvented.
RATING_STRONG = 85
RATING_STRONG_COUNT = 50
RATING_GOOD = 70
RATING_LEAN = 60
RATING_WARN = 50
RATING_WARN_HARD = 40
SENTIMENT_STRONG = 0.5
SENTIMENT_LEAN = 0.2
SENTIMENT_WARN = -0.1
SENTIMENT_WARN_HARD = -0.3

SHORT_STORY_HOURS = 6.0
LENGTH_FIT_MIN_RATIO = 0.5
LENGTH_FIT_MAX_RATIO = 1.5
# Past this share of the main story's length already played, the story's
# length is no longer a reason to return (see _length_reason).
LENGTH_ALREADY_PLAYED_RATIO = 0.75
HLTB_MIDWAY_RATIO = 0.25

BARELY_STARTED_MINUTES = 60

REVIEW_QUOTE_MIN_CHARS = 30
REVIEW_QUOTE_MAX_CHARS = 140
PREMISE_MAX_CHARS = 200

# Too broad to be a reason on their own — "it shares Adventure with X" says
# nothing. Used only when nothing more specific exists.
GENERIC_TRAITS = frozenset({"adventure", "indie", "action"})

# q1 is never read by calculate_questionnaire_match_score (features.py) —
# this is the first place the player's stated gameplay preference reaches
# anything, matched against real player-voted Steam tags.
_Q1_TAG_MATCHES = {
    "Story-driven and narrative-focused": ({"story rich", "narrative"}, "story-driven games"),
    "Exploration and discovery": ({"exploration", "open world"}, "exploration and discovery"),
    "Casual and relaxing": ({"casual", "relaxing"}, "something relaxing"),
    "Strategic and tactical": ({"strategy", "tactical", "turn-based tactics"}, "strategic play"),
    "Competitive and skill-based": ({"competitive", "difficult"}, "a real challenge"),
}


def _norm(term: str) -> str:
    return term.replace("-", " ").strip().lower()


@dataclass(frozen=True)
class ComparisonSeed:
    """One strong "closest match" from the player's own library. No hours
    field, on purpose — see the module docstring."""
    name: str
    shared_genres: tuple = ()
    shared_themes: tuple = ()
    shared_tags: tuple = ()
    is_favorite: bool = False
    finished: bool = False
    personal_rating: Optional[int] = None
    is_top_played: bool = False
    blended_score: float = 0.0


@dataclass(frozen=True)
class ReviewQuote:
    text: str
    voted_up: bool = True


@dataclass(frozen=True)
class NudgeReason:
    kind: str        # taste_match | progress | questionnaire | quality | quality_warning | length_fit | review | premise | barely_started
    priority: int    # lower = stronger
    text: str        # a complete sentence — the exact line the model is told to state
    chip: Optional[str] = None
    known_percentages: frozenset = frozenset()
    known_hours: frozenset = frozenset()
    known_counts: frozenset = frozenset()
    given_terms: frozenset = frozenset()   # normalized trait words this reason licenses (Tier A2)
    named_game: Optional[str] = None       # comparison game named in the text (Tier A)


# ── Individual reason builders ────────────────────────────────────────────

def _progress_reason(completion, playtime_minutes: int) -> Optional[NudgeReason]:
    if completion is None or completion.kind == "unknown":
        if (playtime_minutes or 0) < BARELY_STARTED_MINUTES:
            return NudgeReason(kind="barely_started", priority=90, text="You barely opened it.")
        return None
    tier = completion.tier
    if completion.kind == "achievements":
        # Achievement progress is never a reason. User, verbatim: "the
        # games are focusing in achievement completion, and I don't want
        # that AT ALL. it's about 'why I should come back to finish'". An
        # achievement percentage says nothing about how much of the GAME
        # is left, and a game can be finished at 82% — so the case is made
        # from what the game is (the other reasons), and the card offers
        # "Finished it? Mark as played" instead. No percentage or count is
        # ever licensed here; Tier B drops any the model invents.
        if (playtime_minutes or 0) < BARELY_STARTED_MINUTES:
            return NudgeReason(kind="barely_started", priority=90, text="You barely opened it.")
        return None
    # kind == "hltb" — the story itself, not a checklist: "roughly Xh of
    # the main story to go" is exactly "why come back to finish".
    if tier == "past_main_story":
        return NudgeReason(
            kind="progress", priority=30,
            text="You've already put in more time than the typical main story takes.",
            chip="Past the main story",
        )
    if completion.hltb_ratio is not None and completion.hltb_ratio >= HLTB_MIDWAY_RATIO:
        played = completion.hours_played
        hltb = completion.hltb_main_hours
        left = max(1, round(hltb - played))
        return NudgeReason(
            kind="progress", priority=15,
            text=f"You've played about {played}h of a ~{hltb}h main story — roughly {left}h to go.",
            chip=f"~{left}h to go",
            known_hours=frozenset({float(played), float(hltb), float(left)}),
        )
    if (playtime_minutes or 0) < BARELY_STARTED_MINUTES:
        return NudgeReason(kind="barely_started", priority=90, text="You barely opened it.")
    return None


def _seed_rank(seed: ComparisonSeed) -> tuple:
    if seed.is_favorite:
        rel = 0
    elif seed.finished:
        rel = 1
    elif seed.personal_rating is not None and seed.personal_rating >= 7:
        rel = 2
    elif seed.is_top_played:
        rel = 3
    else:
        rel = 4
    return (rel, -seed.blended_score)


def _seed_relationship(seed: ComparisonSeed) -> str:
    if seed.is_favorite:
        return "one of your favorites"
    if seed.finished:
        return "a game you finished"
    if seed.personal_rating is not None and seed.personal_rating >= 7:
        return "a game you rated highly"
    if seed.is_top_played:
        return "one of the games you've spent the most time in"
    # Only reachable for a seed that cleared nudge_inputs' meaningful-
    # relationship bar (real hours in it) — never a game they opened once.
    return "a game you've put real time into"


def _pick_traits(seed: ComparisonSeed, limit: int = 2) -> list[str]:
    specific = [t for t in seed.shared_themes if _norm(t) not in GENERIC_TRAITS]
    specific += [t for t in seed.shared_tags if _norm(t) not in GENERIC_TRAITS and _norm(t) not in {_norm(x) for x in specific}]
    specific += [t for t in seed.shared_genres if _norm(t) not in GENERIC_TRAITS and _norm(t) not in {_norm(x) for x in specific}]
    if not specific:
        specific = list(seed.shared_themes) + [g for g in seed.shared_genres if g not in seed.shared_themes]
    return specific[:limit]


def _join(traits: Sequence[str]) -> str:
    return " and ".join(traits)


def _taste_match_reason(comparisons: Sequence[ComparisonSeed]) -> Optional[NudgeReason]:
    if not comparisons:
        return None
    seed = sorted(comparisons, key=_seed_rank)[0]
    traits = _pick_traits(seed)
    if not traits:
        return None
    return NudgeReason(
        kind="taste_match", priority=10,
        text=f"It shares {_join(traits)} with {seed.name}, {_seed_relationship(seed)}.",
        chip=f"Like {seed.name}: {' + '.join(traits)}",
        given_terms=frozenset(_norm(t) for t in traits),
        named_game=seed.name,
    )


def _quality_reasons(igdb_rating, igdb_rating_count, review_sentiment) -> tuple[Optional[NudgeReason], Optional[NudgeReason]]:
    """(positive quality reason or None, warning or None)."""
    rating = None
    if igdb_rating is not None and (igdb_rating_count or 0) >= RATING_COUNT_FLOOR:
        rating = round(igdb_rating)
    sentiment = review_sentiment
    pct = frozenset({float(rating)}) if rating is not None else frozenset()

    # Warning first — it's independent of the positive path and always kept.
    warning = None
    if (rating is not None and rating < RATING_WARN) or (sentiment is not None and sentiment < SENTIMENT_WARN):
        harsh = (rating is not None and rating < RATING_WARN_HARD) or (sentiment is not None and sentiment < SENTIMENT_WARN_HARD)
        tone = "mixed-to-negative" if harsh else "mixed"
        suffix = f" ({rating}/100 on IGDB)" if rating is not None else ""
        warning = NudgeReason(
            kind="quality_warning", priority=25,
            text=f"Fair warning: reviews are {tone} on it{suffix} — go in knowing that.",
            chip="Mixed reviews", known_percentages=pct,
        )
        return None, warning

    if rating is not None and rating >= RATING_STRONG and (igdb_rating_count or 0) >= RATING_STRONG_COUNT:
        text = f"It's rated {rating}/100 on IGDB"
        if sentiment is not None and sentiment >= SENTIMENT_STRONG:
            # Two claims, two sources — kept as separate clauses; confirmed
            # live the model merged "on IGDB and Steam reviewers are
            # positive" into "86/100 from both IGDB and Steam".
            text += ", and separately, Steam reviews are overwhelmingly positive"
        return NudgeReason(kind="quality", priority=11, text=text + ".", chip=f"{rating}/100", known_percentages=pct), None
    if rating is not None and rating >= RATING_GOOD:
        return NudgeReason(kind="quality", priority=20, text=f"It's a solid {rating}/100 on IGDB.", chip=f"{rating}/100", known_percentages=pct), None
    if sentiment is not None and sentiment >= SENTIMENT_STRONG:
        return NudgeReason(kind="quality", priority=20, text="Steam reviewers are overwhelmingly positive about it.", chip="Loved on Steam"), None
    if rating is not None and rating >= RATING_LEAN and sentiment is not None and sentiment >= SENTIMENT_LEAN:
        return NudgeReason(kind="quality", priority=20, text=f"Reviews lean positive on it ({rating}/100 on IGDB).", chip=f"{rating}/100", known_percentages=pct), None
    return None, None


def _questionnaire_reason(questionnaire: Optional[dict], genres, themes, descriptor_tags) -> Optional[NudgeReason]:
    if not questionnaire:
        return None
    tag_norms = {_norm(t): t for t in descriptor_tags or []}
    q1 = questionnaire.get("q1_gameplay_preference") or []
    if isinstance(q1, str):
        q1 = [q1]
    for answer in q1:
        wanted, phrase = _Q1_TAG_MATCHES.get(answer, (set(), ""))
        for w in wanted:
            if w in tag_norms:
                tag = tag_norms[w]
                return NudgeReason(
                    kind="questionnaire", priority=12,
                    text=f'You said you look for {phrase}, and players tag it "{tag}".',
                    chip=tag, given_terms=frozenset({_norm(tag)}),
                )
    # Stored q5/q6 values are IGDB vocabulary (features.py:332-335) — match
    # on the stored strings, never on the questionnaire's option labels.
    fav_themes = {_norm(t): t for t in questionnaire.get("q6_themes") or []}
    fav_genres = {_norm(g): g for g in questionnaire.get("q5_genres") or []}
    picks: list[str] = []
    for t in themes or []:
        if _norm(t) in fav_themes and _norm(t) not in GENERIC_TRAITS:
            picks.append(t)
    for g in genres or []:
        if _norm(g) in fav_genres and _norm(g) not in GENERIC_TRAITS and _norm(g) not in {_norm(p) for p in picks}:
            picks.append(g)
    picks = picks[:2]
    if not picks:
        return None
    return NudgeReason(
        kind="questionnaire", priority=12,
        text=f"It's built around {_join(picks)}, which you picked as favorites.",
        chip=" + ".join(picks), given_terms=frozenset(_norm(p) for p in picks),
    )


def _length_reason(hltb_main, user_avg_playtime_hours, tier, playtime_minutes: int = 0) -> Optional[NudgeReason]:
    if not hltb_main or hltb_main <= 0:
        return None
    # Confirmed live: Hollow Knight, 89h played against a ~27h main story,
    # got "At ~27h, it's about the length of games you usually finish" —
    # which the model turned into "plenty left to explore". Once they've
    # already played most of the main story's length, its length is no
    # longer a reason for anything.
    if (playtime_minutes or 0) / 60.0 >= hltb_main * LENGTH_ALREADY_PLAYED_RATIO:
        return None
    h = round(hltb_main)
    hours = frozenset({float(h)})
    if hltb_main <= SHORT_STORY_HOURS and tier in (None, "early", "midway"):
        return NudgeReason(
            kind="length_fit", priority=14,
            text=f"Its main story is only ~{h}h — you could finish it in an evening or two.",
            chip=f"~{h}h story", known_hours=hours,
        )
    if user_avg_playtime_hours:
        ratio = hltb_main / max(user_avg_playtime_hours, 1.0)
        if LENGTH_FIT_MIN_RATIO <= ratio <= LENGTH_FIT_MAX_RATIO:
            return NudgeReason(
                kind="length_fit", priority=22,
                text=f"At ~{h}h, it's about the length of games you usually finish.",
                chip=f"~{h}h story", known_hours=hours,
            )
    return None


def _review_reason(best_review: Optional[ReviewQuote]) -> Optional[NudgeReason]:
    if best_review is None or not best_review.voted_up:
        return None
    text = trim_quote(best_review.text)
    if text is None:
        return None
    return NudgeReason(kind="review", priority=18, text=f'One Steam reviewer put it this way: "{text}"')


def trim_quote(text: str) -> Optional[str]:
    """First sentence(s) of a review that fit REVIEW_QUOTE_MAX_CHARS, cut at
    a sentence end; None if too short, too long, or it contains a digit
    (a reviewer's own hours/scores are numbers the guards can't license)."""
    if not text:
        return None
    cleaned = " ".join(text.split())
    if re.search(r"\d", cleaned):
        return None
    if len(cleaned) <= REVIEW_QUOTE_MAX_CHARS:
        out = cleaned
    else:
        cut = cleaned[:REVIEW_QUOTE_MAX_CHARS + 1]
        end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        if end < REVIEW_QUOTE_MIN_CHARS:
            return None
        out = cut[: end + 1]
    if len(out) < REVIEW_QUOTE_MIN_CHARS:
        return None
    return out.strip()


def _premise_reason(description: Optional[str]) -> Optional[NudgeReason]:
    if not description:
        return None
    cleaned = " ".join(description.split())
    m = re.match(r"(.+?[.!?])(\s|$)", cleaned)
    first = (m.group(1) if m else cleaned).strip()
    if not first or len(first) > PREMISE_MAX_CHARS:
        return None
    return NudgeReason(kind="premise", priority=40, text=f"What it's about: {first}")


# ── Assembly ──────────────────────────────────────────────────────────────

def build_nudge_reasons(
    *,
    game_name: str,
    genres: Sequence[str],
    themes: Sequence[str],
    descriptor_tags: Sequence[str],
    description: Optional[str],
    igdb_rating: Optional[float],
    igdb_rating_count: Optional[int],
    review_sentiment: Optional[float],
    hltb_main: Optional[float],
    user_avg_playtime_hours: Optional[float],
    completion,
    playtime_minutes: int,
    comparisons: Sequence[ComparisonSeed],
    questionnaire: Optional[dict],
    best_review: Optional[ReviewQuote],
) -> list[NudgeReason]:
    """Top MAX_NUDGE_REASONS reasons, strongest first, never two of the
    same kind; a quality warning is always appended even if it didn't make
    the cut, and never spun into praise."""
    tier = completion.tier if completion is not None else None
    quality, warning = _quality_reasons(igdb_rating, igdb_rating_count, review_sentiment)
    candidates = [
        _progress_reason(completion, playtime_minutes),
        _taste_match_reason(comparisons),
        quality,
        _questionnaire_reason(questionnaire, genres, themes, descriptor_tags),
        _length_reason(hltb_main, user_avg_playtime_hours, tier, playtime_minutes),
        _review_reason(best_review),
    ]
    candidates = [c for c in candidates if c is not None]
    real = [c for c in candidates if c.kind != "barely_started"]
    if len(real) < 2:
        premise = _premise_reason(description)
        if premise is not None:
            candidates.append(premise)

    picked: list[NudgeReason] = []
    seen_kinds: set[str] = set()
    for reason in sorted(candidates, key=lambda r: r.priority):
        if reason.kind in seen_kinds:
            continue
        picked.append(reason)
        seen_kinds.add(reason.kind)
        if len(picked) == MAX_NUDGE_REASONS:
            break
    if warning is not None and "quality_warning" not in seen_kinds:
        picked.append(warning)
    return picked


def licensed_numbers(reasons: Sequence[NudgeReason]) -> tuple[set, set, set]:
    pct: set = set()
    hours: set = set()
    counts: set = set()
    for r in reasons:
        pct |= set(r.known_percentages)
        hours |= set(r.known_hours)
        counts |= set(r.known_counts)
    return pct, hours, counts


def licensed_terms(reasons: Sequence[NudgeReason]) -> set[str]:
    out: set[str] = set()
    for r in reasons:
        out |= set(r.given_terms)
    return out


def _lower_first(text: str) -> str:
    return text[0].lower() + text[1:] if text and not text.startswith("You") else text


def render_nudge_fallback(game_name: str, reasons: Sequence[NudgeReason], *, status: str, staleness_label: str) -> str:
    """Deterministic nudge from the same reasons — used when the model is
    unavailable, when the grounding guards strip everything it wrote, or
    when what survives never names the game. Every number in it is one a
    reason licensed, so it can never state anything the prompt didn't."""
    prefix = "You paused this one deliberately — " if status == "paused" else ""
    if not reasons:
        return f"{prefix}{game_name} has been sitting for {staleness_label}. Worth another look."
    first, rest = reasons[0], list(reasons[1:])
    if first.kind in ("barely_started", "quality_warning"):
        lead = f"{prefix}{game_name} has been sitting for {staleness_label}. {first.text}"
    else:
        lead = f"{prefix}{game_name} is worth picking back up: {_lower_first(first.text)}"
    tail = " ".join(r.text for r in rest)
    return f"{lead} {tail}".strip()
