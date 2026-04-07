"""
Recommendation strength scoring module.

Computes an uncalibrated "strength" score (0-100) for each recommendation
based on transparent factor breakdown. This is NOT a calibrated confidence —
it's a relative strength indicator showing why a game was recommended.

Phase 5 will add outcome tracking and calibration to convert this into
a true confidence score.
"""

from dataclasses import dataclass
from typing import Optional


@dataclass
class StrengthFactors:
    """Transparent breakdown of factors contributing to recommendation strength."""
    
    # Core signals (0-1 normalized)
    learned_score: Optional[float] = None  # From logistic ranker
    content_similarity: Optional[float] = None  # From TF-IDF
    questionnaire_match: Optional[float] = None  # From user preferences
    
    # Boosts (additive, each 0-0.15)
    igdb_rating_boost: float = 0.0  # High-rated games
    popularity_boost: float = 0.0  # Well-known titles
    sentiment_boost: float = 0.0  # Positive reviews
    hltb_fit_boost: float = 0.0  # Matches user's typical playtime
    
    # Penalties (subtractive, each 0 to -0.15)
    low_rating_penalty: float = 0.0  # Poorly-rated games
    niche_penalty: float = 0.0  # Very obscure titles
    negative_sentiment_penalty: float = 0.0  # Negative reviews
    length_mismatch_penalty: float = 0.0  # Too long/short vs user's typical games


def calculate_strength_score(
    learned_score: Optional[float],
    content_score: float,
    questionnaire_match: Optional[float],
    igdb_rating: Optional[float],
    popularity_score: Optional[float],
    sentiment_score: Optional[float],
    hltb_main: Optional[float],
    user_avg_playtime: Optional[float],
) -> tuple[float, StrengthFactors]:
    """
    Calculate recommendation strength score (0-100) with transparent factor breakdown.
    
    Args:
        learned_score: Score from logistic ranker (0-1), None if not trained yet
        content_score: TF-IDF similarity score (0-1)
        questionnaire_match: Match with user questionnaire (0-1), None if not answered
        igdb_rating: IGDB rating (0-100), None if missing
        popularity_score: Popularity score (0-1), None if missing
        sentiment_score: Review sentiment (-1 to 1), None if missing
        hltb_main: Main story hours, None if missing
        user_avg_playtime: User's average playtime in hours, None if no history
    
    Returns:
        Tuple of (strength_score, strength_factors)
        - strength_score: 0-100 uncalibrated strength indicator
        - strength_factors: Detailed breakdown of contributing factors
    """
    factors = StrengthFactors()
    
    # Core signals (weighted average of available signals)
    core_signals = []
    
    if learned_score is not None:
        factors.learned_score = learned_score
        core_signals.append((learned_score, 0.5))  # 50% weight
    
    if content_score is not None:
        factors.content_similarity = content_score
        core_signals.append((content_score, 0.3))  # 30% weight
    
    if questionnaire_match is not None:
        factors.questionnaire_match = questionnaire_match
        core_signals.append((questionnaire_match, 0.2))  # 20% weight
    
    # Normalize weights if some signals are missing
    if core_signals:
        total_weight = sum(w for _, w in core_signals)
        base_score = sum(s * (w / total_weight) for s, w in core_signals)
    else:
        base_score = 0.5  # Neutral if no signals available
    
    # Boosts (each up to +0.15)
    if igdb_rating is not None:
        if igdb_rating >= 80:
            factors.igdb_rating_boost = 0.15
        elif igdb_rating >= 70:
            factors.igdb_rating_boost = 0.10
        elif igdb_rating >= 60:
            factors.igdb_rating_boost = 0.05
    
    if popularity_score is not None:
        if popularity_score >= 0.8:
            factors.popularity_boost = 0.10
        elif popularity_score >= 0.5:
            factors.popularity_boost = 0.05
    
    if sentiment_score is not None:
        if sentiment_score >= 0.5:
            factors.sentiment_boost = 0.15
        elif sentiment_score >= 0.2:
            factors.sentiment_boost = 0.08
    
    if hltb_main is not None and user_avg_playtime is not None:
        # Boost if game length matches user's typical playtime (±30%)
        ratio = hltb_main / max(user_avg_playtime, 1.0)
        if 0.7 <= ratio <= 1.3:
            factors.hltb_fit_boost = 0.10
        elif 0.5 <= ratio <= 1.5:
            factors.hltb_fit_boost = 0.05
    
    # Penalties (each up to -0.15)
    if igdb_rating is not None:
        if igdb_rating < 40:
            factors.low_rating_penalty = -0.15
        elif igdb_rating < 50:
            factors.low_rating_penalty = -0.08
    
    if popularity_score is not None:
        if popularity_score < 0.1:
            factors.niche_penalty = -0.10
    
    if sentiment_score is not None:
        if sentiment_score < -0.3:
            factors.negative_sentiment_penalty = -0.15
        elif sentiment_score < -0.1:
            factors.negative_sentiment_penalty = -0.08
    
    if hltb_main is not None and user_avg_playtime is not None:
        # Penalty if game is much longer or shorter than user's typical games
        ratio = hltb_main / max(user_avg_playtime, 1.0)
        if ratio > 2.0 or ratio < 0.3:
            factors.length_mismatch_penalty = -0.10
        elif ratio > 1.5 or ratio < 0.5:
            factors.length_mismatch_penalty = -0.05
    
    # Combine: base + boosts + penalties
    total_boost = (
        factors.igdb_rating_boost +
        factors.popularity_boost +
        factors.sentiment_boost +
        factors.hltb_fit_boost
    )
    
    total_penalty = (
        factors.low_rating_penalty +
        factors.niche_penalty +
        factors.negative_sentiment_penalty +
        factors.length_mismatch_penalty
    )
    
    # Final score: clamp to [0, 1], then scale to [0, 100]
    raw_score = base_score + total_boost + total_penalty
    strength_score = max(0.0, min(1.0, raw_score)) * 100
    
    return strength_score, factors


def format_strength_factors(factors: StrengthFactors) -> dict[str, str]:
    """
    Format strength factors into human-readable strings for UI display.
    
    Returns:
        Dictionary mapping factor names to formatted strings
    """
    result = {}
    
    # Core signals
    if factors.learned_score is not None:
        result["Personalized Match"] = f"{factors.learned_score * 100:.0f}%"
    if factors.content_similarity is not None:
        result["Genre Similarity"] = f"{factors.content_similarity * 100:.0f}%"
    if factors.questionnaire_match is not None:
        result["Preference Match"] = f"{factors.questionnaire_match * 100:.0f}%"
    
    # Boosts
    if factors.igdb_rating_boost > 0:
        result["High Rating"] = f"+{factors.igdb_rating_boost * 100:.0f}%"
    if factors.popularity_boost > 0:
        result["Popular Title"] = f"+{factors.popularity_boost * 100:.0f}%"
    if factors.sentiment_boost > 0:
        result["Positive Reviews"] = f"+{factors.sentiment_boost * 100:.0f}%"
    if factors.hltb_fit_boost > 0:
        result["Good Length Fit"] = f"+{factors.hltb_fit_boost * 100:.0f}%"
    
    # Penalties
    if factors.low_rating_penalty < 0:
        result["Low Rating"] = f"{factors.low_rating_penalty * 100:.0f}%"
    if factors.niche_penalty < 0:
        result["Niche Title"] = f"{factors.niche_penalty * 100:.0f}%"
    if factors.negative_sentiment_penalty < 0:
        result["Mixed Reviews"] = f"{factors.negative_sentiment_penalty * 100:.0f}%"
    if factors.length_mismatch_penalty < 0:
        result["Length Mismatch"] = f"{factors.length_mismatch_penalty * 100:.0f}%"
    
    return result
