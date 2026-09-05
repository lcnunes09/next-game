"""
Data-analyst findings from one user's whole library — the backend for the
Insights "Patterns" tab.

Why this exists: the like/dislike breakdown on Feedback History was drawing
bars over 2 verdicts, which reads as a pattern and isn't one. The library
itself (played games, status, playtime, ratings, HowLongToBeat lengths,
last_played) carries far richer, genuinely non-trivial signal — and every
finding here is computed from *that*, per user, with a minimum sample.

Every finding returns one of three honest outcomes (see PatternsRead in
schemas.py): "found" states the pattern; "no_pattern" says there is enough
data and no meaningful signal; "no_data" says what's needed. Headlines are
built from the user's own numbers by these functions, so a different user's
data produces different — still true — sentences. Nothing here is tuned to
one account; the thresholds below are the only knobs, each with its reason.

Pure section builders take plain LibraryRow values (no ORM access), so they
unit-test without a database; `build_patterns` is the one DB-touching
assembler.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session, joinedload

from models import User, UserGame
from schemas import (
    GenreUntouched,
    LengthVsFinishing,
    NeverPlayed,
    PatternBucket,
    PatternGameRef,
    PatternsRead,
    ShelvedPlaying,
)

# ── Thresholds ──────────────────────────────────────────────────────────
#: Five length bands need a real spread of games before a finish-rate
#: difference between the ends means anything.
MIN_PLAYED_FOR_LENGTH = 20
#: The shortest and longest populated bands each need this many games —
#: 71% of 28 is a finding, 100% of 1 is an anecdote.
MIN_PER_END_BUCKET = 3
#: Finish-rate gap (percentage points) between the two ends that counts as
#: a pattern rather than noise on bands of ~3-30 games.
FINISH_GAP_POINTS = 25
#: A rating comparison needs this many rated games in each band compared.
MIN_RATED_PER_BUCKET = 3
#: Average-rating gap between bands worth stating on a 1-10 scale.
RATING_GAP = 1.0
#: Fewer Playing games than this and "mostly shelved" can't be said.
MIN_PLAYING_FOR_SHELVED = 5
#: If at most this share of Playing games was touched in the last 30 days,
#: the list is mostly shelved.
ACTIVE_SHARE_MAX = 0.25
#: Below this many owned games the untouched share is noise.
MIN_OWNED_FOR_NEVER_PLAYED = 20
#: Untouched share of the library that counts as a real backlog pattern.
UNTOUCHED_SHARE_MIN = 0.25
#: A genre needs this many owned games before its untouched % is quoted.
MIN_OWNED_PER_GENRE = 5
#: Named examples per finding — enough to recognize, not a wall.
EXAMPLE_LIMIT = 5

#: (label, lower_hours_inclusive, upper_hours_exclusive, phrase for prose)
LENGTH_BANDS: list[tuple[str, float, float, str]] = [
    ("<5h", 0.0, 5.0, "under 5h"),
    ("5-15h", 5.0, 15.0, "5-15h long"),
    ("15-30h", 15.0, 30.0, "15-30h long"),
    ("30-60h", 30.0, 60.0, "30-60h long"),
    ("60h+", 60.0, float("inf"), "over 60h"),
]

#: (label, max_days_since_last_played exclusive) — None catches the rest.
RECENCY_BANDS: list[tuple[str, Optional[int]]] = [
    ("active", 30),
    ("recent", 90),
    ("stale", 365),
    ("shelved", None),
]


@dataclass(frozen=True)
class LibraryRow:
    """One UserGame ⋈ Game as plain values — what the section builders read."""
    game_id: int
    name: str
    playtime_minutes: int
    status: str
    last_played: Optional[datetime]
    personal_rating: Optional[int]
    hltb_main: Optional[float]
    genres: tuple[str, ...]

    @property
    def hours(self) -> float:
        return self.playtime_minutes / 60.0

    @property
    def played(self) -> bool:
        return self.playtime_minutes > 0

    @property
    def finished(self) -> bool:
        return self.status == "played"


def load_library_rows(user: User, db: Session) -> list[LibraryRow]:
    """Hidden games are excluded — the user took them out of their library
    on purpose, so they shouldn't count as backlog or as shelved."""
    rows = (
        db.query(UserGame)
        .options(joinedload(UserGame.game))
        .filter(UserGame.user_id == user.id, UserGame.hidden.is_(False))
        .all()
    )
    return [
        LibraryRow(
            game_id=ug.game.id,
            name=ug.game.name,
            playtime_minutes=ug.playtime_minutes or 0,
            status=ug.status or "backlog",
            last_played=ug.last_played,
            personal_rating=ug.personal_rating,
            hltb_main=ug.game.hltb_main,
            genres=tuple(ug.game.genres or []),
        )
        for ug in rows
        if ug.game is not None
    ]


def _pct(part: int, whole: int) -> float:
    return round(100.0 * part / whole) if whole else 0.0


def _avg(values: list[float]) -> Optional[float]:
    return round(sum(values) / len(values), 1) if values else None


# ── 1. Length vs. finishing ─────────────────────────────────────────────

def _length_band(hours: float) -> tuple[str, str]:
    for label, lo, hi, phrase in LENGTH_BANDS:
        if lo <= hours < hi:
            return label, phrase
    return LENGTH_BANDS[-1][0], LENGTH_BANDS[-1][3]


def length_vs_finishing(rows: list[LibraryRow]) -> LengthVsFinishing:
    eligible = [r for r in rows if r.played and r.hltb_main is not None and r.hltb_main > 0]
    if len(eligible) < MIN_PLAYED_FOR_LENGTH:
        return LengthVsFinishing(
            status="no_data",
            headline="Not enough played games with a known length yet.",
            note=(
                f"Play at least {MIN_PLAYED_FOR_LENGTH} games that HowLongToBeat has a "
                f"time for ({len(eligible)} so far) to see whether length changes "
                "whether you finish."
            ),
        )

    by_band: dict[str, list[LibraryRow]] = {label: [] for label, *_ in LENGTH_BANDS}
    for r in eligible:
        label, _ = _length_band(r.hltb_main)  # type: ignore[arg-type]
        by_band[label].append(r)

    buckets: list[PatternBucket] = []
    for label, *_ in LENGTH_BANDS:
        games = by_band[label]
        if not games:
            continue
        finished = sum(1 for g in games if g.finished)
        ratings = [float(g.personal_rating) for g in games if g.personal_rating is not None]
        buckets.append(
            PatternBucket(
                label=label,
                games=len(games),
                hours=round(sum(g.hours for g in games), 1),
                finished=finished,
                finished_pct=_pct(finished, len(games)),
                avg_rating=_avg(ratings) if len(ratings) >= MIN_RATED_PER_BUCKET else None,
            )
        )

    populated = [b for b in buckets if b.games >= MIN_PER_END_BUCKET]
    if len(populated) < 2:
        return LengthVsFinishing(
            status="no_data",
            headline="Your played games are mostly one length.",
            note=(
                f"At least {MIN_PER_END_BUCKET} played games are needed in both a short "
                "and a long length band to compare them."
            ),
            buckets=buckets,
        )

    short, long = populated[0], populated[-1]
    phrases = {label: phrase for label, _, _, phrase in LENGTH_BANDS}
    gap = (short.finished_pct or 0) - (long.finished_pct or 0)

    # Rating trend: compare the shortest and the longest bands that each
    # have enough *rated* games — not necessarily the same bands as the
    # finish-rate ends (a 60h+ band is often played but rarely rated).
    rated = [b for b in buckets if b.avg_rating is not None]
    rating_sentence = ""
    if len(rated) >= 2:
        r_short, r_long = rated[0], rated[-1]
        if (r_long.avg_rating or 0) - (r_short.avg_rating or 0) >= RATING_GAP:
            rating_sentence = (
                f" The longer games you do finish are the ones you rate highest "
                f"({r_long.avg_rating:.1f} for {phrases[r_long.label]} vs "
                f"{r_short.avg_rating:.1f} for {phrases[r_short.label]})."
            )
        elif (r_short.avg_rating or 0) - (r_long.avg_rating or 0) >= RATING_GAP:
            rating_sentence = (
                f" You also rate shorter games higher "
                f"({r_short.avg_rating:.1f} for {phrases[r_short.label]} vs "
                f"{r_long.avg_rating:.1f} for {phrases[r_long.label]})."
            )

    note = (
        f"Finish rate = games marked Played, across {len(eligible)} played games with a "
        "HowLongToBeat main-story time."
    )
    if abs(gap) >= FINISH_GAP_POINTS:
        if gap > 0:
            headline = (
                f"You finish {short.finished_pct:.0f}% of games {phrases[short.label]}, "
                f"but only {long.finished_pct:.0f}% of games {phrases[long.label]}."
            )
        else:
            headline = (
                f"You finish {long.finished_pct:.0f}% of games {phrases[long.label]}, "
                f"but only {short.finished_pct:.0f}% of games {phrases[short.label]}."
            )
        return LengthVsFinishing(status="found", headline=headline + rating_sentence, note=note, buckets=buckets)

    return LengthVsFinishing(
        status="no_pattern",
        headline=(
            f"Length doesn't change whether you finish — {short.finished_pct:.0f}% for games "
            f"{phrases[short.label]}, {long.finished_pct:.0f}% for games {phrases[long.label]}."
            + rating_sentence
        ),
        note=note,
        buckets=buckets,
    )


# ── 2. Shelved, not playing ─────────────────────────────────────────────

def _recency_band(last_played: Optional[datetime], now: datetime) -> str:
    if last_played is None:
        return RECENCY_BANDS[-1][0]
    lp = last_played if last_played.tzinfo else last_played.replace(tzinfo=timezone.utc)
    days = (now - lp).days
    for label, max_days in RECENCY_BANDS:
        if max_days is None or days < max_days:
            return label
    return RECENCY_BANDS[-1][0]


def shelved_playing(rows: list[LibraryRow], now: Optional[datetime] = None) -> ShelvedPlaying:
    now = now or datetime.now(timezone.utc)
    playing = [r for r in rows if r.status == "playing"]
    if len(playing) < MIN_PLAYING_FOR_SHELVED:
        return ShelvedPlaying(
            status="no_data",
            headline="Not enough games marked Playing yet.",
            note=(
                f"Mark at least {MIN_PLAYING_FOR_SHELVED} games as Playing "
                f"({len(playing)} now) to see how many are still active."
            ),
            total_playing=len(playing),
        )

    by_band: dict[str, list[LibraryRow]] = {label: [] for label, _ in RECENCY_BANDS}
    for r in playing:
        by_band[_recency_band(r.last_played, now)].append(r)

    buckets = [
        PatternBucket(
            label=label,
            games=len(by_band[label]),
            hours=round(sum(g.hours for g in by_band[label]), 1),
        )
        for label, _ in RECENCY_BANDS
    ]
    active = len(by_band["active"])
    shelved = len(by_band["shelved"])
    shelved_hours = round(sum(g.hours for g in by_band["shelved"]))
    total = len(playing)

    parked = sorted(by_band["stale"] + by_band["shelved"], key=lambda g: g.hours, reverse=True)
    top_shelved = [
        PatternGameRef(game_id=g.game_id, name=g.name, hours=round(g.hours, 1), personal_rating=g.personal_rating)
        for g in parked[:EXAMPLE_LIMIT]
    ]
    note = "Based on each game's last-played date. Untouched for over a year counts as shelved."

    if active / total <= ACTIVE_SHARE_MAX:
        were = "was" if active == 1 else "were"
        headline = (
            f"{total} games are marked Playing, but only {active} {were} touched in the last "
            f"30 days — {shelved} haven't been opened in over a year ({shelved_hours}h played)."
        )
        return ShelvedPlaying(
            status="found", headline=headline, note=note,
            total_playing=total, buckets=buckets, top_shelved=top_shelved,
        )

    return ShelvedPlaying(
        status="no_pattern",
        headline=f"Your Playing list is genuinely active — {active} of {total} touched in the last 30 days.",
        note=note,
        total_playing=total, buckets=buckets, top_shelved=top_shelved,
    )


# ── 3. Bought but never played ──────────────────────────────────────────

def never_played(rows: list[LibraryRow]) -> NeverPlayed:
    owned = len(rows)
    if owned < MIN_OWNED_FOR_NEVER_PLAYED:
        return NeverPlayed(
            status="no_data",
            headline="Your library is still small.",
            note=(
                f"With at least {MIN_OWNED_FOR_NEVER_PLAYED} games ({owned} now) the share "
                "that sits unopened becomes meaningful."
            ),
            owned=owned,
        )

    untouched_rows = [r for r in rows if not r.played]
    untouched = len(untouched_rows)
    pct = _pct(untouched, owned)

    per_genre: dict[str, tuple[int, int]] = {}
    for r in rows:
        for g in r.genres:
            o, u = per_genre.get(g, (0, 0))
            per_genre[g] = (o + 1, u + (0 if r.played else 1))
    by_genre = sorted(
        (
            GenreUntouched(genre=g, owned=o, untouched=u, untouched_pct=_pct(u, o))
            for g, (o, u) in per_genre.items()
            if o >= MIN_OWNED_PER_GENRE
        ),
        key=lambda x: (x.untouched_pct, x.untouched),
        reverse=True,
    )[:EXAMPLE_LIMIT]

    note = f"Never opened = zero recorded playtime. Genres shown have at least {MIN_OWNED_PER_GENRE} owned games."

    if untouched / owned >= UNTOUCHED_SHARE_MIN:
        headline = f"{untouched} of {owned} games ({pct:.0f}%) have never been opened"
        if len(by_genre) >= 2:
            headline += (
                f" — most often {by_genre[0].genre} ({by_genre[0].untouched_pct:.0f}%) "
                f"and {by_genre[1].genre} ({by_genre[1].untouched_pct:.0f}%)."
            )
        elif by_genre:
            headline += f" — most often {by_genre[0].genre} ({by_genre[0].untouched_pct:.0f}%)."
        else:
            headline += "."
        return NeverPlayed(
            status="found", headline=headline, note=note,
            owned=owned, untouched=untouched, untouched_pct=pct, by_genre=by_genre,
        )

    return NeverPlayed(
        status="no_pattern",
        headline=f"You play what you buy — only {pct:.0f}% of your {owned} games are untouched.",
        note=note,
        owned=owned, untouched=untouched, untouched_pct=pct, by_genre=by_genre,
    )


# ── Assembler ───────────────────────────────────────────────────────────

def build_patterns(user: User, db: Session) -> PatternsRead:
    rows = load_library_rows(user, db)
    return PatternsRead(
        length_vs_finishing=length_vs_finishing(rows),
        shelved_playing=shelved_playing(rows),
        never_played=never_played(rows),
    )
