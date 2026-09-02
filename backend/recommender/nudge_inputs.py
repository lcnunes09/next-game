"""
DB-aware assembly of the Continue Playing nudge's reasons.

services/nudge_reasons.py is deliberately DB-free (same convention as
services/completion.py); this module is the one place that gathers what
it needs from the database — the strong "closest match" seeds with their
UserGame facts, the questionnaire, the player's average playtime, the
best reviewer quote — and hands plain values over. Shared by the
explanation endpoint (full reasons, with a review quote) and the list
endpoint (chips only, no review retrieval).
"""
from __future__ import annotations

import json
import logging
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from models import Game, User, UserGame, UserProfile
from recommender.hybrid import (
    classify_comparison_strength,
    get_seed_game_ids,
    most_similar_seed_games_blended,
)
from services.game_features import descriptor_tags
from services.nudge_reasons import (
    ComparisonSeed,
    NudgeReason,
    ReviewQuote,
    build_nudge_reasons,
)

logger = logging.getLogger(__name__)

# Widened from the 2 the previous round used: the best HUMAN reason (a
# favorite, a finished game) is often not the top-2 by blended score —
# confirmed live: Momodora's Hades II (favorite, theme Jaccard 1.0) sat
# third behind Bastion (1h played). Still gated to "strong" comparisons
# only, so the non-sequitur fix holds.
COMPARISON_POOL = 5
TOP_PLAYED_LIMIT = 8
RATED_HIGHLY_MIN = 7
# A comparison is only a reason if it's something that demonstrably worked
# for the player — a favorite, a game they finished or rated highly, or one
# they've put real time into. Confirmed live: Stardew Valley (90h) was
# pitched against Prison Architect, a game with ONE hour on it, phrased as
# "which you've already played" (and paraphrased to "enjoyed"). The seed
# set (hybrid.MIN_PLAYTIME_SEED) is for taste similarity; this bar is for
# citing a game to the user as evidence.
COMPARISON_MIN_PLAYTIME_MINUTES = 10 * 60


def _meaningful_relationship(ug: Optional[UserGame]) -> bool:
    if ug is None:
        return False
    return bool(
        ug.is_favorite
        or ug.status == "played"
        or (ug.personal_rating is not None and ug.personal_rating >= RATED_HIGHLY_MIN)
        or (ug.playtime_minutes or 0) >= COMPARISON_MIN_PLAYTIME_MINUTES
    )


def _shared(a, b) -> tuple:
    return tuple(sorted(set(a or []) & set(b or [])))


def _shared_tags(candidate: Game, seed: Game) -> tuple:
    c = {t.lower(): t for t in descriptor_tags(candidate.steam_tags, limit=12)}
    s = {t.lower() for t in descriptor_tags(seed.steam_tags, limit=12)}
    return tuple(c[k] for k in sorted(c.keys() & s))


def build_comparison_seeds(
    db: Session, user_id: int, game: Game, seed_ids: list[int], *, top_played_ids: set[int],
) -> tuple[list[ComparisonSeed], list[Game]]:
    """Strong comparisons only, with the UserGame facts a reason can be
    built from. Returns the Game objects too — Tier A's cross-attribution
    guard checks against named games."""
    if not seed_ids:
        return [], []
    pairs = most_similar_seed_games_blended(db, game.id, seed_ids, top_n=COMPARISON_POOL)
    if not pairs:
        return [], []
    seed_games = {g.id: g for g in db.query(Game).filter(Game.id.in_([sid for sid, _ in pairs])).all()}
    user_games = {
        ug.game_id: ug
        for ug in db.query(UserGame).filter(UserGame.user_id == user_id, UserGame.game_id.in_(list(seed_games))).all()
    }
    seeds: list[ComparisonSeed] = []
    named: list[Game] = []
    for seed_id, blended in pairs:
        seed = seed_games.get(seed_id)
        if seed is None or classify_comparison_strength(game, seed) != "strong":
            continue
        ug = user_games.get(seed_id)
        if not _meaningful_relationship(ug):
            continue
        seeds.append(ComparisonSeed(
            name=seed.name,
            shared_genres=_shared(game.genres, seed.genres),
            shared_themes=_shared(game.themes, seed.themes),
            shared_tags=_shared_tags(game, seed),
            is_favorite=bool(ug and ug.is_favorite),
            finished=bool(ug and ug.status == "played"),
            personal_rating=ug.personal_rating if ug else None,
            is_top_played=seed_id in top_played_ids,
            blended_score=float(blended),
        ))
        named.append(seed)
    return seeds, named


def best_review_quote(reviews: list) -> Optional[ReviewQuote]:
    """retrieve_relevant_reviews already returns reviews taste-ranked, most
    relevant first — the first positive one is the best quote."""
    for r in reviews or []:
        if getattr(r, "voted_up", False) and getattr(r, "review_text", None):
            return ReviewQuote(text=r.review_text, voted_up=True)
    return None


def build_reasons_for_user_game(
    user: User, db: Session, game: Game, ug: UserGame, *, completion, include_reviews: bool,
) -> tuple[list[NudgeReason], list[Game]]:
    profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    questionnaire = None
    if profile and profile.questionnaire_responses:
        try:
            questionnaire = json.loads(profile.questionnaire_responses)
        except (TypeError, ValueError):
            questionnaire = None

    user_avg_playtime_minutes = db.query(func.avg(UserGame.playtime_minutes)).filter(
        UserGame.user_id == user.id, UserGame.playtime_minutes > 0
    ).scalar()
    user_avg_playtime_hours = float(user_avg_playtime_minutes) / 60.0 if user_avg_playtime_minutes else None

    # Ordered by playtime here, not from get_seed_game_ids (a set — order
    # lost). The hours themselves never leave this function.
    top_rows = (
        db.query(Game, UserGame.playtime_minutes)
        .join(UserGame, UserGame.game_id == Game.id)
        .filter(UserGame.user_id == user.id, UserGame.playtime_minutes > 0)
        .order_by(UserGame.playtime_minutes.desc())
        .limit(TOP_PLAYED_LIMIT)
        .all()
    )
    top_played_ids = {g.id for g, _ in top_rows}

    seed_ids = [sid for sid in get_seed_game_ids(user, db) if sid != game.id]
    comparisons, named_games = build_comparison_seeds(db, user.id, game, seed_ids, top_played_ids=top_played_ids)

    best_review = None
    if include_reviews and game.steam_appid is not None:
        try:
            from services.rag import retrieve_relevant_reviews

            fav_rows = (
                db.query(Game)
                .join(UserGame, UserGame.game_id == Game.id)
                .filter(UserGame.user_id == user.id, UserGame.is_favorite.is_(True))
                .all()
            )
            reviews = retrieve_relevant_reviews(
                db=db, steam_appid=game.steam_appid,
                top_played=[(g, mins) for g, mins in top_rows], favorites=fav_rows,
            )
            best_review = best_review_quote(reviews)
        except Exception:
            logger.warning("Review retrieval failed for game %s; continuing without a quote", game.id, exc_info=True)

    reasons = build_nudge_reasons(
        game_name=game.name,
        genres=game.genres or [],
        themes=game.themes or [],
        descriptor_tags=descriptor_tags(game.steam_tags),
        description=game.description,
        igdb_rating=game.igdb_rating,
        igdb_rating_count=game.igdb_rating_count,
        review_sentiment=game.review_sentiment_score,
        hltb_main=game.hltb_main,
        user_avg_playtime_hours=user_avg_playtime_hours,
        completion=completion,
        playtime_minutes=ug.playtime_minutes or 0,
        comparisons=comparisons,
        questionnaire=questionnaire,
        best_review=best_review,
    )
    return reasons, named_games
