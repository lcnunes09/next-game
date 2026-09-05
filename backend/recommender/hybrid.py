"""
Hybrid recommender — recommends games from the user's own backlog/unplayed
library based on similarity to their most-played (enjoyed) games.
Also supports discover: recommend games outside the user's library (catalog pool).
"""
import logging
import math
import unicodedata
from typing import Optional
import numpy as np
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import and_, exists, func, or_
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass
from pathlib import Path

import subscriptions
from config import get_settings
from models import (
    User, UserGame, Game, Recommendation, RankingConfig, UserProfile,
    RecommendationFeedback, UserWishlist, SubscriptionCatalogEntry,
    RecommendationDelivered, RecommendationViewed, RecommendationInteracted, UserReview,
    RankerEvalRun,
)
from recommender.content_model import (
    load_content_model,
    recommend_content,
    similarity_scores_for_ids,
    batch_best_seed_similarity,
    train_content_model,
    save_content_model,
)
from recommender.als_model import train_als, save_als_model
from recommender.features import (
    calculate_implicit_score,
    calculate_recency_boost,
    blend_taste_signal,
    extract_user_genre_preferences,
    extract_user_theme_preferences,
    build_feature_vector,
)
from recommender.logistic_ranker import load_ranker_model, predict_scores
from recommender.diversity import mmr_rerank, calculate_diversity_badge_multifactor, cosine_similarity_vectors
from services.embeddings import embed_text
from services.game_embeddings import get_game_embedding, embed_game_metadata
from services.completion import completion_signal

logger = logging.getLogger(__name__)

settings = get_settings()
RANKER_MODEL_PATH = Path(settings.models_dir) / "logistic_ranker_v1.pkl"


@dataclass(frozen=True)
class RankingWeights:
    """
    Versioned ranking weights for hybrid scoring. Defaults match the v2.0.0
    RankingConfig row (see the 0051 migration): the learned ranker's
    50% share is retired to 0.0 (confirmed live: outputs ~0.96±0.003 for
    every candidate, discriminating nothing) and replaced by `quality` —
    IGDB rating (vote-count shrunk), review sentiment, and length-fit,
    promoted from the display-only "Strength %" into actual ranking.
    """
    content: float = 0.60
    learned: float = 0.0
    quality: float = 0.30
    novelty: float = 0.10

MIN_PLAYTIME_SEED = 30        # minutes — games with at least this much are seeds
HIGH_RATING_THRESHOLD = 6     # personal_rating >= this means "liked it" even if not finished
#: A cap on how many top-played games can seed the taste profile / "most
#: similar to" comparisons. Confirmed live: at the old cap of 30, a player
#: with 136 games above MIN_PLAYTIME_SEED had ENDER LILIES (36.6h) and
#: ENDER MAGNOLIA (32h) — near-perfect genre/theme matches for a
#: recommended Metroidvania — silently excluded from the seed pool by
#: nothing but raw playtime rank, so a weaker match (Kena: Bridge of
#: Spirits, missing the actual "Platform" genre marker) won by default.
#: 300 is generous enough that only an exceptionally large library would
#: ever hit it — TF-IDF/embedding similarity over a few hundred games is
#: still fast for a single-user app.
MAX_SEED_GAMES = 300
#: How many candidates the content-similarity/IGDB-fallback retrieval
#: keeps before every other signal (semantic blend, quality prior,
#: novelty, learned ranker, MMR, edition-dedupe) runs. Was n*3 (60 for the
#: default n=20) — TF-IDF cosine similarity against the full candidate
#: pool is cheap (a single matrix-vector product even at discover's full
#: 5,000-game cap); the real cost downstream is per-candidate embedding
#: lookups and diversity badges, which this bounds regardless of pool
#: size. Used for BOTH the content-model call and its IGDB-fallback twin
#: below — they must move together or the two ranking paths end up
#: scoring inconsistent pool depths.
SCORING_POOL_SIZE = 300


def get_active_ranking_config(db: Session) -> RankingWeights:
    """
    Get the active ranking configuration from the database.
    If none exists, create and return the default config.
    
    Args:
        db: Database session
    
    Returns:
        RankingWeights with current active configuration
    """
    active_config = db.query(RankingConfig).filter(RankingConfig.is_active == True).first()

    if active_config:
        return RankingWeights(
            content=active_config.content_weight,
            learned=active_config.learned_weight,
            quality=active_config.quality_weight,
            novelty=active_config.novelty_weight,
        )

    # Create default config if none exists. A fresh install starts with
    # the learned ranker already retired (learned=0.0) — see RankingWeights'
    # own docstring — so it never needs the data-migration step an
    # existing install does.
    default_config = RankingConfig(
        version="v2.0.0",
        content_weight=0.60,
        learned_weight=0.0,
        quality_weight=0.30,
        novelty_weight=0.10,
        is_active=True,
        created_by="system",
        notes="Default ranking weights for Phase 1 (learned ranker retired by weight).",
    )
    db.add(default_config)
    db.commit()

    logger.info("Created default ranking config v2.0.0")

    return RankingWeights(
        content=default_config.content_weight,
        learned=default_config.learned_weight,
        quality=default_config.quality_weight,
        novelty=default_config.novelty_weight,
    )


# A wishlisted game the user hasn't played yet is real, explicit positive
# signal ("I want this") — weaker than confirmed enjoyment (no playtime/
# rating/favorite behind it), so a modest fixed score, not scaled like
# calculate_implicit_score's [-5, 15] range.
WISHLIST_IMPLICIT_SCORE = 3.0


def _wishlist_pseudo_games(user: User, db: Session, played_game_ids: set[int]) -> list[dict]:
    """
    Wishlisted-but-unplayed games, shaped like `played_games` entries so
    they blend into extract_user_genre_preferences/theme_preferences
    alongside real play data — never into played_games itself, and never
    into genre_playcounts/playtimes/themes_played (those drive diversity
    novelty scoring and must stay play-history-only). A game already
    counted via real playtime is skipped here so it isn't weighted twice.
    """
    rows = (
        db.query(UserWishlist)
        .options(joinedload(UserWishlist.game))
        .filter(UserWishlist.user_id == user.id)
        .all()
    )
    return [
        {"genres": w.game.genres or [], "themes": w.game.themes or [], "implicit_score": WISHLIST_IMPLICIT_SCORE}
        for w in rows
        if w.game and w.game_id not in played_game_ids
    ]


def _feedback_signals(user: User, db: Session) -> dict:
    """
    Explicit like/dislike feedback -> genre preferences and developer
    affinity — the learned ranker's liked_genre_overlap/disliked_genre_
    overlap/liked_same_dev/disliked_same_dev features (features.py).

    Confirmed live: this was computed only inside retrain_models and never
    inside build_user_profile_dict, so at inference every candidate got
    liked_genre_overlap = disliked_genre_overlap = liked_same_dev =
    disliked_same_dev = 0.0 regardless of what the model had learned —
    pressing like/dislike changed nothing about the next batch. Shared
    here so training and inference use the exact same computation.
    """
    from models import RecommendationFeedback
    from recommender.features import extract_feedback_genre_preferences

    feedbacks = (
        db.query(RecommendationFeedback)
        .options(joinedload(RecommendationFeedback.game))
        .filter(RecommendationFeedback.user_id == user.id, RecommendationFeedback.removed_at.is_(None))
        .all()
    )

    feedback_games_data = []
    liked_developers = set()
    disliked_developers = set()
    for fb in feedbacks:
        if fb.game:
            feedback_games_data.append({"genres": fb.game.genres or [], "feedback_type": fb.feedback_type})
            if fb.feedback_type == "like" and fb.game.developer:
                liked_developers.add(fb.game.developer)
            elif fb.feedback_type == "dislike" and fb.game.developer:
                disliked_developers.add(fb.game.developer)

    return {
        "feedback_genre_prefs": extract_feedback_genre_preferences(feedback_games_data),
        "liked_developers": liked_developers,
        "disliked_developers": disliked_developers,
    }


def _would_recommend_by_game(user: User, db: Session) -> dict[int, bool]:
    """game_id -> would_recommend, from the user's own written reviews —
    a distinct, explicit signal from personal_rating (a review can rate a
    game 6/10 and still say no, or the reverse)."""
    return {
        row.game_id: row.would_recommend
        for row in (
            db.query(UserReview.game_id, UserReview.would_recommend)
            .filter(UserReview.user_id == user.id, UserReview.would_recommend.isnot(None))
            .all()
        )
    }


def build_user_profile_dict(user: User, db: Session) -> dict:
    """
    Build user profile dictionary for feature engineering.
    
    Args:
        user: User object
        db: Database session
    
    Returns:
        Dict with genre_prefs, theme_prefs, questionnaire_responses
    """
    user_profile_row = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    recency_emphasis = (
        user_profile_row.taste_recency_emphasis if user_profile_row else 0.0
    )

    # Played games only; hidden titles must not influence inferred taste (spec)
    played_games_rows = (
        db.query(UserGame)
        .options(joinedload(UserGame.game))
        .filter(
            UserGame.user_id == user.id,
            UserGame.playtime_minutes > 0,
            UserGame.hidden.is_(False),
        )
        .all()
    )
    
    played_games = []
    played_games_by_weight = []  # (taste_weight, Game) — for the taste-embedding text below
    genre_playcounts = {}  # genre → count of games
    genre_playtimes = {}   # genre → total hours
    themes_played = set()  # all unique themes
    total_playtime = 0.0
    would_recommend_by_game = _would_recommend_by_game(user, db)

    for ug in played_games_rows:
        if not ug.game:
            continue
        implicit_score = calculate_implicit_score(
            playtime_minutes=ug.playtime_minutes,
            is_favorite=ug.is_favorite,
            personal_rating=ug.personal_rating,
            status=ug.status,
            # UserGame.achievement_score is a 0-100 percentage (see
            # library_rollup.recompute and compute_auto_status's own
            # `== 100.0` check) — calculate_implicit_score's thresholds
            # are documented as 0-1. Confirmed live: any game above 0.8%
            # completion was getting the full "nearly completed" +2.0
            # bonus every time, since 0.8 on a 0-100 scale is almost
            # never NOT exceeded by real achievement progress.
            achievement_progress=(ug.achievement_score or 0.0) / 100.0,
            would_recommend=would_recommend_by_game.get(ug.game_id),
            hltb_main=ug.game.hltb_main,
        )
        taste_weight = blend_taste_signal(
            implicit_score, ug.last_played, recency_emphasis
        )
        played_games.append({
            "genres": ug.game.genres or [],
            "themes": ug.game.themes or [],
            "implicit_score": taste_weight,
        })
        played_games_by_weight.append((taste_weight, ug.game))

        # Track genre exposure and playtime
        hours = ug.playtime_minutes / 60.0
        total_playtime += hours
        for genre in (ug.game.genres or []):
            genre_playcounts[genre] = genre_playcounts.get(genre, 0) + 1
            genre_playtimes[genre] = genre_playtimes.get(genre, 0.0) + hours
        
        # Track themes
        for theme in (ug.game.themes or []):
            themes_played.add(theme)
    
    # Extract preferences — wishlist entries blend in here only, not into
    # played_games or the playcounts/playtimes/themes_played tracked above.
    played_game_ids = {ug.game_id for ug in played_games_rows}
    wishlist_games = _wishlist_pseudo_games(user, db, played_game_ids)
    genre_prefs = extract_user_genre_preferences(played_games + wishlist_games)
    theme_prefs = extract_user_theme_preferences(played_games + wishlist_games)
    
    # Extract top genres as a list (sorted by weight, take top 10)
    top_genres = sorted(genre_prefs.items(), key=lambda x: x[1], reverse=True)[:10]
    top_genres_list = [genre for genre, _ in top_genres]
    
    # Extract top themes as a list (sorted by weight, take top 10)
    top_themes = sorted(theme_prefs.items(), key=lambda x: x[1], reverse=True)[:10]
    top_themes_list = [theme for theme, _ in top_themes]
    
    # Build and embed user taste profile for semantic similarity.
    #
    # Was bag-of-genre/theme-words only, while a game's own embedding
    # (game_embeddings.build_game_metadata_text) mixes genre/theme/tag
    # words WITH real description prose — asymmetric inputs into the
    # same embedding model, comparing two different regions of its
    # space. This mirrors that same composition on the user side: real
    # prose (the user's own taste_description, if written — confirmed
    # live, stored and read by nothing else in the entire backend before
    # this) plus description snippets from the games that actually
    # define this user's taste (their top-weighted played games, not an
    # arbitrary sample), each truncated the same ~200-char way
    # build_game_metadata_text truncates a game's own description.
    taste_text_parts = []
    if top_genres_list:
        taste_text_parts.append(" ".join(top_genres_list))
    if top_themes_list:
        taste_text_parts.append(" ".join(top_themes_list))
    if user_profile_row and user_profile_row.taste_description:
        taste_description_snippet = user_profile_row.taste_description.strip()
        if taste_description_snippet:
            taste_text_parts.append(taste_description_snippet)
    top_played_by_weight = sorted(played_games_by_weight, key=lambda pair: pair[0], reverse=True)[:5]
    for _, top_game in top_played_by_weight:
        if top_game.description:
            description_snippet = top_game.description[:200].strip()
            if description_snippet:
                taste_text_parts.append(description_snippet)

    taste_embedding = None
    if taste_text_parts:
        taste_text = " ".join(taste_text_parts)
        try:
            taste_embedding = embed_text(taste_text)
            logger.info(
                "User %s taste profile embedded: %d genres, %d themes → 384-dim vector",
                user.id,
                len(top_genres_list),
                len(top_themes_list),
            )
        except Exception as e:
            logger.warning("Failed to embed user taste profile for %s: %s", user.id, e)
    
    logger.info(
        "User %s top genres: %s, top themes: %s (from %d played games)",
        user.id,
        top_genres_list[:5],  # First 5 only for brevity
        top_themes_list[:5],
        len(played_games),
    )
    
    questionnaire_responses = (
        user_profile_row.questionnaire_responses if user_profile_row else None
    )

    return {
        "genre_prefs": genre_prefs,
        "theme_prefs": theme_prefs,
        "top_genres": top_genres_list,
        "top_themes": top_themes_list,
        "taste_embedding": taste_embedding,  # NEW - for semantic similarity
        "questionnaire_responses": questionnaire_responses,
        # Multi-factor diversity data
        "genre_playcounts": genre_playcounts,
        "genre_playtimes": genre_playtimes,
        "themes_played": themes_played,
        "total_played_games": len(played_games),
        "total_playtime": total_playtime,
        # (taste_weight, Game) per played game — already built above for the
        # taste-embedding text; also lets a display layer trace a top genre/
        # theme back to the real games behind it (services/taste_profile.py).
        # Wishlist entries have no Game object here (see
        # _wishlist_pseudo_games), so a wishlist-only genre/theme has no
        # entries in this list even though it contributes to genre_prefs/
        # theme_prefs above.
        "played_games_by_weight": played_games_by_weight,
        **_feedback_signals(user, db),
    }


def get_seed_game_ids(user: User, db: Session) -> list[int]:
    """
    Games that express the user's taste profile.
    Hidden games are excluded — they must not influence recommendations (spec).

    Includes:
      - Games with meaningful playtime (played and presumably enjoyed)
      - Games rated ≥ HIGH_RATING_THRESHOLD, even if paused/abandoned
        (e.g. "SCUM: abandoned but rated 7 ★" → still a taste signal)
    """
    played_rows = (
        db.query(UserGame)
        .filter(
            UserGame.user_id == user.id,
            UserGame.playtime_minutes >= MIN_PLAYTIME_SEED,
            UserGame.hidden.is_(False),
        )
        .order_by(UserGame.playtime_minutes.desc())
        .limit(MAX_SEED_GAMES)
        .all()
    )
    seed_ids = {ug.game_id for ug in played_rows}

    # Also pull in any highly-rated games not yet in the seed set — but
    # only ones with real playtime behind the rating. Confirmed live: an
    # unplayed backlog game rated highly (playtime==0) became a seed here
    # with no playtime filter, and get_candidate_game_ids excludes every
    # seed from candidates — rating a backlog game made it permanently
    # unrecommendable instead of just informing taste, the opposite of
    # what rating something is supposed to do.
    rated_rows = (
        db.query(UserGame)
        .filter(
            UserGame.user_id == user.id,
            UserGame.personal_rating >= HIGH_RATING_THRESHOLD,
            UserGame.playtime_minutes > 0,
            UserGame.hidden.is_(False),
        )
        .all()
    )
    for ug in rated_rows:
        seed_ids.add(ug.game_id)

    if not seed_ids:
        # Last resort: any touched non-hidden game
        rows = db.query(UserGame).filter(
            UserGame.user_id == user.id,
            UserGame.playtime_minutes > 0,
            UserGame.hidden.is_(False),
        ).all()
        seed_ids = {ug.game_id for ug in rows}

    return list(seed_ids)


#: A seed already passed get_seed_game_ids' own significance bar to be
#: included at all — even a weakly-scored one (e.g. a since-abandoned game
#: that only qualified via the high-rating branch, whose implicit_score
#: can land at or below 0) should retain some representation in the taste
#: profile, not effectively erase itself or invert the weighted mean via
#: a zero/negative weight.
MIN_SEED_WEIGHT = 0.5


def get_seed_weights(user: User, db: Session, seed_ids: set[int]) -> dict[int, float]:
    """
    Per-seed taste strength (game_id -> weight), for weighting the TF-IDF
    taste-centroid mean in content_model.py instead of averaging every
    seed equally. Computed via the same calculate_implicit_score +
    blend_taste_signal logic build_user_profile_dict's own loop already
    applies per UserGame — that loop discards the per-game association
    (only accumulates into a flat list), so this is a small, separately-
    scoped query rather than a reuse of its output.

    Confirmed live: an unweighted mean over up to 300 seeds converges
    toward the catalog average, diluting a genuinely strong match (e.g. a
    500-hour favorite) down to the same influence as a 30-minute session
    that barely cleared the seed threshold.
    """
    if not seed_ids:
        return {}

    user_profile_row = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    recency_emphasis = user_profile_row.taste_recency_emphasis if user_profile_row else 0.0
    would_recommend_by_game = _would_recommend_by_game(user, db)

    rows = (
        db.query(UserGame)
        .filter(UserGame.user_id == user.id, UserGame.game_id.in_(seed_ids))
        .all()
    )
    weights: dict[int, float] = {}
    for ug in rows:
        implicit_score = calculate_implicit_score(
            playtime_minutes=ug.playtime_minutes,
            is_favorite=ug.is_favorite,
            personal_rating=ug.personal_rating,
            status=ug.status,
            achievement_progress=(ug.achievement_score or 0.0) / 100.0,
            would_recommend=would_recommend_by_game.get(ug.game_id),
            hltb_main=ug.game.hltb_main if ug.game else None,
        )
        taste_weight = blend_taste_signal(implicit_score, ug.last_played, recency_emphasis)
        weights[ug.game_id] = max(taste_weight, MIN_SEED_WEIGHT)
    return weights


def get_candidate_game_ids(user: User, db: Session, seed_ids: set[int]) -> set[int]:
    """
    Games to consider recommending — unplayed backlog only (0 hours,
    status="backlog"), EXCEPT games already used as seeds (they're taste
    signals, not suggestions).

    Paused/abandoned games are deliberately excluded, even though a player
    might pick one back up: they almost always carry real playtime, and a
    played game showing up as a "new to try" suggestion under My Library is
    exactly the kind of confusion Continue Playing exists to avoid —
    get_continue_playing_recommendations covers status in ("playing",
    "paused") instead.
    """
    rows = (
        db.query(UserGame)
        .filter(
            UserGame.user_id == user.id,
            UserGame.playtime_minutes == 0,
            UserGame.status == "backlog",
            UserGame.hidden.is_(False),
        )
        .all()
    )
    excluded_ids = _excluded_feedback_game_ids(user, db)
    return {ug.game_id for ug in rows if ug.game_id not in seed_ids and ug.game_id not in excluded_ids}


def _dismissed_game_ids(user: User, db: Session) -> set[int]:
    return {
        row[0]
        for row in db.query(RecommendationFeedback.game_id)
        .filter(
            RecommendationFeedback.user_id == user.id,
            RecommendationFeedback.feedback_type == "dismiss",
            RecommendationFeedback.removed_at.is_(None),
        )
        .all()
    }


def _disliked_game_ids(user: User, db: Session) -> set[int]:
    return {
        row[0]
        for row in db.query(RecommendationFeedback.game_id)
        .filter(
            RecommendationFeedback.user_id == user.id,
            RecommendationFeedback.feedback_type == "dislike",
            RecommendationFeedback.removed_at.is_(None),
        )
        .all()
    }


def _excluded_feedback_game_ids(user: User, db: Session) -> set[int]:
    """Dismissed OR disliked — neither should ever be recommended again.

    Confirmed live: dismiss was filtered from discover/subscription
    candidates but not the library backlog pool (so a dismissed game could
    keep re-persisting into "My Library" recs), and dislike was filtered
    from NOWHERE — the UI says "Disliked. We'll recommend less like this,"
    but a disliked game could reappear in the very next batch unchanged.
    """
    return _dismissed_game_ids(user, db) | _disliked_game_ids(user, db)


def _wishlisted_game_ids(user: User, db: Session) -> set[int]:
    return {
        row[0]
        for row in db.query(UserWishlist.game_id).filter(UserWishlist.user_id == user.id).all()
    }


def _owned_canonical_igdb_ids(user: User, db: Session) -> set[int]:
    """
    Canonical IGDB id for every owned, IGDB-matched game — its own igdb_id,
    or its igdb_version_parent when it IS a version/edition of a base game
    (e.g. NieR:Automata's "YoRHa Edition" -> NieR:Automata's own igdb_id).

    Lets a discover candidate that is a *sibling* edition of something
    already owned (different Game row, different igdb_id, same base game)
    get excluded too — the plain owned-game-id check below only catches the
    exact row already owned, not a different edition of it.
    """
    rows = (
        db.query(func.coalesce(Game.igdb_version_parent, Game.igdb_id))
        .join(UserGame, UserGame.game_id == Game.id)
        .filter(UserGame.user_id == user.id, Game.igdb_id.isnot(None))
        .all()
    )
    return {r[0] for r in rows if r[0] is not None}


def _owned_game_names(user: User, db: Session) -> set[str]:
    """Every owned game's own name, normalized — a name-based fallback for
    catching a same-game edition IGDB's own version_parent field leaves
    unlinked. Confirmed live: 'Ghost of Tsushima' (igdb_id 75235, owned) and
    'Ghost of Tsushima: Director's Cut' (igdb_id 153700, recommended in
    discover) have NO version_parent connecting them in IGDB's own data at
    all — _owned_canonical_igdb_ids has nothing to match on for this case,
    so the id-based exclusion silently lets the Director's Cut through.
    """
    rows = (
        db.query(Game.name)
        .join(UserGame, UserGame.game_id == Game.id)
        .filter(UserGame.user_id == user.id, Game.name.isnot(None))
        .all()
    )
    return {_normalize_for_name_match(r[0]) for r in rows if r[0] and r[0].strip()}


# Separators IGDB commonly uses right after a base title to name an edition
# ("Ghost of Tsushima: Director's Cut", "Persona 5: Royal",
# "Resident Evil 4 (2023)"). Deliberately does NOT include a bare space —
# that would also match a genuine sequel's own title against an owned
# earlier entry (e.g. excluding "Doom Eternal" from someone who owns "Doom").
_EDITION_SUFFIX_SEPARATORS = (":", " -", " (")

#: Marketing words/phrases IGDB sometimes appends directly after a base
#: title with a bare space rather than one of _EDITION_SUFFIX_SEPARATORS
#: above (confirmed live: "Crimson Desert Enhanced" recommended in
#: New Releases despite an owned "Crimson Desert" — no colon/dash/paren, so
#: the separator check alone missed it). A curated word list, not "any bare
#: space" — that would also misclassify a genuine sequel's own title
#: (excluding "Doom Eternal" from someone who owns "Doom"). Checked as a
#: whole-word/phrase prefix of the remaining suffix, so "Enhancement"
#: (a different word) does not falsely match "Enhanced".
_EDITION_MARKER_PHRASES = (
    "enhanced", "remastered", "remaster", "redux", "reborn", "revamped",
    "definitive edition", "complete edition", "ultimate edition",
    "deluxe edition", "goty edition", "game of the year edition",
    "anniversary edition", "extended edition", "director's cut",
    "special edition", "gold edition", "legendary edition",
)


def _normalize_for_name_match(name: str) -> str:
    """Strip diacritics before any name-based game-identity comparison —
    IGDB is not internally consistent about which of a game's own listings
    carries the accented spelling. Confirmed live: the owned "Ghost of
    Yōtei" vs. the unowned "Ghost of Yotei: Complete Edition" — a plain 'o'
    vs. 'ō' broke a plain .lower() prefix match completely, even though
    these are the same game."""
    decomposed = unicodedata.normalize("NFKD", name)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).strip().lower()


def _is_edition_of_an_owned_game(candidate_name: Optional[str], owned_names: set[str]) -> bool:
    """`owned_names` must already be normalized via _normalize_for_name_match
    (see _owned_game_names) — this only normalizes `candidate_name` itself."""
    if not candidate_name or not owned_names:
        return False
    name_lower = _normalize_for_name_match(candidate_name)
    for owned in owned_names:
        if name_lower == owned:
            continue  # an exact-name duplicate isn't "an edition of" itself; the id-based checks own this case
        if name_lower.startswith(owned):
            suffix = name_lower[len(owned):]
            if any(suffix.startswith(sep) for sep in _EDITION_SUFFIX_SEPARATORS):
                return True
            stripped_suffix = suffix.lstrip()
            if stripped_suffix and any(
                stripped_suffix.startswith(phrase) for phrase in _EDITION_MARKER_PHRASES
            ):
                return True
    return False


def _is_same_underlying_game(a: Game, b: Game) -> bool:
    """True when `a` and `b` are two Game rows for the same real release —
    either linked by IGDB's own version_parent, or one's name is an
    edition-suffixed variant of the other's (_is_edition_of_an_owned_game's
    own heuristic, checked in both directions since either row could be the
    "base" name IGDB happens to have used). Used to keep a "why you'd like
    this" explanation from citing a candidate's own base game (or a sibling
    edition) as if it were a genuinely different, similar game — confirmed
    live: an explanation for "Ghost of Yotei: Complete Edition" cited the
    player's own owned "Ghost of Yōtei" as "games you enjoy such as...",
    since most_similar_seed_games_blended had no notion that the two were
    the same release."""
    if a.igdb_id and b.igdb_id:
        canonical_a = a.igdb_version_parent or a.igdb_id
        canonical_b = b.igdb_version_parent or b.igdb_id
        if canonical_a == canonical_b:
            return True
    name_a = _normalize_for_name_match(a.name) if a.name else ""
    name_b = _normalize_for_name_match(b.name) if b.name else ""
    if not name_a or not name_b:
        return False
    return (
        _is_edition_of_an_owned_game(name_a, {name_b})
        or _is_edition_of_an_owned_game(name_b, {name_a})
    )


def _passes_candidate_filters(
    game: Game, excluded_ids: set[int], wishlist_ids: set[int], owned_names: Optional[set[str]] = None,
) -> bool:
    """Shared Python-side filter tail for every candidate-pool function
    below (discover, subscription, new-releases): has genres (insufficient
    metadata otherwise), not erotic content, not already dismissed/disliked
    by the user, not already pinned on the wishlist (shown there only), not
    an exact-name duplicate of something already owned, and not a same-game
    edition of something already owned that the id-based exclusion above
    missed (see _is_edition_of_an_owned_game). SQLite's test harness can't
    array_length these — same reason _cleanup_unwanted_games filters in
    Python rather than SQL.

    The exact-name check exists because _is_edition_of_an_owned_game
    deliberately skips an exact match — its own comment assumes the id-based
    canonical-id exclusion already owns that case. Confirmed live it does
    NOT always: the owned "Crimson Desert Enhanced" and a New Releases
    candidate also named "Crimson Desert Enhanced" are two entirely
    separate, unlinked igdb_ids (a real IGDB-side duplicate listing, no
    version_parent connecting them at all) — the id-based check has nothing
    to unify them on either, so this candidate slipped through both layers.
    """
    owned = owned_names or set()
    is_exact_owned_duplicate = bool(game.name and _normalize_for_name_match(game.name) in owned)
    return (
        bool(game.genres)
        and not (game.themes and "Erotic" in game.themes)
        and game.id not in excluded_ids
        and game.id not in wishlist_ids
        and not is_exact_owned_duplicate
        and not _is_edition_of_an_owned_game(game.name, owned)
    )


def get_discover_candidate_game_ids(user: User, db: Session) -> set[int]:
    """
    Games to consider for discover: not in the user's library, IGDB-enriched,
    capped to catalog size (top by igdb_rating).
    Filters out DLC (category != 0), adult content (Erotic theme), games with insufficient
    metadata, games the user has dismissed or disliked, and games already on the discover wishlist.
    """
    settings = get_settings()
    excluded_ids = _excluded_feedback_game_ids(user, db)
    wishlist_ids = _wishlisted_game_ids(user, db)
    owned_canonical_ids = _owned_canonical_igdb_ids(user, db)
    owned_names = _owned_game_names(user, db)

    # Get candidates (IGDB-enriched, not in library, not DLC, not dismissed)
    candidates = (
        db.query(Game)
        .filter(
            Game.igdb_enriched_at.isnot(None),
            ~exists().where(and_(UserGame.user_id == user.id, UserGame.game_id == Game.id)),
            # A different edition of an already-owned game (e.g. an owned
            # game's version_parent, or the same version_parent as one) —
            # a different Game row, so the exact-id check above misses it.
            ~func.coalesce(Game.igdb_version_parent, Game.igdb_id).in_(owned_canonical_ids),
            # Filter out DLC: category 0 = main game, 1 = DLC, 2 = expansion, etc.
            # NULL category is allowed (not yet enriched with category data)
            (Game.category == 0) | (Game.category.is_(None)),
        )
        .order_by(Game.igdb_rating.desc().nullslast())
        .limit(settings.catalog_size)
        .all()
    )

    # Filter out games with no genres (insufficient metadata), erotic content, dismissed/disliked, or wishlisted
    return {g.id for g in candidates if _passes_candidate_filters(g, excluded_ids, wishlist_ids, owned_names)}


def get_subscription_candidate_game_ids(user: User, db: Session) -> set[int]:
    """
    Games available through the user's subscriptions (Game Pass tier, PS
    Plus) — not owned, but accessible right now. See subscriptions.py and
    models.SubscriptionCatalogEntry.

    Unlike get_discover_candidate_game_ids, no igdb_rating ordering and no
    catalog_size cap: a subscription game is worth surfacing regardless of
    critical acclaim, and this pool is naturally small (hundreds of titles,
    not the full catalog). Still requires IGDB enrichment (scoring needs
    genres/embeddings either way) and applies the same DLC/erotic/dismissed/
    wishlisted filters as discover — those are about candidate quality, not
    where the game came from.
    """
    profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    if profile is None:
        return set()

    conditions = []
    if profile.has_gamepass and profile.gamepass_tier in subscriptions.GAMEPASS_TIER_SOURCES:
        gamepass_sources = subscriptions.GAMEPASS_TIER_SOURCES[profile.gamepass_tier]
        conditions.append(and_(
            SubscriptionCatalogEntry.source.in_(gamepass_sources),
            SubscriptionCatalogEntry.user_id.is_(None),
        ))
    if profile.has_ps_plus:
        conditions.append(and_(
            SubscriptionCatalogEntry.source == subscriptions.PS_PLUS,
            SubscriptionCatalogEntry.user_id == user.id,
        ))

    if not conditions:
        return set()

    excluded_ids = _excluded_feedback_game_ids(user, db)
    wishlist_ids = _wishlisted_game_ids(user, db)
    owned_canonical_ids = _owned_canonical_igdb_ids(user, db)
    owned_names = _owned_game_names(user, db)

    candidates = (
        db.query(Game)
        .join(SubscriptionCatalogEntry, SubscriptionCatalogEntry.game_id == Game.id)
        .filter(
            or_(*conditions),
            Game.igdb_enriched_at.isnot(None),
            ~exists().where(and_(UserGame.user_id == user.id, UserGame.game_id == Game.id)),
            ~func.coalesce(Game.igdb_version_parent, Game.igdb_id).in_(owned_canonical_ids),
            (Game.category == 0) | (Game.category.is_(None)),
        )
        .all()
    )

    return {g.id for g in candidates if _passes_candidate_filters(g, excluded_ids, wishlist_ids, owned_names)}


def get_new_releases_candidate_game_ids(user: User, db: Session) -> set[int]:
    """
    Recently released games — not owned, released within the lane's display
    window. See services.igdb_catalog.NEW_RELEASE_LANE_WINDOW_DAYS: a
    tighter window than the ingest buffer, applied here at read time so the
    lane's own freshness can be retuned without re-ingesting.

    Like get_subscription_candidate_game_ids, no igdb_rating ordering/cap —
    a brand-new release hasn't had time to earn critical acclaim yet, so
    gating on it here would defeat the whole point of the lane.

    Two extra guards, both confirmed live against a real bug: "Ghost of
    Yotei: Complete Edition" showed up here labeled "Released 22 days ago"
    despite not actually being out yet — a wrong/early first_release_date
    in IGDB's own data for a bundle/edition listing.
    - first_release_date <= now: the ingest query (fetch_new_releases_batch)
      already enforces this at write time, but nothing re-checked it here —
      belt-and-suspenders against a future-dated row reaching this pool by
      any other route.
    - igdb_status is NULL (never checked — the ~10k pre-existing catalog
      rows this isn't backfilled onto) or IN (0=released, 4=early_access):
      excludes a row IGDB itself says isn't out (alpha/beta/rumored/
      cancelled/delisted/offline) even when its date alone would pass.
    """
    from services.igdb_catalog import NEW_RELEASE_LANE_WINDOW_DAYS

    excluded_ids = _excluded_feedback_game_ids(user, db)
    wishlist_ids = _wishlisted_game_ids(user, db)
    owned_canonical_ids = _owned_canonical_igdb_ids(user, db)
    owned_names = _owned_game_names(user, db)
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=NEW_RELEASE_LANE_WINDOW_DAYS)

    candidates = (
        db.query(Game)
        .filter(
            Game.first_release_date.isnot(None),
            Game.first_release_date >= cutoff,
            Game.first_release_date <= now,
            Game.igdb_status.is_(None) | Game.igdb_status.in_([0, 4]),
            Game.igdb_enriched_at.isnot(None),
            ~exists().where(and_(UserGame.user_id == user.id, UserGame.game_id == Game.id)),
            ~func.coalesce(Game.igdb_version_parent, Game.igdb_id).in_(owned_canonical_ids),
            (Game.category == 0) | (Game.category.is_(None)),
        )
        .all()
    )

    return {g.id for g in candidates if _passes_candidate_filters(g, excluded_ids, wishlist_ids, owned_names)}


def get_upcoming_releases_candidate_game_ids(user: User, db: Session) -> set[int]:
    """
    Not-yet-released games matching the Coming Soon lane's display window —
    the mirror image of get_new_releases_candidate_game_ids, bounded
    forward instead of back. See
    services.igdb_catalog.UPCOMING_LANE_WINDOW_DAYS: a tighter window than
    the ingest buffer, applied here at read time, same pattern as New
    Releases.

    Does not require igdb_status to be set (a future date is a far harder
    signal to get backwards than a past one), but excludes a row IGDB's
    own status explicitly marks cancelled/delisted even if a stale future
    date is still sitting on it.
    """
    from services.igdb_catalog import UPCOMING_LANE_WINDOW_DAYS

    excluded_ids = _excluded_feedback_game_ids(user, db)
    wishlist_ids = _wishlisted_game_ids(user, db)
    owned_canonical_ids = _owned_canonical_igdb_ids(user, db)
    owned_names = _owned_game_names(user, db)
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=UPCOMING_LANE_WINDOW_DAYS)

    candidates = (
        db.query(Game)
        .filter(
            Game.first_release_date.isnot(None),
            Game.first_release_date > now,
            Game.first_release_date <= horizon,
            # NULL-safe: `~col.in_(...)` alone evaluates to SQL NULL (excluded,
            # not included) when igdb_status is NULL, since "unknown NOT IN
            # (...)" is unknown, not true — explicit is_(None) is required to
            # keep an unchecked-status row in the pool.
            Game.igdb_status.is_(None) | ~Game.igdb_status.in_([6, 8]),
            Game.igdb_enriched_at.isnot(None),
            ~exists().where(and_(UserGame.user_id == user.id, UserGame.game_id == Game.id)),
            ~func.coalesce(Game.igdb_version_parent, Game.igdb_id).in_(owned_canonical_ids),
            (Game.category == 0) | (Game.category.is_(None)),
        )
        .all()
    )

    return {g.id for g in candidates if _passes_candidate_filters(g, excluded_ids, wishlist_ids, owned_names)}


def get_mood_search_backlog_candidate_ids(user: User, db: Session) -> set[int]:
    """Owned, unplayed, not-hidden games — Mood Search's backlog pool. Id-only,
    same shape as this function's siblings above, so services/mood_search.py
    can rank it by query similarity rather than the flat rating-sort it used
    to get inline in api/llm_router.py."""
    rows = (
        db.query(UserGame.game_id)
        .filter(
            UserGame.user_id == user.id,
            UserGame.playtime_minutes == 0,
            UserGame.hidden.is_(False),
        )
        .all()
    )
    return {row[0] for row in rows}


# ── Shared scoring pieces ────────────────────────────────────────────────────
# The library ("what should I play from my backlog") and discover ("what should
# I buy next") pools differ only in which candidate games they draw from. Every
# scoring step below is common to both, and to the wishlist scorer.


def _candidate_feature_dict(game: Game) -> dict:
    """Candidate-side inputs for the learned ranker's feature vector.

    developer was missing here — liked_same_dev/disliked_same_dev
    (features.py) always compared against an empty string, pinning both
    features to 0.0 at inference regardless of what the model learned.
    """
    return {
        "genres": game.genres or [],
        "themes": game.themes or [],
        "game_modes": game.game_modes or [],
        "steam_tags": game.steam_tags or [],
        "developer": game.developer,
        "popularity_score": game.popularity_score or 0.0,
        "review_sentiment_score": game.review_sentiment_score or 0.0,
        "igdb_rating": game.igdb_rating or 0.0,
        "igdb_rating_count": game.igdb_rating_count or 0,
        "hltb_main": game.hltb_main or 0.0,
    }


def _predict_learned_scores(
    games: list[Game],
    user_profile_dict: dict,
    ranker_model,
    feature_names,
    scaler=None,
) -> dict[int, float]:
    """Learned-ranker score per game id. Empty dict when no model is loaded."""
    if ranker_model is None:
        return {}
    candidates_for_ranking = [
        {
            "game_id": game.id,
            "features": build_feature_vector(user_profile_dict, _candidate_feature_dict(game)),
        }
        for game in games
    ]
    learned_results = predict_scores(ranker_model, feature_names, candidates_for_ranking, scaler=scaler)
    return {r["game_id"]: r["learned_score"] for r in learned_results}


#: Below this many candidates, a std-dev over the ranker's predictions is
#: too noisy to trust either way (could look "saturated" by chance, or
#: look "discriminating" off two unrepresentative points) — treated as
#: insufficient evidence, same spirit as MIN_TRAINING_SAMPLES gating
#: whether training runs at all.
RANKER_MIN_DISCRIMINATION_POOL = 5
#: Confirmed live: the saturated ranker's real spread was ±0.003 — this
#: threshold sits well above that noise floor while still well below what
#: a genuinely discriminating model produces.
RANKER_MIN_DISCRIMINATION_STD = 0.05


def _ranker_is_discriminating(
    predictions: list[float],
    min_std: float = RANKER_MIN_DISCRIMINATION_STD,
    min_pool: int = RANKER_MIN_DISCRIMINATION_POOL,
) -> bool:
    """
    Whether the loaded learned ranker's predictions over THIS request's
    actual candidate pool spread out enough to mean anything, rather than
    collapsing to a near-constant value regardless of input — the
    confirmed live failure mode (predict_proba outputting ~0.96±0.003 for
    every candidate). A model file existing on disk was previously the
    only gate (`using_learned_ranker = ranker_model is not None`); this
    lets a future retrain that actually works re-enable itself without a
    manual weight flip, while a saturated one stays silently excluded.
    """
    if len(predictions) < min_pool:
        return False
    return float(np.std(predictions)) >= min_std


def quality_prior_score(
    game: Game,
    user_avg_playtime_hours: Optional[float],
    global_mean_rating: float,
) -> float:
    """
    The learned ranker's replacement share (RankingWeights.quality) — a
    quality signal independent of taste-similarity, combining three facts
    about the game itself rather than the user's history. Deliberately
    excludes popularity/niche: novelty_score already inversely uses
    popularity_score, so a popularity-based quality boost here would
    fight that axis instead of complementing it.

    - IGDB rating, Bayesian-shrunk toward the catalog mean by vote count
      (C=50 pseudo-votes) — a 100/100 rating from 3 votes pulls hard
      toward the mean, while an 85/100 from 5,000 votes barely moves.
      Without this, a handful of enthusiast ratings could outrank a
      broadly-validated one.
    - Review sentiment (already on [-1, 1] since Phase 0's normalize_
      features fix), rescaled to [0, 1] the same way.
    - Length-fit vs. the user's own average playtime, using the same
      ratio bands rec_strength.py's hltb_fit_boost/length_mismatch_penalty
      encode (±30% = full credit, ±50% = partial, beyond that none) —
      continuous here rather than discrete tiers, since this feeds a
      ranking score rather than a chip.
    """
    SHRINKAGE_PSEUDO_VOTES = 50

    rating_count = game.igdb_rating_count or 0
    if game.igdb_rating is not None:
        shrunk_rating = (
            rating_count * game.igdb_rating + SHRINKAGE_PSEUDO_VOTES * global_mean_rating
        ) / (rating_count + SHRINKAGE_PSEUDO_VOTES)
        rating_component = shrunk_rating / 100.0
    else:
        rating_component = global_mean_rating / 100.0

    sentiment = game.review_sentiment_score
    sentiment_component = (sentiment + 1.0) / 2.0 if sentiment is not None else 0.5

    if game.hltb_main and user_avg_playtime_hours:
        ratio = game.hltb_main / max(user_avg_playtime_hours, 1.0)
        if 0.7 <= ratio <= 1.3:
            length_component = 1.0
        elif 0.5 <= ratio <= 1.5:
            length_component = 0.6
        elif 0.3 <= ratio <= 2.0:
            length_component = 0.3
        else:
            length_component = 0.0
    else:
        length_component = 0.5  # No length data or no user history — neutral.

    return (rating_component + sentiment_component + length_component) / 3.0


def _global_mean_igdb_rating(db: Session) -> float:
    """
    Catalog-wide mean IGDB rating, used as quality_prior_score's shrinkage
    target — computed once per ranking call (like `weights`), not
    hardcoded, since the real distribution is a cheap, already-indexed
    aggregate query. Falls back to a neutral midpoint when no game has a
    rating yet (empty/fresh catalog).
    """
    mean_rating = db.query(func.avg(Game.igdb_rating)).filter(Game.igdb_rating.isnot(None)).scalar()
    return float(mean_rating) if mean_rating is not None else 65.0


def _hybrid_score(
    weights: RankingWeights,
    content_score: float,
    learned_score: float,
    quality_score: float,
    novelty_score: float,
) -> float:
    """
    Weighted blend of all four ranking components. `using_learned_ranker`
    no longer gates the formula's shape (it used to: no ranker meant
    content_score alone, bypassing novelty/quality entirely) — it's a
    display/logging flag only. A retired or non-discriminating ranker is
    excluded purely via `weights.learned == 0.0` (RankingConfig), the same
    mechanism that already exists for every other weight.
    """
    return (
        weights.content * content_score
        + weights.learned * learned_score
        + weights.quality * quality_score
        + weights.novelty * novelty_score
    )


def candidate_embedding_for(game: Game, embedding_cache: Optional[dict] = None):
    """A game's metadata embedding — the stored one if enriched (the
    embed-game-metadata-hourly task backfills these), else computed on the
    fly and not saved, to avoid transaction issues during generation.

    embedding_cache: an optional per-request dict[game_id, embedding|None].
    The scoring loop and diversity-badge assignment both call this for the
    same candidate within one request — passing a shared dict avoids
    recomputing (or re-fetching the stored vector for) the same game twice.
    Defaults to None, preserving today's uncached behavior for callers that
    don't opt in."""
    if embedding_cache is not None and game.id in embedding_cache:
        return embedding_cache[game.id]
    candidate_embedding = get_game_embedding(game)
    if candidate_embedding is None:
        candidate_embedding = embed_game_metadata(game)
    if embedding_cache is not None:
        embedding_cache[game.id] = candidate_embedding
    return candidate_embedding


def _diversity_badge_for(
    game: Game, user_taste_embedding, user_profile_dict: dict, embedding_cache: Optional[dict] = None
):
    """Multi-factor diversity badge for one candidate. Returns (badge, score)."""
    return calculate_diversity_badge_multifactor(
        candidate_embedding=candidate_embedding_for(game, embedding_cache),
        user_taste_embedding=user_taste_embedding,
        candidate_genres=game.genres or [],
        candidate_themes=game.themes or [],
        user_genre_playcounts=user_profile_dict.get("genre_playcounts", {}),
        user_genre_playtimes=user_profile_dict.get("genre_playtimes", {}),
        user_themes_played=user_profile_dict.get("themes_played", set()),
        total_played_games=user_profile_dict.get("total_played_games", 0),
        total_playtime=user_profile_dict.get("total_playtime", 0.0),
    )


def _semantic_similarity_for(
    game: Game, user_taste_embedding, embedding_cache: Optional[dict] = None
) -> Optional[float]:
    """Cosine similarity between a candidate's metadata embedding and the
    user's taste embedding, or None when either is unavailable (a brand-new
    user with no taste embedding yet, or a candidate with too little
    metadata to embed at all — calculate_diversity_badge_multifactor's own
    "Insufficient data" case)."""
    if user_taste_embedding is None:
        return None
    candidate_embedding = candidate_embedding_for(game, embedding_cache)
    if candidate_embedding is None:
        return None
    return cosine_similarity_vectors(candidate_embedding, user_taste_embedding)


def _dedupe_editions(scored: list[tuple], games_by_id: dict) -> list[tuple]:
    """
    Keep only the best-scored representative per "same underlying game"
    family — two unowned editions of the same release (e.g. Shadow of
    Mordor and its Game of the Year Edition) are separate Game rows and
    can both score well independently, so without this both occupy a slot
    in the same batch as if they were different games. The exclusion in
    get_discover_candidate_game_ids only keeps a sibling of something
    *owned* out of the pool in the first place — it does nothing once two
    unowned siblings are both already candidates.

    Assumes `scored` is already sorted descending by score, so the first
    occurrence of a canonical id is the one worth keeping. Canonical id
    mirrors the coalesce(igdb_version_parent, igdb_id) used for the owned-
    edition exclusion, falling back further to the row's own id so a game
    IGDB has no match for at all never collides with anything else.

    Also catches a second, distinct case with no version_parent link at
    all: two Game rows for the exact same release under two different
    igdb_ids. Confirmed live: "Crimson Desert Enhanced" ingested twice
    (igdb_id 125633 and 414979, presumably a real IGDB-side re-listing) —
    the canonical-id check above has nothing to unify them on, since
    neither row points at the other. A second pass on normalized exact
    name catches this the same way _is_edition_of_an_owned_game already
    treats an exact name match as "the same game," not just "an edition
    of" it. Gated to games with a real igdb_id on both sides — two
    catalog-unmatched rows sharing a name is far more likely coincidental
    (or a data gap) than the same real release.
    """
    seen_canonical_ids = set()
    seen_names = set()
    deduped = []
    for entry in scored:
        game = games_by_id[entry[0]]
        canonical_id = game.igdb_version_parent or game.igdb_id or f"g{game.id}"
        if canonical_id in seen_canonical_ids:
            continue
        normalized_name = (
            _normalize_for_name_match(game.name)
            if game.name and game.igdb_id is not None
            else None
        )
        if normalized_name and normalized_name in seen_names:
            continue
        seen_canonical_ids.add(canonical_id)
        if normalized_name:
            seen_names.add(normalized_name)
        deduped.append(entry)
    return deduped


def blend_semantic_similarity(content_score: float, semantic_sim: Optional[float]) -> float:
    """
    TF-IDF (exact genre/theme/tag/mode overlap) and embedding similarity
    (meaning-level closeness TF-IDF's bag-of-words can miss — two games
    that "feel" similar without sharing exact tag words) are two views of
    the same "how content-similar is this" question, so this blends them
    rather than adding a whole new axis to _hybrid_score/RankingConfig.
    A 70/30 split keeps the newer, less-proven signal from dominating the
    established one; content_score passes through unchanged when no
    semantic score is available.
    """
    if semantic_sim is None:
        return content_score
    return 0.7 * content_score + 0.3 * semantic_sim


def _theme_jaccard(a: Game, b: Game) -> float:
    """
    Fraction of the two games' COMBINED themes that are actually shared
    (intersection / union) — confirmed live, three separate real cases,
    that this cleanly separates a genuinely similar game from one that
    only shares a couple of the most generic genre words:

    - Grim Dawn (Action/Fantasy/Horror/Open world) vs Terraria (adds Sci-fi/
      Survival/Sandbox): Jaccard 0.57, vs Stardew Valley (only Fantasy in
      common, plus Business/Sandbox/Romance of its own): Jaccard 0.14 —
      Terraria is clearly the better match, but the blended TF-IDF/semantic
      score alone had them at 0.663 vs 0.66, an unusable margin.
    - Dragon Age II (Action/Fantasy) vs Monster Hunter: World (exact same
      two themes): Jaccard 1.0, vs Undertale (shares only Fantasy, adds
      Horror/Comedy/Drama of its own): Jaccard 0.2 — yet the blended score
      alone ranked Undertale ABOVE Monster Hunter (0.577 vs 0.539).
    - Stellar Blade vs NieR:Automata (shares Action + Science fiction):
      Jaccard 0.4, vs God of War (shares only Action, adds Historical):
      Jaccard 0.25 — matches this session's own earlier, separately-
      confirmed conclusion that NieR:Automata was the closer real match.

    Genres aren't used here on purpose: the catalog's genre vocabulary is
    small enough (RPG, Adventure, Indie, Action, ...) that most broadly-
    similar games share most of it, so it barely discriminates — themes
    (Horror, Historical, Romance, Business, Sandbox, ...) are the signal
    that actually distinguishes "shallow tag overlap" from "genuinely
    similar game."
    """
    a_themes = set(a.themes or [])
    b_themes = set(b.themes or [])
    union = a_themes | b_themes
    if not union:
        return 0.0
    return len(a_themes & b_themes) / len(union)


#: Below this raw theme Jaccard, a "most similar to X" comparison is
#: WEAK — see classify_comparison_strength's own docstring for the
#: quantitative precedent (_theme_jaccard's docstring: ~0.14-0.25 = a
#: shallow, single-generic-theme match; ~0.4-1.0 = genuinely similar).
#: Set at the bottom of the documented "strong" band, with headroom.
WEAK_COMPARISON_JACCARD_MAX = 0.25


def classify_comparison_strength(candidate: Game, seed: Game) -> str:
    """
    How good a "most similar to X" comparison actually is — strong / weak
    / ungrounded — graded on RAW theme Jaccard overlap, not the blended
    TF-IDF+semantic+jaccard score most_similar_seed_games_blended returns
    for ranking/display. _theme_jaccard's own docstring is the evidence
    that blended score does NOT separate a weak comparison from a strong
    one: two real cases sat within a point of each other on it (0.663 vs
    0.660) despite one sharing only a single generic "Fantasy" theme —
    theme Jaccard is the axis that actually discriminates.

    "ungrounded", not "weak", when either game has zero themes recorded
    at all: that's a missing-data case (an IGDB enrichment gap), not a
    bad-match case, and collapsing it into "weak" would blame the ranker
    for a data problem it has no control over.
    """
    if not (candidate.themes or []) or not (seed.themes or []):
        return "ungrounded"
    jaccard = _theme_jaccard(candidate, seed)
    return "strong" if jaccard >= WEAK_COMPARISON_JACCARD_MAX else "weak"


def _top_similar_seed_and_strength(
    db: Session, candidate_game_id: int, seed_ids: list[int]
) -> tuple[Optional[int], Optional[str]]:
    """
    The single most-similar seed game a persisted recommendation's "why
    you'd like this" explanation would cite, and how strong that specific
    comparison is — computed once at save time (not at explanation-
    request time) so a "weak comparison rate" can be read straight off
    the persisted batch later, not recomputed per row on read.

    Reuses most_similar_seed_games_blended's own top-1 pick (the actual
    comparison a real explanation would show) rather than re-ranking by
    Jaccard directly — the point is to grade the comparison the player
    would actually see, not to pick a different one.
    """
    if not seed_ids:
        return None, None
    top = most_similar_seed_games_blended(db, candidate_game_id, seed_ids, top_n=1)
    if not top:
        return None, None
    top_seed_id, _ = top[0]
    candidate = db.query(Game).filter(Game.id == candidate_game_id).first()
    seed = db.query(Game).filter(Game.id == top_seed_id).first()
    if candidate is None or seed is None:
        return top_seed_id, None
    return top_seed_id, classify_comparison_strength(candidate, seed)


def _best_matching_seed_content_scores(
    candidate_games: list[Game],
    seed_ids: list[int],
    seeds_by_id: dict[int, Game],
) -> dict[int, float]:
    """
    Per-candidate "best single seed match" score, blended with theme
    overlap the same 0.6/0.4 way most_similar_seed_games_blended already
    does for explanations — this is that same correction reaching
    RANKING, not just the explanation text next to it. One batched
    candidate×seed similarity call (content_model.batch_best_seed_
    similarity), not one call per candidate.

    Ranking previously only compared a candidate against the AVERAGED
    seed centroid (get_seed_weights addresses the dilution there), never
    against individual seeds — so a candidate that's a near-perfect match
    for exactly one strongly-loved game, but only mediocre on average,
    never got credit for that. This is the max-over-seeds term: content_
    score folds in max(centroid similarity, best single-seed match).
    """
    candidate_ids = [g.id for g in candidate_games]
    best_by_candidate = batch_best_seed_similarity(candidate_ids, seed_ids)
    candidates_by_id = {g.id: g for g in candidate_games}

    scores: dict[int, float] = {}
    for candidate_id, (best_seed_id, tfidf_sim) in best_by_candidate.items():
        candidate = candidates_by_id.get(candidate_id)
        seed = seeds_by_id.get(best_seed_id)
        if candidate is None or seed is None:
            scores[candidate_id] = tfidf_sim
            continue
        scores[candidate_id] = 0.6 * tfidf_sim + 0.4 * _theme_jaccard(candidate, seed)
    return scores


def most_similar_seed_games_blended(
    db: Session,
    candidate_game_id: int,
    seed_game_ids: list[int],
    top_n: int = 2,
) -> list[tuple[int, float]]:
    """
    Which of the player's own games this one candidate is most like — same
    purpose as content_model.most_similar_seed_games (grounding a "why
    you'd like this" explanation in a specific reason), blended with
    semantic embedding similarity for the same reason blend_semantic_
    similarity exists: pure genre/theme keyword overlap can rank a shallow
    tag match above a deeper thematic one that just doesn't happen to share
    as many exact tag words.

    Confirmed live: recommending "Stellar Blade" (Action; Sci-fi) against a
    player's owned "God of War" (RPG/Hack and slash/Adventure; Fantasy) and
    "NieR:Automata" (RPG/Hack and slash; Sci-fi, Fantasy, Drama) — TF-IDF
    alone ranked God of War first purely because it matches one more raw
    genre token (3/3 vs NieR's 2/3), even though NieR's theme match
    ("Science fiction") and actual premise (androids reclaiming a
    machine-dystopia on a ravaged Earth) are the far closer real
    comparison. The embedding (now correctly including description text —
    see the embed-game-description fix) captures that meaning-level
    closeness TF-IDF's bag-of-words weighting can't.

    Widens the TF-IDF candidate pool before blending (top_n * 3, min 6) so
    a strong semantic match that would have ranked just outside pure-
    TF-IDF's own top N still gets a chance to surface once blended in.

    Never returns a seed that is the same underlying release as the
    candidate under a different Game row (see _is_same_underlying_game) —
    that isn't a "similar" game, it's a literal self-reference, and would
    otherwise produce a nonsensical explanation like "similar to games you
    enjoy such as {the candidate's own base game}".
    """
    from recommender.content_model import most_similar_seed_games as _tfidf_most_similar

    tfidf_pairs = _tfidf_most_similar(candidate_game_id, seed_game_ids, top_n=max(top_n * 3, 6))
    if not tfidf_pairs:
        return []

    candidate = db.query(Game).filter(Game.id == candidate_game_id).first()
    pool_ids = [gid for gid, _ in tfidf_pairs]
    seeds_by_id = {g.id: g for g in db.query(Game).filter(Game.id.in_(pool_ids)).all()}

    if candidate is not None:
        tfidf_pairs = [
            (gid, score) for gid, score in tfidf_pairs
            if gid not in seeds_by_id or not _is_same_underlying_game(candidate, seeds_by_id[gid])
        ]
    if not tfidf_pairs:
        return []

    candidate_embedding = candidate_embedding_for(candidate) if candidate else None
    if candidate_embedding is None:
        return tfidf_pairs[:top_n]

    blended = []
    for game_id, tfidf_score in tfidf_pairs:
        seed = seeds_by_id.get(game_id)
        semantic_sim = None
        if seed is not None:
            seed_embedding = candidate_embedding_for(seed)
            if seed_embedding is not None:
                semantic_sim = cosine_similarity_vectors(candidate_embedding, seed_embedding)
        score = blend_semantic_similarity(tfidf_score, semantic_sim)
        # See _theme_jaccard's own docstring for three separate real cases
        # where this score alone put a shallow, generic-tag-only match
        # (e.g. Stardew Valley, sharing only "Fantasy") within a point or
        # two of a genuinely similar game (e.g. Terraria, sharing four
        # themes including Horror) — nowhere near a usable margin. Themes
        # discriminate far better than the blended score does on its own.
        if seed is not None:
            score = 0.6 * score + 0.4 * _theme_jaccard(candidate, seed)
        blended.append((game_id, score))

    blended.sort(key=lambda pair: pair[1], reverse=True)
    return blended[:top_n]


def _result_row(
    game: Game,
    score: float,
    content_score: float,
    learned_score: float,
    quality_prior_score: float,
    novelty_score: float,
    using_learned_ranker: bool,
    diversity_badge,
    diversity_score,
) -> dict:
    """The row shape every recommendation endpoint returns."""
    return {
        "game_id": game.id,
        "steam_appid": game.steam_appid,
        "name": game.name,
        "header_image": game.header_image,
        "score": round(score, 4),
        "als_score": 0.0,
        "content_score": round(content_score, 4),
        "learned_score": round(learned_score, 4),
        "quality_prior_score": round(quality_prior_score, 4),
        "novelty_score": round(novelty_score, 4),
        "using_learned_ranker": using_learned_ranker,
        "diversity_badge": diversity_badge,
        "diversity_score": round(diversity_score, 4) if diversity_score is not None else None,
    }


_ROTATION_LOOKBACK_BATCHES = 5
_ROTATION_PENALTY_PER_REPEAT = 0.03
_ROTATION_PENALTY_CAP = 0.12
# Steeper penalty for a game delivered repeatedly with confirmed ZERO views —
# not just unliked (the baseline case above), genuinely scrolled past unread.
_ROTATION_PENALTY_PER_REPEAT_UNVIEWED = 0.05
_ROTATION_PENALTY_CAP_UNVIEWED = 0.18


def _repeat_delivery_penalties(user_id: int, db: Session, context: Optional[str] = None) -> dict[int, float]:
    """
    A small decaying score penalty for games delivered repeatedly across the
    user's last few batches without a subsequent like — so near-tied
    candidates rotate across refreshes instead of the ranking looking frozen,
    as a side effect of delivery history that's already being logged rather
    than literal randomness undermining trust in the ranking. A like clears
    the penalty outright: repetition is only a problem when a game keeps
    being shown and ignored, not when it's genuinely core to the user's taste.

    context: which lane's delivery history to rotate against. None (the
    default, and what library/discover/new-releases pass) reads only rows
    with a NULL RecommendationDelivered.context — the legacy shared stream —
    so a lane that stamps its own context (Continue Playing) neither crowds
    those lanes out of their 5-batch window nor gets crowded out by them.

    Viewed/interacted-aware: a real click or wishlist-save is as strong a
    "keep showing me this" signal as a like, so it clears the penalty the
    same way. A confirmed viewport view without further action keeps the
    baseline penalty (it was at least looked at). A game delivered
    repeatedly with confirmed ZERO views gets a steeper penalty — being
    scrolled past unread every time is a stronger "stop showing this" signal
    than delivery count alone.
    """
    # Grouped rather than SELECT DISTINCT + ORDER BY delivered_at — Postgres
    # rejects that combination when the order column isn't in the select
    # list. Ordering by each batch's own most recent delivery is also the
    # semantically correct "most recent batches" ordering.
    recent_batch_ids = [
        row[0] for row in (
            db.query(
                RecommendationDelivered.recommendation_batch_id,
                func.max(RecommendationDelivered.delivered_at).label("last_delivered_at"),
            )
            .filter(
                RecommendationDelivered.user_id == user_id,
                RecommendationDelivered.context == context
                if context is not None
                else RecommendationDelivered.context.is_(None),
            )
            .group_by(RecommendationDelivered.recommendation_batch_id)
            .order_by(func.max(RecommendationDelivered.delivered_at).desc())
            .limit(_ROTATION_LOOKBACK_BATCHES)
            .all()
        )
    ]
    if not recent_batch_ids:
        return {}

    liked_game_ids = {
        row[0] for row in (
            db.query(RecommendationFeedback.game_id)
            .filter(
                RecommendationFeedback.user_id == user_id,
                RecommendationFeedback.feedback_type == "like",
                RecommendationFeedback.removed_at.is_(None),
            )
            .all()
        )
    }

    delivered_rows = (
        db.query(RecommendationDelivered.id, RecommendationDelivered.game_id)
        .filter(
            RecommendationDelivered.user_id == user_id,
            RecommendationDelivered.recommendation_batch_id.in_(recent_batch_ids),
        )
        .all()
    )
    game_id_by_delivered_id = {row[0]: row[1] for row in delivered_rows}
    delivered_ids = list(game_id_by_delivered_id)

    viewed_game_ids: set[int] = set()
    interacted_game_ids: set[int] = set()
    if delivered_ids:
        viewed_game_ids = {
            game_id_by_delivered_id[row[0]]
            for row in db.query(RecommendationViewed.delivered_id)
            .filter(RecommendationViewed.delivered_id.in_(delivered_ids))
            .all()
        }
        interacted_game_ids = {
            game_id_by_delivered_id[row[0]]
            for row in db.query(RecommendationInteracted.delivered_id)
            .filter(RecommendationInteracted.delivered_id.in_(delivered_ids))
            .all()
        }

    penalties: dict[int, float] = {}
    for game_id, delivery_count in (
        db.query(RecommendationDelivered.game_id, func.count(RecommendationDelivered.id))
        .filter(
            RecommendationDelivered.user_id == user_id,
            RecommendationDelivered.recommendation_batch_id.in_(recent_batch_ids),
        )
        .group_by(RecommendationDelivered.game_id)
        .all()
    ):
        if game_id in liked_game_ids or game_id in interacted_game_ids or delivery_count <= 1:
            continue
        if game_id in viewed_game_ids:
            penalties[game_id] = min(
                _ROTATION_PENALTY_PER_REPEAT * (delivery_count - 1), _ROTATION_PENALTY_CAP
            )
        else:
            penalties[game_id] = min(
                _ROTATION_PENALTY_PER_REPEAT_UNVIEWED * (delivery_count - 1), _ROTATION_PENALTY_CAP_UNVIEWED
            )
    return penalties


def _generate_ranked_recommendations(
    user: User,
    db: Session,
    n: int,
    context: str,
    resolve_candidate_ids,
    delivery_context: Optional[str] = None,
) -> list[dict]:
    """
    The hybrid ranking pipeline, shared by the library and discover pools.

    `context` ("library" or "discover") selects nothing but the log wording;
    `resolve_candidate_ids(seed_ids)` supplies the candidate pool. Scoring, MMR
    reranking and diversity badges are identical for both.

    `delivery_context` is a SEPARATE, optional knob for
    _repeat_delivery_penalties' own RecommendationDelivered.context column
    — defaults to None so every existing caller (library/discover/
    new-releases) keeps sharing today's one un-contextualized rotation
    stream, unchanged. Only a lane that genuinely needs isolation from
    that shared stream (e.g. upcoming-releases, which regenerates daily
    over a much wider date spread than discover's own churn) should pass
    a real value here — same mechanism Continue Playing already uses via
    its own CONTINUE_PLAYING_CONTEXT, just threaded through the shared
    pipeline instead of a bespoke one.
    """
    seed_ids_list = get_seed_game_ids(user, db)
    if not seed_ids_list:
        logger.info(
            "No played games for user %s — cannot generate %s recommendations",
            user.id,
            context,
        )
        return []

    candidate_ids = resolve_candidate_ids(set(seed_ids_list))
    if not candidate_ids:
        logger.info("No %s candidates for user %s — nothing to recommend", context, user.id)
        return []

    weights = get_active_ranking_config(db)

    # Weight the taste centroid by each seed's implicit taste strength —
    # see get_seed_weights' own docstring for why an unweighted mean
    # dilutes a genuinely strong match down to the same influence as one
    # that barely cleared the seed threshold.
    seed_weights = get_seed_weights(user, db, set(seed_ids_list))
    seeds_by_id = {g.id: g for g in db.query(Game).filter(Game.id.in_(seed_ids_list)).all()}

    # Content-based similarity (requires trained model + IGDB data)
    content_results = recommend_content(
        seed_ids_list,
        n=SCORING_POOL_SIZE,
        include_only_ids=candidate_ids,
        weights=seed_weights,
    )

    used_igdb_fallback = False
    if not content_results:
        used_igdb_fallback = True
        logger.warning(
            "[recommender] ranker_fallback=igdb_rating context=%s user=%s "
            "reason=content_model_missing_or_no_overlap seeds=%d candidates=%d",
            context,
            user.id,
            len(seed_ids_list),
            len(candidate_ids),
        )
        fallback_games = (
            db.query(Game)
            .filter(Game.id.in_(candidate_ids))
            .order_by(Game.igdb_rating.desc().nullslast())
            .limit(SCORING_POOL_SIZE)
            .all()
        )
        content_results = [(g.id, round((g.igdb_rating or 50) / 100, 4)) for g in fallback_games]

    content_scores = {gid: score for gid, score in content_results}

    ranker_model, feature_names, _, ranker_scaler = load_ranker_model(str(RANKER_MODEL_PATH))
    user_profile_dict = build_user_profile_dict(user, db)
    user_taste_embedding = user_profile_dict.get("taste_embedding")

    candidate_games = db.query(Game).filter(Game.id.in_(list(content_scores))).all()
    games_by_id = {game.id: game for game in candidate_games}

    learned_scores = _predict_learned_scores(
        candidate_games, user_profile_dict, ranker_model, feature_names, scaler=ranker_scaler
    )
    # A model file existing isn't enough — see _ranker_is_discriminating's
    # own docstring. Evaluated over this request's actual candidate pool.
    using_learned_ranker = ranker_model is not None and _ranker_is_discriminating(
        list(learned_scores.values())
    )

    user_avg_playtime_minutes = db.query(func.avg(UserGame.playtime_minutes)).filter(
        UserGame.user_id == user.id, UserGame.playtime_minutes > 0
    ).scalar()
    user_avg_playtime_hours = float(user_avg_playtime_minutes) / 60.0 if user_avg_playtime_minutes else None
    global_mean_rating = _global_mean_igdb_rating(db)
    best_seed_scores = _best_matching_seed_content_scores(candidate_games, seed_ids_list, seeds_by_id)

    repeat_penalties = _repeat_delivery_penalties(user.id, db, context=delivery_context)

    # Shared across this request's scoring loop and diversity-badge
    # assignment below — both call candidate_embedding_for per candidate.
    embedding_cache: dict = {}

    scored = []
    for game in candidate_games:
        content_score = content_scores.get(game.id, 0.0)
        content_score = blend_semantic_similarity(
            content_score, _semantic_similarity_for(game, user_taste_embedding, embedding_cache)
        )
        # One strongly-loved seed should be able to outweigh a diluted
        # centroid match — see _best_matching_seed_content_scores' own
        # docstring. Never lowers content_score, only raises it.
        content_score = max(content_score, best_seed_scores.get(game.id, 0.0))
        learned_score = learned_scores.get(game.id, content_score)  # Fallback to content
        quality_score = quality_prior_score(game, user_avg_playtime_hours, global_mean_rating)
        # `or 0.5` would silently treat a real, legitimately-zero
        # popularity_score (a game with igdb_rating_count=0 — see
        # calculate_popularity_score's own docstring) the same as "unset,"
        # collapsing a maximally-novel game down to the neutral 0.5
        # fallback. Only a genuine None (never enriched at all) should
        # fall back.
        novelty_score = 1.0 - (game.popularity_score if game.popularity_score is not None else 0.5)  # Less popular = more novel
        hybrid_score = _hybrid_score(weights, content_score, learned_score, quality_score, novelty_score)
        hybrid_score = max(0.0, hybrid_score - repeat_penalties.get(game.id, 0.0))
        scored.append((
            game.id,
            hybrid_score,
            content_score,
            learned_score,
            quality_score,
            novelty_score,
        ))

    scored.sort(key=lambda x: x[1], reverse=True)
    scored = _dedupe_editions(scored, games_by_id)

    # λ = exploration_preference (0.0 = pure diversity, 1.0 = pure relevance).
    # Matches UserProfile.exploration_preference's own default — see there for why.
    user_profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    exploration_preference = user_profile.exploration_preference if user_profile else 0.35

    mmr_candidates = [
        {
            "game_id": gid,
            "steam_appid": games_by_id[gid].steam_appid,
            "name": games_by_id[gid].name,
            "header_image": games_by_id[gid].header_image,
            "score": hybrid_score,
            "genres": games_by_id[gid].genres or [],
            "themes": games_by_id[gid].themes or [],
            "steam_tags": games_by_id[gid].steam_tags or [],
            "als_score": 0.0,
            "content_score": content_score,
            "learned_score": learned_score,
            "quality_prior_score": quality_score,
            "novelty_score": novelty_score,
            "using_learned_ranker": using_learned_ranker,
        }
        for gid, hybrid_score, content_score, learned_score, quality_score, novelty_score in scored
    ]

    # theme_key/tags_key: richer redundancy similarity than genre-only
    # Jaccard, whose small vocabulary made an oversized diversity penalty
    # effectively ban the top game's genre family from the rest of the
    # list. genre_cap_ratio: a gentle cap replacing that ban outright —
    # up to a quarter of the batch may share a primary genre before an
    # extra penalty discourages more, rather than the old all-or-nothing
    # similarity penalty.
    reranked = mmr_rerank(
        mmr_candidates,
        lambda_param=exploration_preference,
        top_k=n,
        genre_key="genres",
        score_key="score",
        theme_key="themes",
        tags_key="steam_tags",
        genre_cap_ratio=0.25,
    )

    logger.info(
        "Generating semantic diversity badges (%s) for user %s: λ=%.2f, has_taste_embedding=%s",
        context,
        user.id,
        exploration_preference,
        user_taste_embedding is not None,
    )

    results = []
    for idx, item in enumerate(reranked):
        game = games_by_id[item["game_id"]]
        diversity_badge, diversity_score = _diversity_badge_for(
            game, user_taste_embedding, user_profile_dict, embedding_cache
        )

        if idx == 0:
            logger.info(
                "First %s recommendation: game='%s', badge='%s', score=%.3f",
                context,
                item["name"],
                diversity_badge,
                diversity_score if diversity_score is not None else 0.0,
            )

        results.append(_result_row(
            game,
            item["score"],
            item["content_score"],
            item["learned_score"],
            item["quality_prior_score"],
            item["novelty_score"],
            item["using_learned_ranker"],
            diversity_badge,
            diversity_score,
        ))

    ranker = "igdb_rating_fallback" if used_igdb_fallback else "content_similarity"
    logger.info(
        "Generated %d %s recommendations for %s (ranker=%s, seeds=%d, candidates=%d, learned_ranker=%s, λ=%.2f)",
        len(results),
        context,
        user.id,
        ranker,
        len(seed_ids_list),
        len(candidate_ids),
        using_learned_ranker,
        exploration_preference,
    )
    return results


def generate_discover_recommendations(user: User, db: Session, n: int = 20) -> list[dict]:
    """
    Returns up to n discover recommendations (games not in the user's library),
    ranked by hybrid scoring (content + learned + novelty). Live only — not persisted.

    Candidates union the general discover pool with subscription-catalog
    games (Game Pass/PS Plus, if enabled) so both flow through the exact same
    scoring path — a subscription game isn't ranked differently, only made
    eligible when it otherwise wouldn't be (see get_subscription_candidate_game_ids
    for why it skips the discover pool's rating cutoff and size cap).
    """
    def resolve_candidate_ids(seed_ids):
        return get_discover_candidate_game_ids(user, db) | get_subscription_candidate_game_ids(user, db)

    return _generate_ranked_recommendations(
        user,
        db,
        n,
        context="discover",
        resolve_candidate_ids=resolve_candidate_ids,
    )


def generate_recommendations(user: User, db: Session, n: int = 20) -> list[dict]:
    """
    Returns up to n recommendations from the user's own backlog,
    ranked by hybrid scoring (content + learned + novelty).
    """
    return _generate_ranked_recommendations(
        user,
        db,
        n,
        context="library",
        resolve_candidate_ids=lambda seed_ids: get_candidate_game_ids(user, db, seed_ids),
    )


def generate_new_releases_recommendations(user: User, db: Session, n: int = 10) -> list[dict]:
    """
    Returns up to n recently-released games (see
    get_new_releases_candidate_game_ids), ranked by the same hybrid scoring
    as discover — not a bespoke chronological/recency sort. The candidate
    pool's date window already supplies recency; content/quality/novelty
    scoring degrades gracefully to a constant-plus-content-similarity blend
    when a candidate has no accumulated rating/sentiment/HLTB data yet
    (exactly the common case here), which is the useful behavior: rank by
    fit to this user's taste among what's new, not by raw release date.
    Live only — not persisted, same as discover.
    """
    return _generate_ranked_recommendations(
        user,
        db,
        n,
        context="new_releases",
        resolve_candidate_ids=lambda seed_ids: get_new_releases_candidate_game_ids(user, db),
    )


#: Delivery-rotation context for the Coming Soon lane — kept isolated from
#: discover/new-releases' shared, un-contextualized stream (see
#: _generate_ranked_recommendations' delivery_context docstring). Without
#: this, a game surfaced in Discover today could suppress it in Coming Soon
#: tomorrow, or vice versa — real cross-lane pollution, not hypothetical,
#: since discover has no release-date filter of its own.
UPCOMING_RELEASES_DELIVERY_CONTEXT = "upcoming_releases"


def generate_upcoming_releases_recommendations(user: User, db: Session, n: int = 30) -> list[dict]:
    """
    Returns up to n not-yet-released games (see
    get_upcoming_releases_candidate_game_ids) matching this user's taste,
    reusing the exact same hybrid scoring pipeline as discover/new-releases
    — quality/novelty degrade gracefully to neutral constants for a
    metadata-sparse unreleased game, same as new-releases' own reasoning.

    n=30, not 10: this lane spans a 90-day window, not "today's picks".

    The one real deviation from new-releases' mirror: relevance decides
    WHICH games make the list (the scoring pipeline, unchanged); the
    final list is then re-sorted by first_release_date ascending before
    returning, so the lane reads as a calendar — soonest release first —
    rather than a ranked list. No existing lane in this codebase separates
    admission from display order this way; this is a new pattern here, not
    a reuse.
    """
    results = _generate_ranked_recommendations(
        user,
        db,
        n,
        context="upcoming_releases",
        resolve_candidate_ids=lambda seed_ids: get_upcoming_releases_candidate_game_ids(user, db),
        delivery_context=UPCOMING_RELEASES_DELIVERY_CONTEXT,
    )
    if not results:
        return results

    release_dates = {
        gid: date
        for gid, date in db.query(Game.id, Game.first_release_date)
        .filter(Game.id.in_([r["game_id"] for r in results]))
        .all()
    }
    results.sort(key=lambda r: release_dates.get(r["game_id"]) or datetime.max)
    return results


# A game actively played today isn't "forgotten" — only worth resurfacing
# once it's been sitting long enough that returning to it needs a nudge.
CONTINUE_PLAYING_MIN_STALENESS_DAYS = 14


#: RecommendationDelivered.context for this lane — see _repeat_delivery_penalties.
CONTINUE_PLAYING_CONTEXT = "continue_playing"

# Round 3 ranking. Confirmed live before this: the lane was a pure TF-IDF
# taste_fit sort (staleness saturated at exactly 1.0 for anything untouched
# ≥457 days, and the top-10 taste_fit spread was only 0.43-0.48), so the same
# ten barely-started games came back on every visit while genuinely
# in-progress ones (midway/deep/edge-of-done, favorites) ranked below them.
# Investment now dominates the ordering (tier ladder spread 0.65 × 0.35 =
# 0.23 vs taste_fit's 0.02), taste and quality break ties, staleness nudges.
CONTINUE_PLAYING_WEIGHT_TASTE = 0.35
CONTINUE_PLAYING_WEIGHT_INVESTMENT = 0.35
CONTINUE_PLAYING_WEIGHT_QUALITY = 0.20
CONTINUE_PLAYING_WEIGHT_STALENESS = 0.10

# How much is "already invested", by services/completion.py tier.
_CONTINUE_PLAYING_INVESTMENT_BY_TIER = {
    "edge_of_done": 1.0,
    "deep": 0.9,
    "midway": 0.7,
    "past_main_story": 0.6,
    "early": 0.35,
}
CONTINUE_PLAYING_INVESTMENT_UNKNOWN = 0.2  # no completion signal at all
CONTINUE_PLAYING_FAVORITE_BONUS = 0.15
CONTINUE_PLAYING_RATED_BONUS = 0.10        # personal_rating >= HIGH_RATING_THRESHOLD
CONTINUE_PLAYING_LOW_RATING_PENALTY = 0.15  # personal_rating <= this module's "didn't like it" bar
CONTINUE_PLAYING_LOW_RATING_MAX = 4

# Staleness on a log scale that only reaches 1.0 at two years — the old
# exp(-days/60) rounded to 3dp was a flat 1.000 for everything past ~15
# months, so it separated nothing in a backlog of long-abandoned games.
CONTINUE_PLAYING_STALENESS_SATURATION_DAYS = 730

# A game with under an hour on the clock and no real progress isn't
# "continue playing" so much as "give it a real try" — it gets a reserved
# minority of the slots (user's own call), never the whole lane.
CONTINUE_PLAYING_BARELY_STARTED_MINUTES = 60
CONTINUE_PLAYING_BARELY_STARTED_SLOTS = 3

# Anti-clumping only (five platformers in a row), not the user's
# exploration_preference — that setting is about discovery appetite.
CONTINUE_PLAYING_MMR_LAMBDA = 0.8
CONTINUE_PLAYING_GENRE_CAP_RATIO = 0.34


def _continue_playing_investment(tier: Optional[str], is_favorite: bool, personal_rating: Optional[int]) -> float:
    base = _CONTINUE_PLAYING_INVESTMENT_BY_TIER.get(tier, CONTINUE_PLAYING_INVESTMENT_UNKNOWN)
    if is_favorite:
        base += CONTINUE_PLAYING_FAVORITE_BONUS
    if personal_rating is not None:
        if personal_rating >= HIGH_RATING_THRESHOLD:
            base += CONTINUE_PLAYING_RATED_BONUS
        elif personal_rating <= CONTINUE_PLAYING_LOW_RATING_MAX:
            base -= CONTINUE_PLAYING_LOW_RATING_PENALTY
    return max(0.0, min(1.0, base))


def _continue_playing_staleness(days_since: int) -> float:
    # Measured from the pool floor: 14d ≈ 0.11, 60d ≈ 0.59, 180d ≈ 0.78,
    # 365d ≈ 0.90, 730d = 1.0 — monotonic and still discriminating well
    # past a year.
    over_floor = max(0, days_since - CONTINUE_PLAYING_MIN_STALENESS_DAYS)
    span = CONTINUE_PLAYING_STALENESS_SATURATION_DAYS - CONTINUE_PLAYING_MIN_STALENESS_DAYS
    return min(1.0, math.log1p(over_floor + 1) / math.log1p(span + 1))


def _is_barely_started(playtime_minutes: Optional[int], tier: Optional[str]) -> bool:
    # Playtime AND tier: a PSN/Xbox title reporting 0 tracked minutes but
    # real trophy progress is not "barely started" (the console-playtime
    # proxy in calculate_implicit_score documents that exact case).
    return (playtime_minutes or 0) < CONTINUE_PLAYING_BARELY_STARTED_MINUTES and tier in (None, "early")


def _continue_playing_rerank(rows: list[dict], k: int) -> list[dict]:
    if k <= 0 or not rows:
        return []
    return mmr_rerank(
        rows,
        lambda_param=CONTINUE_PLAYING_MMR_LAMBDA,
        top_k=k,
        genre_key="genres",
        score_key="score",
        theme_key="themes",
        tags_key="steam_tags",
        genre_cap_ratio=CONTINUE_PLAYING_GENRE_CAP_RATIO,
    )


def get_continue_playing_recommendations(user: User, db: Session, n: int = 10) -> list[dict]:
    """
    Resurfaces games the user has started (status "playing" or "paused")
    but has quietly stopped touching — started, genuinely matches their
    taste, then let it sit. Distinct from generate_recommendations, which
    only ever draws from unplayed backlog (0 hours) and never looks back
    at what's already been started.

    Ranks by investment (real completion tier, favorite flag, the user's
    own rating — see the CONTINUE_PLAYING_* constants above for why this
    term leads), taste-fit (content similarity to the user's *other* seed
    games — the game is excluded from its own comparison set), quality
    (quality_prior_score, with the length axis neutral: a game they already
    own and started shouldn't be ranked down for being long) and a
    log-scale staleness. Rotates across visits via _repeat_delivery_penalties
    against this lane's own delivery history, de-clumps genres with MMR,
    and reserves a minority of slots for barely-started games so they're
    reachable without swamping the genuinely in-progress ones. Finished
    games (tier "complete") are never nudged.
    """
    started_rows = (
        db.query(UserGame)
        .options(joinedload(UserGame.sources))
        .filter(
            UserGame.user_id == user.id,
            UserGame.status.in_(["playing", "paused"]),
            UserGame.hidden.is_(False),
        )
        .all()
    )
    if not started_rows:
        return []

    now = datetime.now(timezone.utc)
    stale_rows = []
    for ug in started_rows:
        if not ug.last_played:
            continue  # no timestamp to judge staleness from — nothing to say
        last_played = ug.last_played
        if last_played.tzinfo is None:
            last_played = last_played.replace(tzinfo=timezone.utc)
        days_since = (now - last_played).days
        if days_since < CONTINUE_PLAYING_MIN_STALENESS_DAYS:
            continue
        stale_rows.append((ug, days_since))

    if not stale_rows:
        return []

    all_seed_ids = get_seed_game_ids(user, db)
    games_by_id = {
        g.id: g for g in db.query(Game).filter(Game.id.in_([ug.game_id for ug, _ in stale_rows])).all()
    }
    global_mean_rating = _global_mean_igdb_rating(db)
    repeat_penalties = _repeat_delivery_penalties(user.id, db, context=CONTINUE_PLAYING_CONTEXT)

    in_progress: list[dict] = []
    barely_started: list[dict] = []
    for ug, days_since in stale_rows:
        game = games_by_id.get(ug.game_id)
        if not game:
            continue

        signal = completion_signal(
            playtime_minutes=ug.playtime_minutes,
            sources=ug.sources,
            achievement_count=ug.achievement_count or 0,
            achievement_unlocked=ug.achievement_unlocked or 0,
            hltb_main=game.hltb_main,
        )
        if signal.tier == "complete":
            continue  # never nudge someone about a game they've finished

        other_seed_ids = [sid for sid in all_seed_ids if sid != ug.game_id]
        taste_fit = 0.0
        if other_seed_ids:
            taste_fit = similarity_scores_for_ids(other_seed_ids, [ug.game_id]).get(ug.game_id, 0.0)

        investment = _continue_playing_investment(signal.tier, bool(ug.is_favorite), ug.personal_rating)
        quality = quality_prior_score(game, None, global_mean_rating)
        staleness_score = _continue_playing_staleness(days_since)
        combined_score = (
            CONTINUE_PLAYING_WEIGHT_TASTE * taste_fit
            + CONTINUE_PLAYING_WEIGHT_INVESTMENT * investment
            + CONTINUE_PLAYING_WEIGHT_QUALITY * quality
            + CONTINUE_PLAYING_WEIGHT_STALENESS * staleness_score
        )
        combined_score = max(0.0, combined_score - repeat_penalties.get(game.id, 0.0))
        is_barely_started = _is_barely_started(ug.playtime_minutes, signal.tier)

        row = {
            "game_id": game.id,
            "steam_appid": game.steam_appid,
            "name": game.name,
            "header_image": game.header_image,
            "score": round(combined_score, 4),
            "taste_fit_score": round(taste_fit, 4),
            "staleness_score": round(staleness_score, 4),
            "investment_score": round(investment, 4),
            "quality_score": round(quality, 4),
            "barely_started": is_barely_started,
            "playtime_minutes": ug.playtime_minutes,
            "last_played": ug.last_played,
            "days_since_played": days_since,
            "status": ug.status,
            "achievement_unlocked": signal.unlocked,
            "achievement_count": signal.total,
            "completion_percent": signal.percent,
            "completion_kind": signal.kind,
            "completion_tier": signal.tier,
            "hltb_progress_ratio": signal.hltb_ratio,
            "has_dlc": bool(game.igdb_dlc_ids),
            # MMR inputs only — stripped before returning.
            "genres": game.genres or [],
            "themes": game.themes or [],
            "steam_tags": game.steam_tags or [],
        }
        (barely_started if is_barely_started else in_progress).append(row)

    in_progress.sort(key=lambda r: r["score"], reverse=True)
    barely_started.sort(key=lambda r: r["score"], reverse=True)

    # Reserved minority for barely-started games; either partition tops the
    # other up when it's short, in-progress first in the output.
    barely_slots = min(CONTINUE_PLAYING_BARELY_STARTED_SLOTS, len(barely_started), n)
    progress_slots = min(n - barely_slots, len(in_progress))
    barely_slots = min(n - progress_slots, len(barely_started))

    picked = _continue_playing_rerank(in_progress, progress_slots) + _continue_playing_rerank(barely_started, barely_slots)
    for row in picked:
        for mmr_only_key in ("genres", "themes", "steam_tags"):
            row.pop(mmr_only_key, None)
    return picked


def score_wishlist_discover_games(user: User, db: Session, game_ids: list[int]) -> list[dict]:
    """
    Discover-style scores and badges for fixed catalog game IDs (wishlist).
    Same dict shape as generate_discover_recommendations rows. Preserves game_ids order.

    Unlike the pooled generators there is no candidate selection or MMR step —
    the caller fixes both the set and the order — but the scoring is the same.
    """
    if not game_ids:
        return []
    seed_ids_list = get_seed_game_ids(user, db)
    if not seed_ids_list:
        return []

    games_by_id = {g.id: g for g in db.query(Game).filter(Game.id.in_(game_ids)).all()}
    weights = get_active_ranking_config(db)

    seed_weights = get_seed_weights(user, db, set(seed_ids_list))
    seeds_by_id = {g.id: g for g in db.query(Game).filter(Game.id.in_(seed_ids_list)).all()}

    vectorizer, _, _ = load_content_model()
    sim_dict = (
        similarity_scores_for_ids(seed_ids_list, game_ids, weights=seed_weights)
        if vectorizer is not None else {}
    )

    content_scores: dict[int, float] = {}
    for gid in game_ids:
        game = games_by_id.get(gid)
        if not game:
            continue
        if vectorizer is not None and gid in sim_dict:
            content_scores[gid] = sim_dict[gid]
        else:
            content_scores[gid] = round((game.igdb_rating or 50) / 100, 4)

    ranker_model, feature_names, _, ranker_scaler = load_ranker_model(str(RANKER_MODEL_PATH))
    user_profile_dict = build_user_profile_dict(user, db)

    candidate_games = [games_by_id[gid] for gid in game_ids if gid in games_by_id]
    learned_scores = _predict_learned_scores(
        candidate_games, user_profile_dict, ranker_model, feature_names, scaler=ranker_scaler
    )
    using_learned_ranker = ranker_model is not None and _ranker_is_discriminating(
        list(learned_scores.values())
    )

    user_avg_playtime_minutes = db.query(func.avg(UserGame.playtime_minutes)).filter(
        UserGame.user_id == user.id, UserGame.playtime_minutes > 0
    ).scalar()
    user_avg_playtime_hours = float(user_avg_playtime_minutes) / 60.0 if user_avg_playtime_minutes else None
    global_mean_rating = _global_mean_igdb_rating(db)
    best_seed_scores = _best_matching_seed_content_scores(candidate_games, seed_ids_list, seeds_by_id)

    user_taste_embedding = user_profile_dict.get("taste_embedding")

    # Shared across this loop's two candidate_embedding_for call sites below.
    embedding_cache: dict = {}

    results: list[dict] = []
    for game in candidate_games:
        content_score = content_scores.get(game.id, 0.0)
        content_score = blend_semantic_similarity(
            content_score, _semantic_similarity_for(game, user_taste_embedding, embedding_cache)
        )
        content_score = max(content_score, best_seed_scores.get(game.id, 0.0))
        learned_score = learned_scores.get(game.id, content_score)
        quality_score = quality_prior_score(game, user_avg_playtime_hours, global_mean_rating)
        # See the sibling scoring loop's identical line for why this can't
        # be `or 0.5` — a real popularity_score=0.0 must not fall back.
        novelty_score = 1.0 - (game.popularity_score if game.popularity_score is not None else 0.5)
        diversity_badge, diversity_score = _diversity_badge_for(
            game, user_taste_embedding, user_profile_dict, embedding_cache
        )
        results.append(_result_row(
            game,
            _hybrid_score(weights, content_score, learned_score, quality_score, novelty_score),
            content_score,
            learned_score,
            quality_score,
            novelty_score,
            using_learned_ranker,
            diversity_badge,
            diversity_score,
        ))

    return results


def replace_disliked_recommendation(user: User, db: Session, game_id: int) -> Optional[dict]:
    """
    A dislike/dismiss on a persisted recommendation used to only write a
    RecommendationFeedback row — the Recommendation row itself sat
    untouched until the next full refresh, so GET /recommendations
    silently shrank by one instead of staying at its intended size.

    Removes the disliked/dismissed game's row and scores one fresh
    replacement from the same candidate pool (which already excludes it,
    since the caller is expected to have written the disqualifying
    RecommendationFeedback row first — see get_candidate_game_ids ->
    _excluded_feedback_game_ids), persisted into the SAME
    generation_batch_id so it doesn't read as a brand-new batch to
    _repeat_delivery_penalties or the delivery-dedup logic.

    Returns the replacement's result-row dict, or None if there was
    nothing persisted for this game (nothing to replace) or the
    candidate pool is exhausted (nothing to backfill with).
    """
    existing = (
        db.query(Recommendation)
        .filter(Recommendation.user_id == user.id, Recommendation.game_id == game_id)
        .first()
    )
    if not existing:
        return None

    batch_id = existing.generation_batch_id
    other_batch_game_ids = {
        gid
        for (gid,) in db.query(Recommendation.game_id)
        .filter(Recommendation.user_id == user.id, Recommendation.id != existing.id)
        .all()
        if gid is not None
    }

    db.delete(existing)
    db.commit()

    def resolve_candidate_ids(seed_ids):
        return get_candidate_game_ids(user, db, seed_ids) - other_batch_game_ids

    replacements = _generate_ranked_recommendations(
        user,
        db,
        n=1,
        context="library",
        resolve_candidate_ids=resolve_candidate_ids,
    )
    if not replacements:
        return None

    rec = replacements[0]
    seed_ids = get_seed_game_ids(user, db)
    top_similar_game_id, comparison_strength = _top_similar_seed_and_strength(db, rec.get("game_id"), seed_ids)
    r = Recommendation(
        user_id=user.id,
        game_id=rec.get("game_id"),
        steam_appid=rec["steam_appid"],
        name=rec["name"],
        header_image=rec["header_image"],
        score=rec["score"],
        als_score=rec["als_score"],
        content_score=rec["content_score"],
        learned_score=rec.get("learned_score"),
        novelty_score=rec.get("novelty_score"),
        quality_prior_score=rec.get("quality_prior_score"),
        using_learned_ranker=rec.get("using_learned_ranker", False),
        diversity_badge=rec.get("diversity_badge"),
        diversity_score=rec.get("diversity_score"),
        generated_at=datetime.now(timezone.utc),
        generation_batch_id=batch_id,
        comparison_strength=comparison_strength,
        top_similar_game_id=top_similar_game_id,
    )
    db.add(r)
    db.commit()
    return rec


def save_recommendations(user: User, db: Session, recs: list[dict]):
    """Persist recommendations to DB, replacing previous ones."""
    import uuid as _uuid

    db.query(Recommendation).filter(Recommendation.user_id == user.id).delete()
    generated_at = datetime.now(timezone.utc)
    # One id shared by every row from this call — see the column's own
    # comment in models.py for why GET /recommendations needs it.
    generation_batch_id = str(_uuid.uuid4())

    # Phase 4: which seed game each rec's "why you'd like this" would
    # cite, and how strong that specific comparison actually is — computed
    # once here (not at explanation-request time) so a "weak comparison
    # rate" can be read straight off the persisted batch later.
    seed_ids = get_seed_game_ids(user, db)

    for rec in recs:
        top_similar_game_id, comparison_strength = _top_similar_seed_and_strength(
            db, rec.get("game_id"), seed_ids
        )
        r = Recommendation(
            user_id=user.id,
            game_id=rec.get("game_id"),
            steam_appid=rec["steam_appid"],
            name=rec["name"],
            header_image=rec["header_image"],
            score=rec["score"],
            als_score=rec["als_score"],
            content_score=rec["content_score"],
            learned_score=rec.get("learned_score"),
            novelty_score=rec.get("novelty_score"),
            quality_prior_score=rec.get("quality_prior_score"),
            using_learned_ranker=rec.get("using_learned_ranker", False),
            diversity_badge=rec.get("diversity_badge"),
            diversity_score=rec.get("diversity_score"),
            generated_at=generated_at,
            generation_batch_id=generation_batch_id,
            comparison_strength=comparison_strength,
            top_similar_game_id=top_similar_game_id,
        )
        db.add(r)
    db.commit()

    _log_batch_quality_metrics(db, user, [rec.get("game_id") for rec in recs])


def _log_batch_quality_metrics(db: Session, user: User, game_ids: list[Optional[int]]) -> None:
    """validation.py's calculate_intra_list_diversity/calculate_genre_
    coverage are label-free and operate on exactly the batch save_
    recommendations just persisted — logged here rather than recomputed
    at read time. Both were still fully dead code before this call."""
    from recommender.validation import calculate_intra_list_diversity, calculate_genre_coverage

    games = db.query(Game).filter(Game.id.in_([gid for gid in game_ids if gid is not None])).all()
    if not games:
        return
    batch = [{"genres": g.genres or []} for g in games]
    logger.info(
        "Recommendation batch quality for user %s: intra_list_diversity=%.4f genre_coverage=%d n=%d",
        user.id, calculate_intra_list_diversity(batch), calculate_genre_coverage(batch), len(batch),
    )


#: Below this many training examples, an 80/20 held-out split's test set is
#: too small to mean anything statistically — skip the gate and trust the
#: model, same "insufficient evidence, don't block" spirit as
#: RANKER_MIN_DISCRIMINATION_POOL above.
EVAL_GATE_MIN_SAMPLES = 10
EVAL_GATE_TEST_RATIO = 0.2
# A candidate must not regress more than this many nDCG@10 points below
# the previous accepted model's own recorded score. A catastrophic-drop
# alarm, not a significance test — at a handful of test examples a single
# swapped position moves nDCG@10 far more than this, so anything stricter
# would just be rejecting noise.
EVAL_GATE_REGRESSION_TOLERANCE = 0.05
# Below this many held-out test examples, skip the regression-vs-previous
# comparison entirely (the baseline check still runs) — not enough signal
# to trust a cross-split comparison at all.
EVAL_GATE_MIN_TEST_FOR_REGRESSION = 5
# A previous run's own nDCG older than this is ignored for the regression
# check. previous_ndcg and candidate_ndcg come from different held-out
# splits over data that grows between retrains, so this comparison is
# cross-split drift detection, not a controlled A/B test — without a
# staleness window, one lucky high score could freeze the model against
# every future retrain forever.
EVAL_GATE_PREVIOUS_MAX_AGE_DAYS = 90


def _evaluate_ranker_candidate(training_examples: list[dict], previous_ndcg: Optional[float] = None) -> tuple[bool, dict]:
    """
    A freshly trained ranker must (1) beat a trivial genre_match-only
    baseline (the closest thing to "content similarity" already present in
    this feature vector — there's no separate TF-IDF content_score feature
    at training time) and (2) not regress more than EVAL_GATE_REGRESSION_
    TOLERANCE below the previous accepted model's own recorded nDCG@10 (if
    one was passed in and isn't stale) — on held-out data — before it's
    trusted enough to persist. Otherwise a worse model could silently
    start ranking every user's recommendations.

    A random 80/20 split, not validation.py's temporal_split: UserGame has
    no reliable per-example timestamp (a disliked, zero-playtime backlog
    game has no last_played at all), so a "temporal" split would silently
    order a meaningful fraction of examples on missing data instead of real
    time. The split uses a fixed seed so the same training data produces
    the same pass/fail on every retrain, not a flaky one.

    This candidate model is trained ONLY on the 80% split and used solely
    to decide pass/fail — the model retrain_models actually persists is
    trained on the FULL dataset separately, so a scarce label budget isn't
    permanently shrunk by 20% just to run this check.

    calculate_mrr is computed and reported in `details` but never gates —
    at a 2-6 item test set MRR only takes a handful of possible values and
    isn't a meaningful regression signal at this scale.

    `previous_ndcg`: the previous accepted run's candidate_ndcg_10, or
    None if there wasn't one or it was too stale to trust (the caller —
    retrain_models — decides staleness via EVAL_GATE_PREVIOUS_MAX_AGE_DAYS
    before calling this, so this function stays a pure, easily-testable
    calculation).

    Returns (passed, details). `details["outcome"]` is always one of
    accepted / rejected_baseline / rejected_regression /
    skipped_insufficient_data / skipped_degenerate_split /
    skipped_candidate_failed — the exact value retrain_models writes into
    a RankerEvalRun row. passed is always True for every "skipped_*"
    outcome — insufficient evidence to block on, not a pass on the merits.
    """
    import random

    from recommender.logistic_ranker import train_logistic_ranker, predict_scores
    from recommender.validation import calculate_ndcg, calculate_mrr

    n_samples = len(training_examples)

    if n_samples < EVAL_GATE_MIN_SAMPLES:
        return True, {"outcome": "skipped_insufficient_data", "n_samples": n_samples}

    shuffled = training_examples[:]
    random.Random(42).shuffle(shuffled)
    split_idx = int(len(shuffled) * (1 - EVAL_GATE_TEST_RATIO))
    train_split, test_split = shuffled[:split_idx], shuffled[split_idx:]

    # A single-class TEST split makes nDCG@10 trivially 1.0 for any
    # predictor regardless of ranking order (every position is equally
    # "relevant"), which would make the comparison meaningless — not just
    # the train split's class balance matters here.
    if (
        not test_split
        or len({ex["label"] for ex in train_split}) < 2
        or len({ex["label"] for ex in test_split}) < 2
    ):
        return True, {
            "outcome": "skipped_degenerate_split",
            "n_samples": n_samples, "n_train": len(train_split), "n_test": len(test_split),
        }

    candidate_model, feature_names, _, candidate_scaler = train_logistic_ranker(train_split)
    if candidate_model is None:
        return True, {"outcome": "skipped_candidate_failed", "n_samples": n_samples, "n_train": len(train_split)}

    y_true = [ex["label"] for ex in test_split]
    candidate_preds = predict_scores(
        candidate_model, feature_names,
        [{"game_id": i, "features": ex["features"]} for i, ex in enumerate(test_split)],
        scaler=candidate_scaler,
    )
    candidate_scores = [r["learned_score"] for r in candidate_preds]
    baseline_scores = [ex["features"].get("genre_match", 0.0) for ex in test_split]

    # calculate_ndcg/calculate_mrr return numpy floats (round() on a numpy
    # scalar stays numpy) — psycopg2 can't bind those (confirmed live:
    # "schema np does not exist", psycopg2 misreading the numpy repr as a
    # schema-qualified SQL identifier), and SQLite's test driver is
    # permissive enough to hide the bug entirely. Coerce to real Python
    # floats before these ever reach a RankerEvalRun row.
    candidate_ndcg = float(calculate_ndcg(y_true, candidate_scores, k=10))
    baseline_ndcg = float(calculate_ndcg(y_true, baseline_scores, k=10))
    candidate_mrr = float(calculate_mrr(y_true, candidate_scores))

    details = {
        "n_samples": n_samples,
        "n_train": len(train_split),
        "n_test": len(test_split),
        "candidate_ndcg_10": candidate_ndcg,
        "baseline_ndcg_10": baseline_ndcg,
        "previous_ndcg_10": previous_ndcg,
        "candidate_mrr": candidate_mrr,
    }

    if candidate_ndcg < baseline_ndcg:
        details["outcome"] = "rejected_baseline"
        return False, details

    if (
        previous_ndcg is not None
        and len(test_split) >= EVAL_GATE_MIN_TEST_FOR_REGRESSION
        and candidate_ndcg < previous_ndcg - EVAL_GATE_REGRESSION_TOLERANCE
    ):
        details["outcome"] = "rejected_regression"
        return False, details

    details["outcome"] = "accepted"
    return True, details


def _previous_accepted_ndcg(user: User, db: Session) -> Optional[float]:
    """The most recent ACCEPTED RankerEvalRun's own candidate_ndcg_10 for
    this user, or None if there isn't one or it's older than
    EVAL_GATE_PREVIOUS_MAX_AGE_DAYS — see EVAL_GATE_PREVIOUS_MAX_AGE_DAYS'
    own comment for why staleness matters here."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=EVAL_GATE_PREVIOUS_MAX_AGE_DAYS)
    run = (
        db.query(RankerEvalRun)
        .filter(
            RankerEvalRun.user_id == user.id,
            RankerEvalRun.outcome == "accepted",
            RankerEvalRun.created_at >= cutoff,
        )
        .order_by(RankerEvalRun.created_at.desc())
        .first()
    )
    return run.candidate_ndcg_10 if run else None


def _record_eval_run(db: Session, user: User, details: dict, trigger: str) -> None:
    """Persist one _evaluate_ranker_candidate outcome — see RankerEvalRun's
    own docstring for why this can't just live in the pickle's metadata."""
    db.add(RankerEvalRun(
        user_id=user.id,
        outcome=details["outcome"],
        n_samples=details.get("n_samples"),
        n_train=details.get("n_train"),
        n_test=details.get("n_test"),
        candidate_ndcg_10=details.get("candidate_ndcg_10"),
        baseline_ndcg_10=details.get("baseline_ndcg_10"),
        previous_ndcg_10=details.get("previous_ndcg_10"),
        candidate_mrr=details.get("candidate_mrr"),
        trigger=trigger,
    ))
    db.commit()


def retrain_models(db: Session, trigger: str = "unknown"):
    """Retrain content model, learned ranker, and ALS (if enough data) from current DB state.

    `trigger` is purely descriptive — recorded on each RankerEvalRun row
    (cron | catalog_ingest | feedback_signal | unknown) so a later
    regression can be traced back to what actually caused this retrain.
    """
    from sqlalchemy import select
    from recommender.logistic_ranker import train_logistic_ranker, save_ranker_model
    from pathlib import Path

    # Content model — uses IGDB-enriched games
    games = db.query(Game).filter(Game.igdb_enriched_at.isnot(None)).all()
    if games:
        games_data = [
            {
                "id": g.id,
                "steam_appid": g.steam_appid,
                "genres": g.genres or [],
                "themes": g.themes or [],
                "game_modes": g.game_modes or [],
                "steam_tags": g.steam_tags or [],
                "developer": g.developer,
            }
            for g in games
        ]
        vectorizer, tfidf_matrix, meta = train_content_model(games_data)
        save_content_model(vectorizer, tfidf_matrix, meta)
        logger.info("Content model trained on %d games", len(games))
    else:
        logger.warning("No IGDB-enriched games — content model not trained")
    
    # Learned ranker — train for each user with sufficient data
    users = db.query(User).all()
    for user in users:
        try:
            # Build user profile
            played_games_data = []
            # Parallel to played_games_data (same index i) — lets the
            # labeling loop below exclude a game's own contribution to
            # genre_prefs/theme_prefs before using them as that game's own
            # training features (see the leave-one-out comment below).
            played_games_game_ids: list[int] = []
            played_game_ids: set[int] = set()
            user_games = db.query(UserGame).filter(UserGame.user_id == user.id).all()
            would_recommend_by_game = _would_recommend_by_game(user, db)

            for ug in user_games:
                if ug.playtime_minutes < 30:
                    continue
                game = ug.game
                if not game:
                    continue
                played_game_ids.add(ug.game_id)
                # Real implicit_score, not just playtime_minutes — this key
                # is what extract_user_genre_preferences/theme_preferences
                # actually read (`game.get("implicit_score", 0)`); passing
                # playtime_minutes here made every genre/theme preference
                # train on a flat 0.0, silently zeroing the learned ranker's
                # genre_match/theme_match features for every user.
                implicit_score = calculate_implicit_score(
                    playtime_minutes=ug.playtime_minutes,
                    is_favorite=ug.is_favorite,
                    personal_rating=ug.personal_rating,
                    status=ug.status,
                    # 0-100 scale — see build_user_profile_dict's own call
                    # for why this must be divided down to calculate_
                    # implicit_score's documented 0-1 contract.
                    achievement_progress=(ug.achievement_score or 0.0) / 100.0,
                    would_recommend=would_recommend_by_game.get(ug.game_id),
                    hltb_main=game.hltb_main,
                )
                played_games_data.append({
                    "genres": game.genres or [],
                    "themes": game.themes or [],
                    "implicit_score": implicit_score,
                })
                played_games_game_ids.append(ug.game_id)

            wishlist_games_data = _wishlist_pseudo_games(user, db, played_game_ids)
            genre_prefs = extract_user_genre_preferences(played_games_data + wishlist_games_data)
            theme_prefs = extract_user_theme_preferences(played_games_data + wishlist_games_data)
            
            # Get feedback data (Phase 0A-v2). feedback_lookup below needs
            # every feedback type (including dismiss, for labeling); the
            # genre/developer affinity signal is the same one build_user_
            # profile_dict now computes at inference — shared via
            # _feedback_signals so training and inference agree.
            from models import RecommendationFeedback

            feedbacks = db.query(RecommendationFeedback).options(
                joinedload(RecommendationFeedback.game)
            ).filter(
                RecommendationFeedback.user_id == user.id,
                RecommendationFeedback.removed_at == None
            ).all()

            user_profile_row = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
            questionnaire_responses = user_profile_row.questionnaire_responses if user_profile_row else None

            user_profile_dict = {
                "genre_prefs": genre_prefs,
                "theme_prefs": theme_prefs,
                "questionnaire_responses": questionnaire_responses,
                **_feedback_signals(user, db),
            }
            
            # Build training examples. Kept as (ug, features, label) rather
            # than the final {"features", "label"} dicts so a cold-start
            # account (see the weak-negative fallback below) can look back at
            # playtime after the fact without a second query.
            labeled_games: list[tuple[UserGame, dict, int]] = []

            # Create feedback lookup for quick access
            feedback_lookup = {fb.game_id: fb.feedback_type for fb in feedbacks}

            for ug in user_games:
                game = ug.game
                if not game:
                    continue

                feedback_type = feedback_lookup.get(game.id)

                # Skip games with no meaningful taste signal. A "dismiss"
                # (e.g. suppressing a duplicate/wrong edition) is deliberately
                # excluded here too — confirmed live: a dismissed, 0-playtime
                # game fell through to the playtime<60 branch below and
                # became a negative training LABEL, contradicting this
                # file's own documented rule (see extract_feedback_genre_
                # preferences' docstring) that dismiss carries no taste signal.
                if ug.playtime_minutes == 0 and feedback_type not in ("like", "dislike"):
                    continue

                candidate_dict = {
                    "genres": game.genres or [],
                    "themes": game.themes or [],
                    "game_modes": game.game_modes or [],
                    "developer": game.developer,
                    "popularity_score": game.popularity_score or 0.0,
                    "review_sentiment_score": game.review_sentiment_score or 0.0,
                    "igdb_rating": game.igdb_rating or 0.0,
                    "hltb_main": game.hltb_main or 0.0,
                }

                # Leave-one-out: a game with playtime >= 30 also fed
                # played_games_data above, so the GLOBAL genre_prefs/
                # theme_prefs already contain this exact game's own
                # genres/themes — using them unmodified as this example's
                # own features means the label leaks into its own input.
                # Recompute excluding just this game's contribution; a game
                # that never reached played_games_data (playtime < 30) never
                # leaked anything, so the global prefs are already correct
                # for it and recomputing would be a no-op — skip the work.
                if ug.game_id in played_game_ids:
                    loo_played_games_data = [
                        d for d, gid in zip(played_games_data, played_games_game_ids)
                        if gid != ug.game_id
                    ]
                    example_genre_prefs = extract_user_genre_preferences(loo_played_games_data + wishlist_games_data)
                    example_theme_prefs = extract_user_theme_preferences(loo_played_games_data + wishlist_games_data)
                    example_profile_dict = {**user_profile_dict, "genre_prefs": example_genre_prefs, "theme_prefs": example_theme_prefs}
                else:
                    example_profile_dict = user_profile_dict

                features = build_feature_vector(example_profile_dict, candidate_dict)
                
                # Labeling strategy (Phase 0A-v2: includes explicit feedback):
                # Positive (1): 
                #   - Explicit like feedback
                #   - Games with significant playtime (≥60 min)
                #   - Marked as played/playing/favorite
                #   - High rating (≥8)
                # Negative (0):
                #   - Explicit dislike feedback
                #   - Minimal playtime (<60 min) and not favorite
                #   - Abandoned/paused status
                #   - Low rating (≤4)

                if feedback_type == "like":
                    label = 1
                elif feedback_type == "dislike":
                    label = 0
                elif ug.personal_rating and ug.personal_rating >= 8:
                    label = 1
                elif ug.personal_rating and ug.personal_rating <= 4:
                    label = 0
                elif ug.playtime_minutes >= 60 or ug.status in ('played', 'playing') or ug.is_favorite:
                    label = 1
                elif ug.status in ('abandoned', 'paused'):
                    label = 0
                elif ug.playtime_minutes < 60:
                    label = 0
                else:
                    continue  # Skip ambiguous cases

                labeled_games.append((ug, features, label))

            # Cold start: an account with no dislikes, no abandons, and no
            # low ratings produces zero negative examples above, and
            # train_logistic_ranker refuses single-class data outright — the
            # ranker never trains, and every recommendation silently falls
            # back to raw content similarity forever, with no way for a new
            # account to ever get a personalized ranking. Stand in with the
            # account's own weakest real signal — its bottom-quartile-
            # playtime played games — until genuine negative signal exists.
            # This only ever fires when there are zero natural negatives, so
            # a single real dislike/abandon/low rating/questionnaire answer
            # reverts to natural labeling on the next retrain.
            if not any(label == 0 for _, _, label in labeled_games):
                played_positive_indices = sorted(
                    (
                        i for i, (ug, _, label) in enumerate(labeled_games)
                        if label == 1 and ug.playtime_minutes > 0
                    ),
                    key=lambda i: labeled_games[i][0].playtime_minutes,
                )
                weak_negative_count = len(played_positive_indices) // 4
                if weak_negative_count >= 2:
                    for i in played_positive_indices[:weak_negative_count]:
                        ug, features, _ = labeled_games[i]
                        labeled_games[i] = (ug, features, 0)
                    logger.info(
                        "User %s has no negative training signal — using %d "
                        "bottom-playtime played games as weak negatives so the "
                        "ranker can train (a real dislike, abandon, low rating, "
                        "or the questionnaire replaces this on the next retrain)",
                        user.id, weak_negative_count,
                    )

            training_examples = [{"features": f, "label": l} for _, f, l in labeled_games]

            if len(training_examples) >= 4:
                model, feature_names, metrics, scaler = train_logistic_ranker(training_examples)
                if model:
                    previous_ndcg = _previous_accepted_ndcg(user, db)
                    passed, gate_details = _evaluate_ranker_candidate(training_examples, previous_ndcg=previous_ndcg)
                    _record_eval_run(db, user, gate_details, trigger=trigger)
                    if passed:
                        # Use generic model name for single-user app
                        save_ranker_model(model, feature_names, metrics, str(RANKER_MODEL_PATH), scaler=scaler)
                        logger.info(
                            "Learned ranker trained for user %s: %d examples, %s, eval_gate=%s",
                            user.id, len(training_examples), metrics, gate_details,
                        )
                    elif gate_details["outcome"] == "rejected_regression":
                        logger.warning(
                            "Learned ranker trained for user %s but REGRESSED beyond tolerance "
                            "vs the previous accepted model's held-out nDCG@10 — keeping the "
                            "previous model on disk instead. eval_gate=%s",
                            user.id, gate_details,
                        )
                    else:
                        logger.warning(
                            "Learned ranker trained for user %s but FAILED the eval gate "
                            "(candidate nDCG@10 below the genre_match baseline on held-out "
                            "data) — keeping the previous model on disk instead. eval_gate=%s",
                            user.id, gate_details,
                        )
                else:
                    logger.warning("Learned ranker training failed for user %s", user.id)
            else:
                logger.info("Not enough training data for user %s (%d examples)", 
                           user.id, len(training_examples))
        except Exception as e:
            logger.error("Error training ranker for user %s: %s", user.id, e)
            import traceback
            traceback.print_exc()

    # ALS model — only useful when there are multiple users or rich data
    rows = db.execute(
        select(UserGame.user_id, UserGame.game_id, UserGame.playtime_minutes)
        .where(UserGame.playtime_minutes > 0)
    ).fetchall()

    if len(rows) >= 5:
        try:
            user_games_data = [
                {"user_internal_id": r.user_id, "game_internal_id": r.game_id, "playtime_minutes": r.playtime_minutes}
                for r in rows
            ]
            als_model, als_meta, als_matrix = train_als(user_games_data)
            save_als_model(als_model, als_meta, als_matrix)
            logger.info("ALS model trained on %d interactions", len(rows))
        except Exception:
            logger.warning("ALS training failed (non-fatal — content model is primary)")
