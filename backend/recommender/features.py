"""
Feature engineering for learned ranker (see specs/enhanced-recommendations.md Phase 2).
Extracts user preferences and calculates game-level features for ranking.
"""
import json
import math
import logging
from datetime import datetime, timezone
from typing import Optional
import numpy as np

logger = logging.getLogger(__name__)


#: Console playtime proxy floor — matches hybrid.MIN_PLAYTIME_SEED's own
#: bar for "real enough to count as a taste signal." Some real trophy/
#: achievement progress with no HLTB length data to scale by still means
#: something (per PSN's own _apply_trophies docstring: "trophies alone
#: are real evidence of ownership and engagement") — this is the floor
#: under that estimate, not a claim about how long the game actually took.
ACHIEVEMENT_ENGAGEMENT_FLOOR_MINUTES = 30


def calculate_implicit_score(
    playtime_minutes: int,
    is_favorite: bool,
    personal_rating: Optional[int],
    status: str,
    achievement_progress: float,
    would_recommend: Optional[bool] = None,
    hltb_main: Optional[float] = None,
) -> float:
    """
    Calculate implicit feedback score for a played game.

    Positive signals:
    - High playtime (logarithmic scale)
    - Favorite status (+5)
    - High personal rating
    - Played/playing status
    - High achievement completion
    - Would recommend it, per a written review (+2)

    Negative signals:
    - Abandoned status (-3)
    - Low personal rating
    - Low playtime with abandoned
    - Would not recommend it, per a written review (-2)

    Args:
        hltb_main: Main-story completion hours (HowLongToBeat), used only
            to estimate playtime from achievement_progress when
            playtime_minutes is 0 — see the console-playtime proxy below.

    Returns:
        Float score, typically in range [-5, 15]
    """
    if playtime_minutes == 0:
        if achievement_progress <= 0:
            return 0.0
        # Console playtime proxy: PSN/Xbox both report zero minutes for
        # some genuinely-played titles (PSN trophy-only imports, Xbox
        # titles whose stats endpoint 404s) — both platforms' own sync
        # code already treats trophy/achievement data as real engagement
        # evidence, just never fed it into implicit scoring. Estimate
        # hours actually spent as
        # achievement_progress × the game's own HLTB main-story length;
        # with no HLTB data, floor at ACHIEVEMENT_ENGAGEMENT_FLOOR_MINUTES
        # rather than treating a real, nonzero achievement_progress as
        # equivalent to never having touched the game at all.
        estimated_minutes = achievement_progress * hltb_main * 60 if hltb_main else 0
        playtime_minutes = max(round(estimated_minutes), ACHIEVEMENT_ENGAGEMENT_FLOOR_MINUTES)

    score = 0.0

    # Playtime contribution (logarithmic scale)
    # 30 min = ~1.0, 120 min = ~2.0, 600 min = ~2.8
    score += math.log(1 + playtime_minutes / 30)

    # Favorite boost
    if is_favorite:
        score += 5.0

    # Personal rating (1-10 scale)
    if personal_rating is not None:
        if personal_rating >= 7:
            score += (personal_rating - 6) * 1.5
        elif personal_rating <= 4:
            score -= (5 - personal_rating) * 1.5

    # Status signals — paused is deliberately neutral (0.0): stepping away
    # from a game does not imply disliking it (see specs/active-status.md).
    if status == "played":
        score += 2.0
    elif status == "playing":
        score += 1.5
    elif status == "abandoned":
        score -= 3.0

    # Achievement completion (0-1 scale)
    if achievement_progress >= 0.8:
        score += 2.0
    elif achievement_progress >= 0.5:
        score += 1.0

    # A written review's would_recommend — a distinct, explicit signal
    # from personal_rating (same review can rate a game 6/10 "decent but
    # not really my thing" and still say no, or rate it lower yet still
    # recommend it to the right person). Smaller magnitude than favorite
    # since it's a lighter-weight opt-in action.
    if would_recommend is True:
        score += 2.0
    elif would_recommend is False:
        score -= 2.0

    return round(score, 2)


def recency_factor(last_played: Optional[datetime], now: Optional[datetime] = None) -> float:
    """
    Map last_played to [0, 1], higher when the game was played more recently.
    Used when blending with implicit (playtime-based) taste signals.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    if last_played is None:
        return 0.0
    if last_played.tzinfo is None:
        last_played = last_played.replace(tzinfo=timezone.utc)
    delta = now - last_played
    days = max(0.0, delta.total_seconds() / 86400.0)
    # ~45-day half-life: recent plays dominate when recency emphasis is high
    return float(math.exp(-days / 45.0))


def blend_taste_signal(
    implicit_score: float,
    last_played: Optional[datetime],
    recency_emphasis: float,
    now: Optional[datetime] = None,
) -> float:
    """
    Combine implicit (hours/ratings/status) score with recency of last session.

    recency_emphasis 0 → identical to legacy (implicit only).
    recency_emphasis 1 → weight mostly from recency_factor scaled to implicit magnitude.
    """
    if recency_emphasis <= 0.0:
        return implicit_score
    rc = recency_factor(last_played, now)
    recency_signal = rc * 15.0
    alpha = max(0.0, min(1.0, recency_emphasis))
    return (1.0 - alpha) * implicit_score + alpha * recency_signal


def extract_user_genre_preferences(played_games: list[dict]) -> dict[str, float]:
    """
    Extract user's genre preferences from played games.
    
    Args:
        played_games: List of dicts with 'genres' and 'implicit_score'
    
    Returns:
        Dict mapping genre -> weighted preference score
    """
    genre_scores = {}
    genre_counts = {}
    
    for game in played_games:
        genres = game.get("genres", [])
        score = game.get("implicit_score", 0)
        
        for genre in genres:
            if genre not in genre_scores:
                genre_scores[genre] = 0
                genre_counts[genre] = 0
            genre_scores[genre] += score
            genre_counts[genre] += 1
    
    # Average score per genre
    genre_prefs = {
        genre: genre_scores[genre] / genre_counts[genre]
        for genre in genre_scores
    }
    
    return genre_prefs


def extract_user_theme_preferences(played_games: list[dict]) -> dict[str, float]:
    """
    Extract user's theme preferences from played games.
    
    Args:
        played_games: List of dicts with 'themes' and 'implicit_score'
    
    Returns:
        Dict mapping theme -> weighted preference score
    """
    theme_scores = {}
    theme_counts = {}
    
    for game in played_games:
        themes = game.get("themes", [])
        score = game.get("implicit_score", 0)
        
        for theme in themes:
            if theme not in theme_scores:
                theme_scores[theme] = 0
                theme_counts[theme] = 0
            theme_scores[theme] += score
            theme_counts[theme] += 1
    
    # Average score per theme
    theme_prefs = {
        theme: theme_scores[theme] / theme_counts[theme]
        for theme in theme_scores
    }
    
    return theme_prefs


def calculate_genre_match_score(
    user_genre_prefs: dict[str, float],
    candidate_genres: list[str],
) -> float:
    """
    Calculate cosine similarity between user genre preferences and candidate game genres.
    
    Returns:
        Float in [0, 1] range
    """
    if not user_genre_prefs or not candidate_genres:
        return 0.0
    
    # Build vectors
    all_genres = set(user_genre_prefs.keys()) | set(candidate_genres)
    user_vec = np.array([user_genre_prefs.get(g, 0) for g in all_genres])
    candidate_vec = np.array([1.0 if g in candidate_genres else 0.0 for g in all_genres])
    
    # Cosine similarity
    dot_product = np.dot(user_vec, candidate_vec)
    user_norm = np.linalg.norm(user_vec)
    candidate_norm = np.linalg.norm(candidate_vec)
    
    if user_norm == 0 or candidate_norm == 0:
        return 0.0
    
    similarity = dot_product / (user_norm * candidate_norm)
    return max(0.0, min(1.0, similarity))


def calculate_theme_match_score(
    user_theme_prefs: dict[str, float],
    candidate_themes: list[str],
) -> float:
    """
    Calculate cosine similarity between user theme preferences and candidate game themes.
    
    Returns:
        Float in [0, 1] range
    """
    if not user_theme_prefs or not candidate_themes:
        return 0.0
    
    # Build vectors
    all_themes = set(user_theme_prefs.keys()) | set(candidate_themes)
    user_vec = np.array([user_theme_prefs.get(t, 0) for t in all_themes])
    candidate_vec = np.array([1.0 if t in candidate_themes else 0.0 for t in all_themes])
    
    # Cosine similarity
    dot_product = np.dot(user_vec, candidate_vec)
    user_norm = np.linalg.norm(user_vec)
    candidate_norm = np.linalg.norm(candidate_vec)
    
    if user_norm == 0 or candidate_norm == 0:
        return 0.0
    
    similarity = dot_product / (user_norm * candidate_norm)
    return max(0.0, min(1.0, similarity))


#: q3_difficulty — Steam community tags that actually signal a
#: challenging/punishing game. There's no equally reliable tag set for
#: "Normal - Balanced challenge" (the overwhelming default for most
#: games, so a missing tag says nothing) or q1/q7, which is why those
#: stay unread here — inventing a signal where none exists would be its
#: own kind of ungrounded claim.
DIFFICULTY_HARD_TAGS = {"Souls-like", "Souls-lite", "Difficult", "Roguelike", "Roguelite", "Punishing", "Bullet Hell"}
DIFFICULTY_EASY_TAGS = {"Casual", "Relaxing", "Easy"}

#: q8_replayability — the one Steam tag that directly signals a game is
#: built to be played more than once, rather than trying to infer it
#: from HLTB main-vs-completionist deltas (which conflate "has replay
#: value" with "just has a lot of side content," not the same thing).
REPLAYABILITY_TAGS = {"Replay Value", "Replayability", "Roguelike", "Roguelite"}


def calculate_questionnaire_match_score(
    questionnaire_responses: Optional[str],
    game_genres: list[str],
    game_themes: list[str],
    game_modes: list[str],
    game_hltb_main: Optional[float] = None,
    game_steam_tags: Optional[list[str]] = None,
) -> float:
    """
    Calculate match score between questionnaire responses and game features.

    Args:
        questionnaire_responses: JSON string of questionnaire answers
        game_genres: List of game genres
        game_themes: List of game themes
        game_modes: List of game modes
        game_hltb_main: Main-story completion hours (HowLongToBeat), for q2_game_length
        game_steam_tags: Community tags, for q3_difficulty/q8_replayability

    Returns:
        Float in [0, 1] range
    """
    if not questionnaire_responses:
        return 0.0
    
    try:
        responses = json.loads(questionnaire_responses)
    except (json.JSONDecodeError, TypeError):
        return 0.0
    
    score = 0.0
    total_checks = 0

    # Genre match — real key is q5_genres (multi-select, real schema in
    # services/questionnaire.py); values are IGDB vocabulary once sourced
    # from the inferred-preference confirm step (see api/profile.py
    # taste-preview), matching game_genres directly.
    fav_genres = responses.get("q5_genres", [])
    if fav_genres and game_genres:
        genre_overlap = len(set(fav_genres) & set(game_genres))
        score += genre_overlap / len(fav_genres)
        total_checks += 1

    # Theme match — real key is q6_themes
    fav_themes = responses.get("q6_themes", [])
    if fav_themes and game_themes:
        theme_overlap = len(set(fav_themes) & set(game_themes))
        score += theme_overlap / len(fav_themes)
        total_checks += 1

    # Multiplayer preference — real key is q4_multiplayer, a full-sentence
    # single_choice value (see services/questionnaire.py), not "yes"/"no"/"both".
    # "Prefer single-player but open to co-op" is treated as single-player-
    # primary since that's the stated preference.
    multiplayer_pref = responses.get("q4_multiplayer", "")
    if multiplayer_pref and game_modes:
        wants_multiplayer = multiplayer_pref in (
            "Love them - mostly play multiplayer",
            "Enjoy them - mix of single and multiplayer",
        )
        wants_singleplayer = multiplayer_pref in (
            "Strictly single-player",
            "Prefer single-player but open to co-op",
        )
        if wants_multiplayer and any("Multiplayer" in mode or "Co-op" in mode for mode in game_modes):
            score += 1.0
            total_checks += 1
        elif wants_singleplayer and any("Single player" in mode for mode in game_modes):
            score += 1.0
            total_checks += 1
        elif multiplayer_pref == "No strong preference":
            score += 0.5
            total_checks += 1

    # Length preference — real key is q2_game_length, checked against
    # HowLongToBeat's main-story hours. Bands mirror the questionnaire's
    # own option boundaries exactly (services/questionnaire.py).
    length_pref = responses.get("q2_game_length", "")
    if length_pref and game_hltb_main is not None:
        length_bands = {
            "Short (< 5 hours) - I like quick experiences": lambda h: h < 5,
            "Medium (5-20 hours) - A good weekend game": lambda h: 5 <= h <= 20,
            "Long (20-50 hours) - I want depth": lambda h: 20 <= h <= 50,
            "Very long (50+ hours) - I love to sink time into games": lambda h: h > 50,
        }
        if length_pref in length_bands:
            score += 1.0 if length_bands[length_pref](game_hltb_main) else 0.0
            total_checks += 1
        elif length_pref == "No preference - depends on the game":
            score += 0.5
            total_checks += 1

    # Difficulty preference — real key is q3_difficulty. Only the ends of
    # the scale (a real challenge vs. a relaxing one) have a reliable
    # tag-based signal — see DIFFICULTY_HARD_TAGS/DIFFICULTY_EASY_TAGS'
    # own comment for why "Normal" and q1/q7 stay unread.
    difficulty_pref = responses.get("q3_difficulty", "")
    game_tags_set = set(game_steam_tags or [])
    if difficulty_pref and game_tags_set:
        wants_hard = difficulty_pref in (
            "Hard - I like a challenge",
            "Very Hard / Souls-like - Punishing difficulty",
        )
        wants_easy = difficulty_pref == "Easy - I play to relax"
        if wants_hard and (game_tags_set & DIFFICULTY_HARD_TAGS):
            score += 1.0
            total_checks += 1
        elif wants_easy and (game_tags_set & DIFFICULTY_EASY_TAGS):
            score += 1.0
            total_checks += 1
        elif difficulty_pref == "Varies - depends on my mood":
            score += 0.5
            total_checks += 1

    # Replayability preference — real key is q8_replayability. Only the
    # "I love replaying favorites" end has a real tag-based signal (see
    # REPLAYABILITY_TAGS' own comment) — the other options don't map to
    # anything a game's own metadata can confirm or deny.
    replay_pref = responses.get("q8_replayability", "")
    if replay_pref == "Yes, I love replaying favorites" and game_tags_set:
        if game_tags_set & REPLAYABILITY_TAGS:
            score += 1.0
            total_checks += 1

    if total_checks == 0:
        return 0.0

    return score / total_checks


def calculate_recency_boost(last_played_at: Optional[datetime]) -> float:
    """
    Calculate recency boost based on when the user last played similar games.
    
    Args:
        last_played_at: Datetime of last play
    
    Returns:
        Float boost factor, decays over time
    """
    if not last_played_at:
        return 0.0

    if last_played_at.tzinfo is None:
        last_played_at = last_played_at.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    days_since = (now - last_played_at).days
    
    # Exponential decay: recent = high boost, old = low boost
    # 7 days = 1.0, 30 days = 0.5, 180 days = 0.1
    boost = math.exp(-days_since / 60)
    return round(boost, 3)


def normalize_features(features: dict[str, float]) -> dict[str, float]:
    """
    Normalize feature values to [0, 1] range.
    
    Args:
        features: Dict of feature name -> raw value
    
    Returns:
        Dict of feature name -> normalized value
    """
    normalized = {}

    for key, value in features.items():
        # Already normalized features
        if key in ["genre_match", "theme_match", "questionnaire_match"]:
            normalized[key] = max(0.0, min(1.0, value))
        # review_sentiment_score is genuinely on [-1, 1] (services/
        # game_features.py) — clamping it into [0, 1] silently mapped every
        # negative-sentiment game to the same 0.0 as a game with no
        # sentiment data at all, destroying the model's ability to learn
        # "avoid badly-reviewed games" via this feature. Rescale instead:
        # a game with no data lands at the neutral 0.5 midpoint, not at
        # the same value as a genuinely poorly-reviewed one.
        elif key == "sentiment":
            normalized[key] = max(0.0, min(1.0, (value + 1.0) / 2.0))
        # Popularity (assume 0-1 range from game_features.py)
        elif key == "popularity":
            normalized[key] = max(0.0, min(1.0, value))
        # IGDB rating (0-100 scale)
        elif key == "igdb_rating":
            normalized[key] = max(0.0, min(1.0, value / 100))
        # HLTB main story hours (normalize to 0-1, cap at 100 hours)
        elif key == "hltb_main":
            normalized[key] = max(0.0, min(1.0, value / 100))
        else:
            normalized[key] = value
    
    return normalized


def extract_feedback_genre_preferences(feedback_games: list[dict]) -> dict[str, float]:
    """
    Extract genre preferences from explicit feedback (likes/dislikes).
    "dismiss" (e.g. suppressing a duplicate/wrong edition of an owned game)
    carries no taste signal and must not be treated as a dislike.

    Args:
        feedback_games: List of dicts with 'genres' and 'feedback_type'

    Returns:
        Dict mapping genre -> preference score (+1 for like, -1 for dislike)
    """
    genre_scores = {}
    genre_counts = {}

    for game in feedback_games:
        feedback_type = game.get("feedback_type", "")
        if feedback_type not in ("like", "dislike"):
            continue
        score = 1.0 if feedback_type == "like" else -1.0
        genres = game.get("genres", [])

        for genre in genres:
            if genre not in genre_scores:
                genre_scores[genre] = 0
                genre_counts[genre] = 0
            genre_scores[genre] += score
            genre_counts[genre] += 1
    
    # Average score per genre
    genre_prefs = {
        genre: genre_scores[genre] / genre_counts[genre]
        for genre in genre_scores
    }
    
    return genre_prefs


def calculate_feedback_genre_overlap(
    feedback_genre_prefs: dict[str, float],
    candidate_genres: list[str],
) -> tuple[float, float]:
    """
    Calculate overlap between candidate game genres and user's liked/disliked genres.
    
    Returns:
        (liked_overlap, disliked_overlap) tuple, each in [0, 1] range
    """
    if not feedback_genre_prefs or not candidate_genres:
        return (0.0, 0.0)
    
    liked_genres = {g: score for g, score in feedback_genre_prefs.items() if score > 0}
    disliked_genres = {g: score for g, score in feedback_genre_prefs.items() if score < 0}
    
    # Jaccard similarity for liked genres
    liked_overlap = 0.0
    if liked_genres:
        intersection = len(set(liked_genres.keys()) & set(candidate_genres))
        union = len(set(liked_genres.keys()) | set(candidate_genres))
        liked_overlap = intersection / union if union > 0 else 0.0
    
    # Jaccard similarity for disliked genres
    disliked_overlap = 0.0
    if disliked_genres:
        intersection = len(set(disliked_genres.keys()) & set(candidate_genres))
        union = len(set(disliked_genres.keys()) | set(candidate_genres))
        disliked_overlap = intersection / union if union > 0 else 0.0
    
    return (liked_overlap, disliked_overlap)


def build_feature_vector(
    user_profile: dict,
    candidate_game: dict,
) -> dict[str, float]:
    """
    Build complete feature vector for a candidate game.
    
    Args:
        user_profile: Dict with genre_prefs, theme_prefs, questionnaire_responses, feedback_genre_prefs
        candidate_game: Dict with game metadata (genres, themes, game_modes, etc.)
    
    Returns:
        Dict of feature name -> value
    """
    features = {}
    
    # Genre match (from playtime)
    genre_prefs = user_profile.get("genre_prefs", {})
    candidate_genres = candidate_game.get("genres", [])
    features["genre_match"] = calculate_genre_match_score(genre_prefs, candidate_genres)
    
    # Theme match (from playtime)
    theme_prefs = user_profile.get("theme_prefs", {})
    candidate_themes = candidate_game.get("themes", [])
    features["theme_match"] = calculate_theme_match_score(theme_prefs, candidate_themes)
    
    # Questionnaire match
    questionnaire_responses = user_profile.get("questionnaire_responses")
    game_modes = candidate_game.get("game_modes", [])
    features["questionnaire_match"] = calculate_questionnaire_match_score(
        questionnaire_responses,
        candidate_genres,
        candidate_themes,
        game_modes,
        # _candidate_feature_dict coerces missing hltb_main to 0.0 (its
        # own established "no data" sentinel for this exact dict) — `or
        # None` restores the real Optional this function expects; no
        # real HLTB game genuinely lists 0 hours, so this is lossless.
        game_hltb_main=candidate_game.get("hltb_main") or None,
        game_steam_tags=candidate_game.get("steam_tags"),
    )
    
    # Feedback-based features (Phase 0A-v2)
    feedback_genre_prefs = user_profile.get("feedback_genre_prefs", {})
    liked_overlap, disliked_overlap = calculate_feedback_genre_overlap(
        feedback_genre_prefs,
        candidate_genres,
    )
    features["liked_genre_overlap"] = liked_overlap
    features["disliked_genre_overlap"] = disliked_overlap
    
    # Developer match from feedback
    liked_devs = user_profile.get("liked_developers", set())
    disliked_devs = user_profile.get("disliked_developers", set())
    candidate_dev = candidate_game.get("developer", "")
    features["liked_same_dev"] = 1.0 if candidate_dev in liked_devs else 0.0
    features["disliked_same_dev"] = 1.0 if candidate_dev in disliked_devs else 0.0
    
    # Game-level features
    features["popularity"] = candidate_game.get("popularity_score", 0.0)
    features["sentiment"] = candidate_game.get("review_sentiment_score", 0.0)
    features["igdb_rating"] = candidate_game.get("igdb_rating", 0.0)
    features["hltb_main"] = candidate_game.get("hltb_main", 0.0)
    
    # Normalize all features
    return normalize_features(features)
