"""
Every real signal that feeds the recommender for one user, reshaped for
display across two Insights tabs. `build_taste_profile_summary` backs
"What I've Learned" — the system's *inferred* understanding, built from
aggregate play history and the questionnaire (see `TasteProfileRead`'s own
docstring). `compute_feedback_stats`, `build_ratings_summary`, and
`list_rated_reviewed_games` back Feedback History's "Likes & Dislikes" and
"Ratings & Reviews" sections instead — explicit signals the user actively
gave, kept separate from the inferred profile on purpose.

Computes nothing new: `build_user_profile_dict` (recommender/hybrid.py)
already builds the real playtime/rating/status-weighted taste profile for
ranking, and this module just re-shapes that plus ratings/reviews and the
questionnaire into a display-friendly, sparse-data-safe response.
`compute_feedback_stats` was moved here from api/recommendations.py so
/feedback/stats and the Feedback History tab share one definition of "what
counts as a liked/disliked genre, theme, or developer."
"""
import json
import logging
from typing import Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from models import User, UserGame, UserReview, UserProfile, RecommendationFeedback, Game
from recommender.hybrid import build_user_profile_dict
from schemas import (
    FeedbackStatsRead,
    TasteProfileGenreExamples,
    TasteProfilePlayHistory,
    RatingsSummaryRead,
    RatedReviewedGameEntry,
    TasteProfileQuestionnaireAnswer,
    TasteProfileQuestionnaire,
    TasteProfileRead,
)
from services.questionnaire import QUESTIONNAIRE

logger = logging.getLogger(__name__)

#: calculate_questionnaire_match_score (recommender/features.py) never
#: reads these two — no reliable game data exists to check "gameplay
#: style" or "graphics importance" against. Kept in sync manually since
#: it's a fact about that function's implementation, not derivable here.
_QUESTIONNAIRE_IDS_NOT_USED_IN_MATCHING = {"q1_gameplay_preference", "q7_graphics_importance"}

#: How many top genres/themes to surface — matches build_user_profile_dict's
#: own top_genres/top_themes list length, just re-derived from genre_prefs/
#: theme_prefs directly here so the display also gets each entry's weight.
_TOP_N = 8


#: A genre/theme/developer needs to show up on at least this many
#: verdicts on one side, and more often there than on the other side,
#: before it's shown as a driver of a like or dislike. A single
#: co-occurrence says nothing about *why* a verdict happened — a game's
#: genre/theme tags are incidental facts about it, not necessarily the
#: reason for the reaction (confirmed live: a dislike driven by art style
#: still tagged the game's genre as "disliked", and that same genre
#: also showed up in several likes). A tag equally common on both sides
#: is a driver of neither.
MIN_TAG_DRIVER_COUNT = 2


def _net_driver_counts(liked: dict[str, int], disliked: dict[str, int]) -> tuple[dict[str, int], dict[str, int]]:
    """Keep a tag on the side where it clears MIN_TAG_DRIVER_COUNT AND
    outnumbers its count on the other side. Drops it entirely otherwise —
    including when it's tied, or hasn't been seen enough times to mean
    anything yet — rather than showing a bare count that implies more
    confidence than the data supports."""
    liked_out: dict[str, int] = {}
    disliked_out: dict[str, int] = {}
    for tag in set(liked) | set(disliked):
        l, d = liked.get(tag, 0), disliked.get(tag, 0)
        if l >= MIN_TAG_DRIVER_COUNT and l > d:
            liked_out[tag] = l
        elif d >= MIN_TAG_DRIVER_COUNT and d > l:
            disliked_out[tag] = d
    return liked_out, disliked_out


def compute_feedback_stats(user: User, db: Session) -> FeedbackStatsRead:
    """
    Aggregate stats from the user's explicit like/dislike feedback
    history: genres, themes, developers that plausibly drove a verdict.
    A genre/theme/developer only surfaces on one side once it clears
    MIN_TAG_DRIVER_COUNT there and outnumbers its count on the other side
    (see _net_driver_counts) — a single dislike's genre tags aren't "genres
    you dislike", and a tag common to both likes and dislikes isn't a
    driver of either. Deliberately does NOT include game length: liking a
    recommendation is about genre/theme/developer fit, not how long the
    game is, and a length stat here implied a causation that doesn't
    exist. Shared by /feedback/stats and /taste-profile so there's exactly
    one definition of this signal.
    """
    likes = db.query(RecommendationFeedback).options(
        joinedload(RecommendationFeedback.game)
    ).filter(
        RecommendationFeedback.user_id == user.id,
        RecommendationFeedback.feedback_type == 'like',
        RecommendationFeedback.removed_at == None
    ).all()

    dislikes = db.query(RecommendationFeedback).options(
        joinedload(RecommendationFeedback.game)
    ).filter(
        RecommendationFeedback.user_id == user.id,
        RecommendationFeedback.feedback_type == 'dislike',
        RecommendationFeedback.removed_at == None
    ).all()

    liked_genre_counts: dict[str, int] = {}
    disliked_genre_counts: dict[str, int] = {}

    for fb in likes:
        if fb.game and fb.game.genres:
            for genre in fb.game.genres:
                liked_genre_counts[genre] = liked_genre_counts.get(genre, 0) + 1

    for fb in dislikes:
        if fb.game and fb.game.genres:
            for genre in fb.game.genres:
                disliked_genre_counts[genre] = disliked_genre_counts.get(genre, 0) + 1

    liked_theme_counts: dict[str, int] = {}
    disliked_theme_counts: dict[str, int] = {}

    for fb in likes:
        if fb.game and fb.game.themes:
            for theme in fb.game.themes:
                liked_theme_counts[theme] = liked_theme_counts.get(theme, 0) + 1

    for fb in dislikes:
        if fb.game and fb.game.themes:
            for theme in fb.game.themes:
                disliked_theme_counts[theme] = disliked_theme_counts.get(theme, 0) + 1

    liked_dev_counts: dict[str, int] = {}
    disliked_dev_counts: dict[str, int] = {}

    for fb in likes:
        if fb.game and fb.game.developer:
            dev = fb.game.developer
            liked_dev_counts[dev] = liked_dev_counts.get(dev, 0) + 1

    for fb in dislikes:
        if fb.game and fb.game.developer:
            dev = fb.game.developer
            disliked_dev_counts[dev] = disliked_dev_counts.get(dev, 0) + 1

    liked_genre_counts, disliked_genre_counts = _net_driver_counts(liked_genre_counts, disliked_genre_counts)
    liked_theme_counts, disliked_theme_counts = _net_driver_counts(liked_theme_counts, disliked_theme_counts)
    liked_dev_counts, disliked_dev_counts = _net_driver_counts(liked_dev_counts, disliked_dev_counts)

    return FeedbackStatsRead(
        liked_genres=[{"genre": g, "count": c} for g, c in sorted(liked_genre_counts.items(), key=lambda x: x[1], reverse=True)],
        disliked_genres=[{"genre": g, "count": c} for g, c in sorted(disliked_genre_counts.items(), key=lambda x: x[1], reverse=True)],
        liked_themes=[{"theme": t, "count": c} for t, c in sorted(liked_theme_counts.items(), key=lambda x: x[1], reverse=True)],
        disliked_themes=[{"theme": t, "count": c} for t, c in sorted(disliked_theme_counts.items(), key=lambda x: x[1], reverse=True)],
        liked_developers=[{"developer": d, "count": c} for d, c in sorted(liked_dev_counts.items(), key=lambda x: x[1], reverse=True)],
        disliked_developers=[{"developer": d, "count": c} for d, c in sorted(disliked_dev_counts.items(), key=lambda x: x[1], reverse=True)],
        total_likes=len(likes),
        total_dislikes=len(dislikes),
    )


#: How many real games to name behind each genre/theme — enough to show a
#: real pattern, not so many the card turns back into a wall of text.
_EXAMPLE_GAMES_PER_ENTRY = 3


def _example_games_for(name: str, played_games_by_weight: list[tuple[float, Game]], attr: str, limit: int = _EXAMPLE_GAMES_PER_ENTRY) -> list[str]:
    """The real played games behind one genre/theme, highest-taste-weight
    first — grounds an abstract ranking in games the user actually
    recognizes instead of a bare number. A wishlist-only genre/theme (no
    real Game object in played_games_by_weight — see
    build_user_profile_dict's own docstring note) correctly returns []."""
    matches = sorted(
        ((weight, game) for weight, game in played_games_by_weight if name in (getattr(game, attr) or [])),
        key=lambda pair: pair[0],
        reverse=True,
    )
    return [game.name for _, game in matches[:limit]]


def _build_play_history(profile_dict: dict) -> TasteProfilePlayHistory:
    genre_prefs: dict[str, float] = profile_dict.get("genre_prefs") or {}
    theme_prefs: dict[str, float] = profile_dict.get("theme_prefs") or {}
    games_considered: int = profile_dict.get("total_played_games") or 0
    played_games_by_weight: list[tuple[float, Game]] = profile_dict.get("played_games_by_weight") or []

    ranked_genre_names = [name for name, weight in sorted(genre_prefs.items(), key=lambda kv: kv[1], reverse=True) if weight > 0]
    ranked_theme_names = [name for name, weight in sorted(theme_prefs.items(), key=lambda kv: kv[1], reverse=True) if weight > 0]

    # A wishlist-only entry has no real played game behind it — dropped
    # rather than shown as an example-less card (see Context/Decisions).
    top_genres = [
        TasteProfileGenreExamples(name=name, example_games=examples)
        for name in ranked_genre_names[:_TOP_N]
        if (examples := _example_games_for(name, played_games_by_weight, "genres"))
    ]
    top_themes = [
        TasteProfileGenreExamples(name=name, example_games=examples)
        for name in ranked_theme_names[:_TOP_N]
        if (examples := _example_games_for(name, played_games_by_weight, "themes"))
    ]

    note = (
        "Play some games to build this up — recommendations lean more on "
        "genre/theme similarity once you have playtime, ratings, or status "
        "on a few games."
        if games_considered == 0
        else f"Based on {games_considered} game(s) you've played, weighted by playtime, rating, and status."
    )

    return TasteProfilePlayHistory(
        top_genres=top_genres,
        top_themes=top_themes,
        games_considered=games_considered,
        note=note,
    )


def build_ratings_summary(user: User, db: Session) -> RatingsSummaryRead:
    """Aggregate counts for Feedback History's "Ratings & Reviews"
    section — the user's own assessment of games they've played, separate
    from a like/dislike verdict on a recommendation."""
    rated = (
        db.query(UserGame.personal_rating)
        .filter(UserGame.user_id == user.id, UserGame.personal_rating.isnot(None))
        .all()
    )
    rated_values = [r[0] for r in rated]
    rated_count = len(rated_values)
    avg_rating = sum(rated_values) / rated_count if rated_count else None

    reviews = db.query(UserReview.would_recommend).filter(UserReview.user_id == user.id).all()
    reviews_written = len(reviews)
    would_recommend_count = sum(1 for (v,) in reviews if v is True)
    would_not_recommend_count = sum(1 for (v,) in reviews if v is False)

    note = (
        "Rate a few games or write a review to add this signal — it "
        "feeds the same per-game score as your play history."
        if rated_count == 0 and reviews_written == 0
        else f"From {rated_count} rating(s) and {reviews_written} review(s)."
    )

    return RatingsSummaryRead(
        rated_count=rated_count,
        avg_rating=avg_rating,
        reviews_written=reviews_written,
        would_recommend_count=would_recommend_count,
        would_not_recommend_count=would_not_recommend_count,
        note=note,
    )


def list_rated_reviewed_games(user: User, db: Session) -> list[RatedReviewedGameEntry]:
    """Every game the user has personally rated and/or reviewed, with
    enough game detail to render a cover — the individual-game view
    backing Feedback History's "Ratings & Reviews" section, alongside
    build_ratings_summary's aggregate. A game with only a rating (no
    review) and one with only a review (no rating) both count."""
    reviews_by_game = {r.game_id: r for r in db.query(UserReview).filter(UserReview.user_id == user.id).all()}

    rows = (
        db.query(UserGame)
        .options(joinedload(UserGame.game))
        .filter(
            UserGame.user_id == user.id,
            or_(UserGame.personal_rating.isnot(None), UserGame.game_id.in_(reviews_by_game.keys())),
        )
        .all()
    )

    entries = []
    for ug in rows:
        if not ug.game:
            continue
        review = reviews_by_game.get(ug.game_id)
        entries.append(
            RatedReviewedGameEntry(
                game_id=ug.game.id,
                steam_appid=ug.game.steam_appid,
                name=ug.game.name,
                header_image=ug.game.header_image,
                igdb_cover_url=ug.game.igdb_cover_url,
                igdb_artwork_url=ug.game.igdb_artwork_url,
                igdb_artwork_width=ug.game.igdb_artwork_width,
                igdb_artwork_height=ug.game.igdb_artwork_height,
                personal_rating=ug.personal_rating,
                review_text=review.review_text if review else None,
                would_recommend=review.would_recommend if review else None,
            )
        )

    entries.sort(key=lambda e: (e.personal_rating is None, -(e.personal_rating or 0)))
    return entries


def _format_answer(question, value) -> Optional[str]:
    """Render one stored questionnaire answer as display text, or None
    when the response is missing/empty for this question."""
    if value is None:
        return None
    if question["type"] == "multiple_choice":
        if not value:
            return None
        return ", ".join(str(v) for v in value)
    if question["type"] == "scale":
        return f"{value}/{question.get('max_value', 5)}"
    return str(value)


def _build_questionnaire(user_profile_row: Optional[UserProfile]) -> TasteProfileQuestionnaire:
    raw = user_profile_row.questionnaire_responses if user_profile_row else None
    completed_at = user_profile_row.questionnaire_completed_at if user_profile_row else None

    responses: dict = {}
    if raw:
        try:
            responses = json.loads(raw)
        except (TypeError, ValueError):
            logger.warning("Failed to decode questionnaire_responses for user %s", user_profile_row.user_id if user_profile_row else None)
            responses = {}

    answers: list[TasteProfileQuestionnaireAnswer] = []
    for question in QUESTIONNAIRE:
        question_dict = question.model_dump()
        display = _format_answer(question_dict, responses.get(question_dict["id"]))
        if display is None:
            continue
        answers.append(
            TasteProfileQuestionnaireAnswer(
                question_id=question_dict["id"],
                question_text=question_dict["text"],
                answer_display=display,
                used_in_matching=question_dict["id"] not in _QUESTIONNAIRE_IDS_NOT_USED_IN_MATCHING,
            )
        )

    completed = completed_at is not None and len(answers) > 0
    note = (
        "Complete the taste questionnaire in Settings to add this signal."
        if not completed
        else f"From your questionnaire, answered {len(answers)} question(s)."
    )

    return TasteProfileQuestionnaire(
        completed=completed,
        completed_at=completed_at,
        answers=answers,
        note=note,
    )


def build_taste_profile_summary(user: User, db: Session) -> TasteProfileRead:
    """The system's inferred understanding of this user's taste. See
    TasteProfileRead's docstring."""
    profile_dict = build_user_profile_dict(user, db)
    user_profile_row = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()

    return TasteProfileRead(
        play_history=_build_play_history(profile_dict),
        questionnaire=_build_questionnaire(user_profile_row),
        taste_description=user_profile_row.taste_description if user_profile_row else None,
    )
