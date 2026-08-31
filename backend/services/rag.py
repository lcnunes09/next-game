"""
Retrieval-Augmented Generation (RAG) for game recommendations.

Instead of always picking the most "helpful" reviews, we build a semantic
taste-profile vector from the player's actual library and retrieve the reviews
for a recommended game that are most *relevant to that player's preferences*.

Example:
  Player loves: NieR:Automata (story-driven action RPG), Hades (fast roguelite)
  Recommending: Remnant — From the Ashes
  Query vector: "action RPG story dark narrative fast combat roguelite"
  Retrieved: Remnant reviews that discuss combat depth, replayability, story

This is far better than just picking the most-upvoted reviews, which may praise
the wrong aspects for this particular player.
"""
import logging
import numpy as np
from typing import Optional

logger = logging.getLogger(__name__)

# How many reviews to retrieve per recommended game (more = richer explanation)
_TOP_K = 5
# Max chars we include from each review in the prompt
_MAX_REVIEW_CHARS = 280


def _build_taste_query(top_played: list, favorites: list) -> str:
    """
    Build a natural-language taste query from the player's profile.
    This gets embedded and used to find the most relevant reviews.

    top_played: list of (Game, playtime_minutes) tuples
    favorites:  list of Game objects
    """
    genre_counts: dict[str, int] = {}
    theme_counts: dict[str, int] = {}
    mode_counts: dict[str, int] = {}

    all_games = []

    # Weight genres/themes by playtime
    for game, mins in top_played[:8]:
        if not game:
            continue
        all_games.append(game.name)
        weight = max(1, round(mins / 3600))  # hours → weight
        for g in (game.genres or [])[:4]:
            genre_counts[g] = genre_counts.get(g, 0) + weight
        for t in (game.themes or [])[:3]:
            theme_counts[t] = theme_counts.get(t, 0) + weight
        for m in (game.game_modes or [])[:2]:
            mode_counts[m] = mode_counts.get(m, 0) + 1

    # Favorites add extra weight
    for game in favorites[:5]:
        if not game:
            continue
        for g in (game.genres or [])[:4]:
            genre_counts[g] = genre_counts.get(g, 0) + 3
        for t in (game.themes or [])[:3]:
            theme_counts[t] = theme_counts.get(t, 0) + 2

    # Build the query string: most prominent traits first
    top_genres = sorted(genre_counts, key=genre_counts.get, reverse=True)[:4]
    top_themes = sorted(theme_counts, key=theme_counts.get, reverse=True)[:3]
    top_modes  = sorted(mode_counts,  key=mode_counts.get,  reverse=True)[:2]

    parts = []
    if top_genres:
        parts.append(" ".join(top_genres))
    if top_themes:
        parts.append(" ".join(top_themes))
    if top_modes:
        parts.append(" ".join(top_modes))
    if all_games[:3]:
        parts.append("games like " + ", ".join(all_games[:3]))

    return " ".join(parts) or "gaming"


def retrieve_relevant_reviews(
    db,
    steam_appid: int,
    top_played: list,
    favorites: list,
    top_k: int = _TOP_K,
) -> list:
    """
    Return the top_k GameReview objects for `steam_appid` most semantically
    relevant to this player's taste profile.

    Falls back to most-helpful reviews if embeddings aren't available yet.
    """
    from models import GameReview
    from services.embeddings import embed_text, bytes_to_vec, cosine_sim

    # Fetch all reviews for this game that have embeddings
    reviews_with_emb = (
        db.query(GameReview)
        .filter(
            GameReview.steam_appid == steam_appid,
            GameReview.embedding.isnot(None),
        )
        .all()
    )

    if not reviews_with_emb:
        # No embeddings yet — fall back to most-helpful votes, mixing +/-
        logger.debug("No embeddings for appid %s, falling back to vote-sort", steam_appid)
        positive = (
            db.query(GameReview)
            .filter(GameReview.steam_appid == steam_appid, GameReview.voted_up.is_(True))
            .order_by(GameReview.votes_helpful.desc())
            .limit(2).all()
        )
        critical = (
            db.query(GameReview)
            .filter(GameReview.steam_appid == steam_appid, GameReview.voted_up.is_(False))
            .order_by(GameReview.votes_helpful.desc())
            .limit(1).all()
        )
        return positive + critical

    try:
        # Build taste query and embed it
        query_text = _build_taste_query(top_played, favorites)
        query_vec = embed_text(query_text)

        # Score each review by cosine similarity to the taste profile
        scored = []
        for rev in reviews_with_emb:
            rev_vec = bytes_to_vec(rev.embedding)
            score = cosine_sim(query_vec, rev_vec)
            scored.append((score, rev))

        # Sort by relevance; ensure we have at least one critical review if available
        scored.sort(key=lambda x: x[0], reverse=True)

        top_positive = [r for _, r in scored if r.voted_up][:max(top_k - 1, 2)]
        top_critical = [r for _, r in scored if not r.voted_up][:1]

        result = top_positive + top_critical
        return result[:top_k]

    except Exception as exc:
        logger.warning("RAG retrieval failed for %s: %s", steam_appid, exc)
        # Graceful fallback
        return (
            db.query(GameReview)
            .filter(GameReview.steam_appid == steam_appid)
            .order_by(GameReview.votes_helpful.desc())
            .limit(top_k).all()
        )


def format_reviews_for_prompt(reviews: list, game_name: str) -> str:
    """
    Format retrieved reviews into a readable block for the LLM prompt.

    Confirmed live: a constraint stated only in the prompt's distant "Rules"
    section — these quotes describe {game_name} alone, never another game
    named elsewhere in the prompt — was not enough on its own for the local
    model in use. It kept borrowing a descriptor from a {game_name} review
    (e.g. "souls-like") and applying it to an unrelated game named in the
    player's profile instead. Repeating the constraint right here, adjacent
    to the quotes it governs, is what actually stopped it — proximity to
    the temptation mattered more than the rule's presence somewhere in the
    prompt.
    """
    if not reviews:
        return ""

    lines = [
        f"What players actually say about {game_name} "
        f"(these quotes are about {game_name} ONLY — never apply anything "
        f"said here to a different game named elsewhere in this prompt):"
    ]
    for r in reviews:
        sentiment = "Positive" if r.voted_up else "Critical"
        hours = f"{r.author_playtime_hours:.0f}h" if r.author_playtime_hours else "?"
        text = r.review_text
        if len(text) > _MAX_REVIEW_CHARS:
            text = text[:_MAX_REVIEW_CHARS].rsplit(" ", 1)[0] + "…"
        lines.append(f'  [{sentiment}, {hours}]: "{text}"')

    return "\n".join(lines)
