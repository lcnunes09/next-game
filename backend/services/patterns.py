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
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from math import log1p, sqrt
from typing import Optional

from sqlalchemy.orm import Session, joinedload

from models import User, UserGame
from schemas import (
    CriticDisagreement,
    GenreUntouched,
    HoursVsLove,
    HoursVsLoveGroup,
    LengthVsFinishing,
    NeverPlayed,
    PatternBucket,
    PatternGameRef,
    PatternsRead,
    RatingHistogramBar,
    RatingScale,
    ShelvedPlaying,
    VsCritics,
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
#: A 1-10 histogram needs this many ratings before its shape means anything.
MIN_RATED_FOR_SCALE = 10
#: If one score holds at least this share of all ratings, the scale is
#: effectively compressed around it — a lower score is a real reservation.
MODAL_SHARE_MIN = 0.5
#: Rated games that also have an IGDB score, needed to correlate the two.
MIN_PAIRS_FOR_CRITICS = 10
#: Pearson r bands for "mostly agree" / "loosely agree" / "doesn't track".
CRITIC_AGREE_R = 0.6
CRITIC_LOOSE_R = 0.3
#: |personal*10 - igdb| this large (on a 0-100 scale) is a named outlier.
CRITIC_DISAGREEMENT_POINTS = 15
DISAGREEMENT_LIMIT = 6
#: Rated games with playtime needed before hours-vs-rating is judged.
MIN_RATED_PLAYED_FOR_HOURS = 10
#: Below this |r| (rating vs log-hours) hours don't predict love.
HOURS_LOVE_R_MAX = 0.4
#: Games built to be replayed — hours in them are the point, not time sunk.
#: A heuristic on Steam tags and IGDB genres, documented as such; excluded
#: games are always named in the finding rather than silently dropped.
RUN_BASED_TAGS = frozenset(t.lower() for t in (
    "Roguelike", "Roguelite", "Rogue-like", "Rogue-lite", "Endless", "Bullet Hell",
    "Auto Battler", "Survivors-like", "Arcade",
))
RUN_BASED_GENRES = frozenset(g.lower() for g in (
    "Arcade", "Fighting", "Sport", "Racing", "Music", "Card & Board Game",
))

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
    igdb_rating: Optional[float] = None
    steam_tags: tuple[str, ...] = ()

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
            igdb_rating=ug.game.igdb_rating,
            steam_tags=tuple(ug.game.steam_tags or []),
        )
        for ug in rows
        if ug.game is not None
    ]


def _pct(part: int, whole: int) -> float:
    return round(100.0 * part / whole) if whole else 0.0


def _avg(values: list[float]) -> Optional[float]:
    return round(sum(values) / len(values), 1) if values else None


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    return ordered[mid] if n % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def _pearson(xs: list[float], ys: list[float]) -> Optional[float]:
    """None when there are fewer than two points or either side has no
    variance (all ratings identical) — a correlation is undefined then,
    and saying so beats printing 0.0 as if it were measured."""
    n = len(xs)
    if n < 2:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx == 0 or syy == 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return round(sxy / sqrt(sxx * syy), 2)


def _is_run_based(steam_tags: tuple[str, ...], genres: tuple[str, ...]) -> bool:
    """Roguelikes, survivors-likes, arcade/sport/racing/card games: replay
    is the design, so hours in them say nothing about being stuck or
    hooked the way hours in a story game do."""
    return any(t.lower() in RUN_BASED_TAGS for t in steam_tags) or any(
        g.lower() in RUN_BASED_GENRES for g in genres
    )


def _ref(g: "LibraryRow") -> PatternGameRef:
    return PatternGameRef(game_id=g.game_id, name=g.name, hours=round(g.hours, 1), personal_rating=g.personal_rating)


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


# ── 4. Rating scale + you vs. critics ───────────────────────────────────

def vs_critics(rows: list[LibraryRow]) -> VsCritics:
    pairs = [r for r in rows if r.personal_rating is not None and r.igdb_rating is not None]
    if len(pairs) < MIN_PAIRS_FOR_CRITICS:
        return VsCritics(
            status="no_data",
            headline="Not enough rated games with an IGDB score yet.",
            note=(
                f"Rate at least {MIN_PAIRS_FOR_CRITICS} games that have an IGDB rating "
                f"({len(pairs)} so far) to see how your taste tracks critics."
            ),
            pairs=len(pairs),
        )

    xs = [float(r.personal_rating) * 10 for r in pairs]  # type: ignore[arg-type]
    ys = [float(r.igdb_rating) for r in pairs]  # type: ignore[arg-type]
    corr = _pearson(xs, ys)
    if corr is None:
        return VsCritics(
            status="no_data",
            headline="Your ratings are all the same score, so agreement with critics can't be measured.",
            note="A correlation needs some spread in your own ratings.",
            pairs=len(pairs),
        )

    disagreements = sorted(
        (
            CriticDisagreement(
                game_id=r.game_id, name=r.name,
                personal_rating=r.personal_rating,  # type: ignore[arg-type]
                igdb_rating=round(r.igdb_rating, 1),  # type: ignore[arg-type]
                delta=round(r.personal_rating * 10 - r.igdb_rating, 1),  # type: ignore[operator]
            )
            for r in pairs
        ),
        key=lambda d: abs(d.delta),
        reverse=True,
    )
    disagreements = [d for d in disagreements if abs(d.delta) >= CRITIC_DISAGREEMENT_POINTS][:DISAGREEMENT_LIMIT]

    if corr >= CRITIC_AGREE_R:
        lead = f"You mostly agree with critics (correlation {corr:.2f} across {len(pairs)} games)"
    elif corr >= CRITIC_LOOSE_R:
        lead = f"You loosely agree with critics (correlation {corr:.2f} across {len(pairs)} games)"
    else:
        lead = f"Your taste doesn't track critic scores (correlation {corr:.2f} across {len(pairs)} games)"

    if disagreements:
        named = [
            f"{d.name} (you {d.personal_rating}/10, IGDB {d.igdb_rating:.0f})"
            for d in disagreements[:2]
        ]
        tail = " — the biggest gaps are " + " and ".join(named) + "." if len(named) == 2 else f" — the biggest gap is {named[0]}."
    else:
        tail = "."
    return VsCritics(
        status="found",
        headline=lead + tail,
        note=(
            "Your 1-10 rating scaled to 100 against IGDB's community score. "
            f"Gaps of {CRITIC_DISAGREEMENT_POINTS}+ points are listed, in both directions."
        ),
        pairs=len(pairs),
        correlation=corr,
        disagreements=disagreements,
    )


def rating_scale(rows: list[LibraryRow]) -> RatingScale:
    rated = [r for r in rows if r.personal_rating is not None]
    critics = vs_critics(rows)
    if len(rated) < MIN_RATED_FOR_SCALE:
        return RatingScale(
            status="no_data",
            headline="Not enough ratings yet to see how you use the scale.",
            note=f"Rate at least {MIN_RATED_FOR_SCALE} games ({len(rated)} so far).",
            rated=len(rated),
            vs_critics=critics,
        )

    counts = Counter(int(r.personal_rating) for r in rated)  # type: ignore[arg-type]
    histogram = [RatingHistogramBar(score=s, count=counts.get(s, 0)) for s in range(1, 11)]
    modal_score, modal_count = max(counts.items(), key=lambda kv: (kv[1], kv[0]))
    share = modal_count / len(rated)
    share_pct = _pct(modal_count, len(rated))
    median = _median([float(r.personal_rating) for r in rated])  # type: ignore[arg-type]
    note = f"Based on {len(rated)} personal ratings on a 1-10 scale."

    if share >= MODAL_SHARE_MIN:
        below = modal_score - 1
        article = "an" if below == 8 else "a"
        if modal_score >= 8:
            reading = f"{article} {below} from you is a real reservation"
        else:
            reading = f"your scale sits tightly around {modal_score}"
        return RatingScale(
            status="found",
            headline=f"{share_pct:.0f}% of your ratings are a {modal_score} — {reading}.",
            note=note,
            rated=len(rated), modal_score=modal_score, modal_share_pct=share_pct,
            median=median, histogram=histogram, vs_critics=critics,
        )

    lo, hi = min(counts), max(counts)
    return RatingScale(
        status="no_pattern",
        headline=(
            f"You use the whole scale — your {len(rated)} ratings run from {lo} to {hi} "
            f"(median {median:g}) and no single score dominates; {modal_score} is the most "
            f"common at {share_pct:.0f}%."
        ),
        note=note,
        rated=len(rated), modal_score=modal_score, modal_share_pct=share_pct,
        median=median, histogram=histogram, vs_critics=critics,
    )


# ── 5. Hours vs. love ───────────────────────────────────────────────────

GROUP_LABELS = {
    "loved_and_played": "Loved and played",
    "quick_loves": "Quick loves",
    "long_hours_cooler": "Long hours, cooler rating",
}


def hours_vs_love(rows: list[LibraryRow]) -> HoursVsLove:
    eligible = [r for r in rows if r.personal_rating is not None and r.played]
    if len(eligible) < MIN_RATED_PLAYED_FOR_HOURS:
        return HoursVsLove(
            status="no_data",
            headline="Not enough rated games with playtime yet.",
            note=(
                f"Rate at least {MIN_RATED_PLAYED_FOR_HOURS} games you've played "
                f"({len(eligible)} so far) to see whether hours and love go together."
            ),
            rated_played=len(eligible),
        )

    ratings = [float(r.personal_rating) for r in eligible]  # type: ignore[arg-type]
    corr = _pearson([log1p(r.hours) for r in eligible], ratings)
    if corr is None:
        return HoursVsLove(
            status="no_data",
            headline="Your ratings are all the same score, so hours can't be compared against them.",
            note="A correlation needs some spread in your own ratings.",
            rated_played=len(eligible),
        )

    median_rating = _median(ratings)
    median_hours = round(_median([r.hours for r in eligible]), 1)
    loved = [r for r in eligible if r.personal_rating >= median_rating and r.hours >= median_hours]  # type: ignore[operator]
    quick = [r for r in eligible if r.personal_rating >= median_rating and r.hours < median_hours]  # type: ignore[operator]
    cooler_all = [r for r in eligible if r.personal_rating < median_rating and r.hours >= median_hours]  # type: ignore[operator]
    run_based = [r for r in cooler_all if _is_run_based(r.steam_tags, r.genres)]
    cooler = [r for r in cooler_all if not _is_run_based(r.steam_tags, r.genres)]

    groups = [
        HoursVsLoveGroup(
            key="loved_and_played", label=GROUP_LABELS["loved_and_played"], count=len(loved),
            examples=[_ref(g) for g in sorted(loved, key=lambda g: g.hours, reverse=True)[:EXAMPLE_LIMIT]],
        ),
        HoursVsLoveGroup(
            key="quick_loves", label=GROUP_LABELS["quick_loves"], count=len(quick),
            examples=[_ref(g) for g in sorted(quick, key=lambda g: (g.personal_rating or 0, -g.hours), reverse=True)[:EXAMPLE_LIMIT]],
        ),
        HoursVsLoveGroup(
            key="long_hours_cooler", label=GROUP_LABELS["long_hours_cooler"], count=len(cooler),
            examples=[_ref(g) for g in sorted(cooler, key=lambda g: g.hours, reverse=True)[:EXAMPLE_LIMIT]],
        ),
    ]
    note = (
        f"Your rating against hours (log scale) over {len(eligible)} rated games you've played. "
        f"Groups split at your own medians: {median_rating:g}/10 and {median_hours:g}h."
    )

    if abs(corr) < HOURS_LOVE_R_MAX:
        parts = [f"Hours barely predict how much you love a game (correlation {corr:.2f})"]
        detail = []
        if quick:
            detail.append(f"{len(quick)} of your top-rated games took under {median_hours:g}h")
        if cooler:
            detail.append(
                f"{len(cooler)} you played for {median_hours:g}h+ scored below your usual {median_rating:g}"
            )
        headline = parts[0] + (" — " + ", while ".join(detail) if detail else "") + "."
        return HoursVsLove(
            status="found", headline=headline, note=note,
            rated_played=len(eligible), correlation=corr,
            median_rating=median_rating, median_hours=median_hours,
            groups=groups, run_based=[_ref(g) for g in sorted(run_based, key=lambda g: g.hours, reverse=True)],
        )

    direction = "together" if corr > 0 else "in opposite directions"
    return HoursVsLove(
        status="no_pattern",
        headline=(
            f"You rate what you play most — hours and rating move {direction} "
            f"(correlation {corr:.2f} across {len(eligible)} games)."
        ),
        note=note,
        rated_played=len(eligible), correlation=corr,
        median_rating=median_rating, median_hours=median_hours,
        groups=groups, run_based=[_ref(g) for g in sorted(run_based, key=lambda g: g.hours, reverse=True)],
    )


# ── Assembler ───────────────────────────────────────────────────────────

def build_patterns(user: User, db: Session) -> PatternsRead:
    rows = load_library_rows(user, db)
    return PatternsRead(
        length_vs_finishing=length_vs_finishing(rows),
        shelved_playing=shelved_playing(rows),
        never_played=never_played(rows),
        rating_scale=rating_scale(rows),
        hours_vs_love=hours_vs_love(rows),
    )
