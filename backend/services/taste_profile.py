"""
Every real signal that feeds the recommender for one user, reshaped for
display across two Insights tabs. `build_taste_profile_summary` backs
"What I've Learned" — the system's *inferred* understanding, built from
aggregate play history and the questionnaire (see `TasteProfileRead`'s own
docstring). `compute_feedback_stats` and `_build_ratings` back Feedback
History's "Likes & Dislikes" and "Ratings & Reviews" sections instead —
explicit signals the user actively gave, kept separate from the inferred
profile on purpose.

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

from sqlalchemy.orm import Session, joinedload

from models import User, UserGame, UserReview, UserProfile, RecommendationFeedback
from recommender.hybrid import build_user_profile_dict
from schemas import (
    FeedbackStatsRead,
    TasteProfileGenreWeight,
    TasteProfilePlayHistory,
    TasteProfileRatings,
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


def compute_feedback_stats(user: User, db: Session) -> FeedbackStatsRead:
    """
    Aggregate stats from the user's explicit like/dislike feedback
    history: genres, themes, developers — what actually drove a like or
    dislike verdict on a recommendation. Deliberately does NOT include
    game length: liking a recommendation is about genre/theme/developer
    fit, not how long the game is, and a length stat here implied a
    causation that doesn't exist. Shared by /feedback/stats and
    /taste-profile so there's exactly one definition of this signal.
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


def _build_play_history(profile_dict: dict) -> TasteProfilePlayHistory:
    genre_prefs: dict[str, float] = profile_dict.get("genre_prefs") or {}
    theme_prefs: dict[str, float] = profile_dict.get("theme_prefs") or {}
    games_considered: int = profile_dict.get("total_played_games") or 0

    top_genres = [
        TasteProfileGenreWeight(name=name, weight=weight)
        for name, weight in sorted(genre_prefs.items(), key=lambda kv: kv[1], reverse=True)[:_TOP_N]
        if weight > 0
    ]
    top_themes = [
        TasteProfileGenreWeight(name=name, weight=weight)
        for name, weight in sorted(theme_prefs.items(), key=lambda kv: kv[1], reverse=True)[:_TOP_N]
        if weight > 0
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


def _build_ratings(user: User, db: Session) -> TasteProfileRatings:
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

    return TasteProfileRatings(
        rated_count=rated_count,
        avg_rating=avg_rating,
        reviews_written=reviews_written,
        would_recommend_count=would_recommend_count,
        would_not_recommend_count=would_not_recommend_count,
        note=note,
    )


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
        ratings=_build_ratings(user, db),
        questionnaire=_build_questionnaire(user_profile_row),
        taste_description=user_profile_row.taste_description if user_profile_row else None,
    )
