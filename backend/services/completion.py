"""
Real per-game completion signal — how far into a specific game has this
player actually gotten — used to ground "Continue Playing" nudges in
something specific instead of generic filler ("it's been a while!").

Two independent signals, in preference order:
1. Achievement/trophy completion (kind="achievements") — the plain
   unlocked/total percentage, when the game has any achievements at all.
2. HowLongToBeat-based playtime ratio (kind="hltb") — a coarse fallback
   for the real games_no_achievement_system bucket (stats.py already
   tracks this as a real, sizeable case, not an edge case).
3. kind="unknown" when neither signal exists (no achievements, no HLTB
   data, or zero tracked playtime) — the nudge degrades to today's
   playtime+staleness content, with no fabricated progress claim.

No DB access here (same neutral-home reasoning as library_rollup.py) —
callers own their own queries and pass plain values in.
"""
from dataclasses import dataclass
from math import floor
from typing import Optional, Sequence

#: Reuses the two bands recommender/features.py's calculate_implicit_score
#: already uses for achievement_progress (>=0.8, >=0.5) — only the 90%
#: boundary below is genuinely new.
_DEEP_THRESHOLD = 80
_MIDWAY_THRESHOLD = 50
#: The one new number. Not "90% ≈ nearly done" as a general claim (90% of
#: 100 achievements is still 10 remaining) — the prompt this feeds always
#: states the exact remaining count, never just the percentage, so this
#: threshold only has to mark the point below which "you're at the edge"
#: stops being defensible for any plausible achievement count.
_EDGE_OF_DONE_THRESHOLD = 90

#: HLTB main is a wide-spread community median, not a point estimate (the
#: same reasoning llm/ollama_client.py's HOURS_CLAIM_TOLERANCE_RATIO
#: already encodes) — these bands are deliberately coarse, and no
#: percentage is ever derived from this ratio, only two real hour figures.
_HLTB_DEEP_THRESHOLD = 0.6
_HLTB_MIDWAY_THRESHOLD = 0.25


@dataclass(frozen=True)
class CompletionSignal:
    kind: str  # "achievements" | "hltb" | "unknown"
    tier: Optional[str]
    percent: Optional[int]  # plain unlocked/total, floored, never rounded up to 100
    unlocked: Optional[int]
    total: Optional[int]
    remaining: Optional[int]
    hours_played: Optional[float]
    hltb_main_hours: Optional[float]
    hltb_ratio: Optional[float]
    # Populated separately by the caller (a lookup against
    # UserGameAchievement, PR1) via dataclasses.replace(...) — this module
    # stays DB-free, so it has no way to fetch this itself. None whenever
    # that detail hasn't been fetched yet, or the platform/game has none.
    next_locked_achievement_name: Optional[str] = None


_UNKNOWN = CompletionSignal(
    kind="unknown", tier=None, percent=None, unlocked=None, total=None, remaining=None,
    hours_played=None, hltb_main_hours=None, hltb_ratio=None,
)


def _achievement_tier(percent: int) -> str:
    if percent >= 100:
        return "complete"
    if percent >= _EDGE_OF_DONE_THRESHOLD:
        return "edge_of_done"
    if percent >= _DEEP_THRESHOLD:
        return "deep"
    if percent >= _MIDWAY_THRESHOLD:
        return "midway"
    return "early"


def _hltb_tier(ratio: float) -> str:
    if ratio >= 1.0:
        return "past_main_story"
    if ratio >= _HLTB_DEEP_THRESHOLD:
        return "deep"
    if ratio >= _HLTB_MIDWAY_THRESHOLD:
        return "midway"
    return "early"


def completion_signal(
    *,
    playtime_minutes: Optional[int],
    sources: Sequence,
    achievement_count: int,
    achievement_unlocked: int,
    hltb_main: Optional[float],
) -> CompletionSignal:
    hours_played = round(playtime_minutes / 60, 1) if playtime_minutes else 0.0

    # Prefer the single UserGameSource with the largest achievements_total
    # over the (possibly cross-platform-summed) UserGame aggregate columns
    # passed in — stating "23 of 102" for a 51-achievement game owned on
    # two platforms would be a new, self-inflicted false claim. Falls back
    # to the passed-in aggregates when no source has any achievement data.
    unlocked, total = achievement_unlocked, achievement_count
    richest = None
    for source in sources or []:
        source_total = getattr(source, "achievements_total", None) or 0
        richest_total = getattr(richest, "achievements_total", None) or 0 if richest else 0
        if source_total > richest_total:
            richest = source
    if richest is not None and (richest.achievements_total or 0) > 0:
        total = richest.achievements_total
        unlocked = richest.achievements_unlocked or 0

    if total and total > 0:
        # Floor, never round: 199/200 rounds to "100%" under naive
        # rounding, which would tell the user they finished a game they
        # didn't — this line is load-bearing for trustworthiness.
        percent = 100 if unlocked >= total else min(99, floor(unlocked / total * 100))
        return CompletionSignal(
            kind="achievements",
            tier=_achievement_tier(percent),
            percent=percent,
            unlocked=unlocked,
            total=total,
            remaining=max(0, total - unlocked),
            hours_played=hours_played,
            hltb_main_hours=None,
            hltb_ratio=None,
        )

    if playtime_minutes and playtime_minutes > 0 and hltb_main and hltb_main > 0:
        ratio = playtime_minutes / (hltb_main * 60)
        return CompletionSignal(
            kind="hltb",
            tier=_hltb_tier(ratio),
            percent=None,
            unlocked=None,
            total=None,
            remaining=None,
            hours_played=hours_played,
            hltb_main_hours=hltb_main,
            hltb_ratio=round(ratio, 2),
        )

    return _UNKNOWN
