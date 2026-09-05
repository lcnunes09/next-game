"""
Mood Search — grounded retrieval + constrained selection, not freeform
generation.

Why this exists: the previous version of this feature (see git history —
llm_router.py + ollama_client.py's old mood_search) handed the LLM a
static, mood-blind top-30-by-rating slice of the user's backlog and, when
that came up short, explicitly told it to invent a purchase suggestion
with zero candidate list and zero grounding. Confirmed live: this
recommended one of the user's own 90+-hour favorite games back to them as
a fresh "cozy" discovery, and confidently answered a nonsense query with
invented justifications.

This module retrieves two REAL candidate pools — the user's own unplayed
backlog, and the catalog, filtered through the exact same exclusion rules
every other recommendation lane already uses (recommender.hybrid's
get_discover_candidate_game_ids) — ranks each by cosine similarity between
the mood query's embedding and each candidate's metadata embedding
(the same embedding space real recommendation scoring already uses), and
hands only the top few from each pool to the LLM by an opaque tag it
cannot paraphrase or invent past. A played/dismissed/disliked/wishlisted
game can never enter either pool, so it structurally cannot be a result.
"""
import logging
from typing import Optional

from sqlalchemy.orm import Session

from models import Game, User
from recommender.hybrid import (
    SCORING_POOL_SIZE,
    candidate_embedding_for,
    get_discover_candidate_game_ids,
    get_mood_search_backlog_candidate_ids,
)
from schemas import GameRead, MoodMatchRead, MoodSearchRead
from services.embeddings import cosine_sim, embed_text
from llm.ollama_client import mood_search as generate_mood_picks

logger = logging.getLogger(__name__)

#: How many candidates from each pool the LLM actually sees — enough to
#: give it a real choice, short enough to keep the prompt small.
_TOP_K_PER_POOL = 10
#: How many picks the frontend renders — a mood search result is a
#: shortlist, not an exhaustive one.
_MAX_TOTAL_PICKS = 5


def _load_ranked_pool(db: Session, game_ids: set[int], cap: int) -> list[Game]:
    """Real Game rows for a candidate id set, pre-filtered to `cap` by
    igdb_rating BEFORE anything gets embedded — the same SCORING_POOL_SIZE
    cost every Discover/Library page load already pays synchronously, not
    a new perf envelope. Ranking itself happens after, by query
    similarity, not by this rating order."""
    if not game_ids:
        return []
    return (
        db.query(Game)
        .filter(Game.id.in_(game_ids))
        .order_by(Game.igdb_rating.desc().nullslast())
        .limit(cap)
        .all()
    )


def _rank_by_query_similarity(
    games: list[Game], query_embedding, embedding_cache: dict, top_k: int,
) -> list[tuple[Game, float]]:
    """Cosine-rank real games against the mood query's embedding. A game
    with insufficient metadata to embed at all (candidate_embedding_for
    returns None) is skipped, not scored zero — it simply isn't a
    candidate for this query, same as elsewhere in this codebase."""
    scored: list[tuple[Game, float]] = []
    for game in games:
        embedding = candidate_embedding_for(game, embedding_cache)
        if embedding is None:
            continue
        scored.append((game, cosine_sim(query_embedding, embedding)))
    scored.sort(key=lambda pair: pair[1], reverse=True)
    return scored[:top_k]


def _to_candidate_dicts(ranked: list[tuple[Game, float]], prefix: str) -> list[dict]:
    return [
        {
            "tag": f"{prefix}{i + 1}",
            "game": game,
            "genres": ", ".join((game.genres or [])[:3]),
            "name": game.name,
            "rating": game.igdb_rating,
            "similarity": round(float(score), 4),
        }
        for i, (game, score) in enumerate(ranked)
    ]


def build_mood_search_results(user: User, db: Session, query: str) -> MoodSearchRead:
    """The orchestration entrypoint api/llm_router.py calls for POST
    /api/llm/mood. Every result in the response is a real Game row that
    was retrieved and filtered before the LLM ever saw it."""
    query_embedding = embed_text(query)

    backlog_ids = get_mood_search_backlog_candidate_ids(user, db)
    catalog_ids = get_discover_candidate_game_ids(user, db)

    backlog_pool = _load_ranked_pool(db, backlog_ids, SCORING_POOL_SIZE)
    catalog_pool = _load_ranked_pool(db, catalog_ids, SCORING_POOL_SIZE)

    embedding_cache: dict = {}
    ranked_backlog = _rank_by_query_similarity(backlog_pool, query_embedding, embedding_cache, _TOP_K_PER_POOL)
    ranked_catalog = _rank_by_query_similarity(catalog_pool, query_embedding, embedding_cache, _TOP_K_PER_POOL)

    if not ranked_backlog and not ranked_catalog:
        return MoodSearchRead(
            query=query,
            matches=[],
            note="Not enough library or catalog data yet to search by mood.",
        )

    backlog_candidates = _to_candidate_dicts(ranked_backlog, "B")
    catalog_candidates = _to_candidate_dicts(ranked_catalog, "C")
    by_tag = {c["tag"]: c for c in backlog_candidates + catalog_candidates}

    picks = generate_mood_picks(
        query,
        [{"tag": c["tag"], "name": c["name"], "genres": c["genres"], "rating": c["rating"]} for c in backlog_candidates],
        [{"tag": c["tag"], "name": c["name"], "genres": c["genres"], "rating": c["rating"]} for c in catalog_candidates],
    )

    matches: list[MoodMatchRead] = []
    for pick in picks[:_MAX_TOTAL_PICKS]:
        candidate = by_tag.get(pick["tag"])
        if candidate is None:
            continue
        game: Game = candidate["game"]
        matches.append(
            MoodMatchRead(
                game_id=game.id,
                name=game.name,
                steam_appid=game.steam_appid,
                header_image=game.header_image,
                igdb_cover_url=game.igdb_cover_url,
                in_backlog=candidate["tag"].startswith("B"),
                similarity=candidate["similarity"],
                reason=pick["reason"],
                game=GameRead.model_validate(game),
            )
        )

    if not matches:
        return MoodSearchRead(
            query=query,
            matches=[],
            note="Couldn't find a confident match for that mood — try describing it differently.",
        )

    return MoodSearchRead(query=query, matches=matches)
