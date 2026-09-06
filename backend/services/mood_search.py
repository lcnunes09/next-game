"""
Mood Search — grounded retrieval + constrained selection, not freeform
generation.

Why this exists: the previous version of this feature (see git history —
llm_router.py + ollama_client.py's old mood_search) handed the LLM a
static, mood-blind top-30-by-rating slice of the user's backlog and, when
that came up short, explicitly told it to invent a purchase suggestion
with zero candidate list and zero grounding — this could recommend one
of the user's own 90+-hour favorite games back to them as a fresh "cozy"
discovery, and confidently answer a nonsense query with invented
justifications.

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
import re
from typing import Optional

from sqlalchemy.orm import Session

from models import Game, User
from recommender.hybrid import (
    candidate_embedding_for,
    get_discover_candidate_game_ids,
    get_mood_search_backlog_candidate_ids,
)
from schemas import GameRead, MoodMatchRead, MoodSearchRead
from services.embeddings import cosine_sim, embed_text
from services.game_features import descriptor_tags
from llm.ollama_client import mood_search as generate_mood_picks

logger = logging.getLogger(__name__)

#: How many candidates from each pool the LLM actually sees — enough to
#: give it a real choice, short enough to keep the prompt small.
_TOP_K_PER_POOL = 10
#: How many picks the frontend renders — a mood search result is a
#: shortlist, not an exhaustive one.
_MAX_TOTAL_PICKS = 5

#: Query words signaling a request for something calm and low-stress —
#: matched against a candidate's own IGDB theme to exclude a structural
#: tonal mismatch before the LLM ever sees the candidate at all. The LLM
#: is also told to reject this kind of mismatch on its own (see
#: mood_search()'s prompt in ollama_client.py), but a local model's
#: instruction-following isn't reliable enough to be the only guard —
#: this is the deterministic backstop, same shape as ollama_client.py's
#: own _CROSS_ATTRIBUTION_TERMS. Confirmed categories, not exhaustive.
_CALM_MOOD_WORDS = frozenset({
    "cozy", "cosy", "relaxing", "relax", "chill", "wholesome",
    "comforting", "comfort", "gentle", "soothing", "easygoing", "calm",
})
_CALM_INCOMPATIBLE_THEMES = frozenset({"horror"})

#: The reverse direction of the same mismatch: unlike "cozy" (no matching
#: IGDB theme exists to require), "Horror" is a real IGDB theme, so an
#: explicit request for something scary/intense can require it directly
#: rather than only excluding its opposite — the same "The Forgotten
#: City" game that correctly passed the calm filter (it carries no Horror
#: theme) has no business being picked for a horror request either, and a
#: requirement catches that where an exclusion-only rule can't.
_INTENSE_MOOD_WORDS = frozenset({
    "horror", "scary", "spooky", "terrifying", "frightening", "creepy",
    "unsettling", "disturbing",
})
_INTENSE_REQUIRED_THEMES = frozenset({"horror", "thriller"})
_INTENSE_REQUIRED_TAGS = frozenset({"psychological horror", "survival horror"})

#: Phrases signaling the player explicitly wants something they don't
#: already own — matched as substrings since this is phrase-shaped intent,
#: not single mood words. The LLM is separately told to prefer a backlog
#: pick only on genuinely comparable fit (see mood_search()'s prompt in
#: ollama_client.py), but a soft preference like that is not a reliable
#: way to honor an explicit exclusion request — this is the deterministic
#: guard. Confirmed phrasings, not exhaustive.
_CATALOG_ONLY_PHRASES = (
    "outside of my backlog", "outside my backlog", "not in my backlog",
    "not already in my backlog", "outside of my library", "outside my library",
    "not in my library", "not already in my library", "don't already own",
    "dont already own", "don't own", "dont own", "haven't played",
    "havent played", "not owned", "i don't have", "i dont have",
)


def _requests_a_calm_mood(query: str) -> bool:
    words = set(re.findall(r"[a-z']+", query.lower()))
    return bool(words & _CALM_MOOD_WORDS)


def _matches_calm_mood(game: Game) -> bool:
    themes = {t.lower() for t in (game.themes or [])}
    return not (themes & _CALM_INCOMPATIBLE_THEMES)


def _requests_an_intense_mood(query: str) -> bool:
    words = set(re.findall(r"[a-z']+", query.lower()))
    return bool(words & _INTENSE_MOOD_WORDS)


def _matches_intense_mood(game: Game) -> bool:
    themes = {t.lower() for t in (game.themes or [])}
    tags = {t.lower() for t in (game.steam_tags or [])}
    return bool(themes & _INTENSE_REQUIRED_THEMES) or bool(tags & _INTENSE_REQUIRED_TAGS)


def _requests_catalog_only(query: str) -> bool:
    q = query.lower()
    return any(phrase in q for phrase in _CATALOG_ONLY_PHRASES)


def _load_ranked_pool(db: Session, game_ids: set[int]) -> list[Game]:
    """Real Game rows for a candidate id set — every one of them, not a
    rating-filtered subset. Unlike Discover's SCORING_POOL_SIZE cap (which
    exists because Discover's per-candidate cost is real: learned-ranker
    inference, diversity badges), mood search's only per-candidate cost
    here is a cached-embedding cosine lookup — negligible even across the
    whole catalog. A rating pre-filter would silently drop exactly the
    games most likely to matter for an off-the-beaten-path mood query
    (a niche, well-tagged "Cozy" indie title sitting just outside the
    catalog's top-300-by-rating) before similarity ever gets a say."""
    if not game_ids:
        return []
    return db.query(Game).filter(Game.id.in_(game_ids)).all()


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
    """genres/themes/tags are the only signal the LLM gets to judge mood
    fit with (see mood_search() in ollama_client.py) — themes carry the
    actual tone (Horror, Comedy, Drama, ...) that genres alone don't, and
    descriptor_tags surfaces community mood labels (Relaxing, Cozy,
    Difficult, Atmospheric, ...) verbatim. A genres-only view can't tell
    a cozy management sim from a horror RPG when both happen to carry
    "Strategy" as a genre."""
    return [
        {
            "tag": f"{prefix}{i + 1}",
            "game": game,
            "genres": ", ".join((game.genres or [])[:3]),
            "themes": ", ".join((game.themes or [])[:3]),
            "tags": ", ".join(descriptor_tags(game.steam_tags, limit=5)),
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

    backlog_pool = [] if _requests_catalog_only(query) else _load_ranked_pool(db, backlog_ids)
    catalog_pool = _load_ranked_pool(db, catalog_ids)

    if _requests_a_calm_mood(query):
        backlog_pool = [g for g in backlog_pool if _matches_calm_mood(g)]
        catalog_pool = [g for g in catalog_pool if _matches_calm_mood(g)]
    if _requests_an_intense_mood(query):
        backlog_pool = [g for g in backlog_pool if _matches_intense_mood(g)]
        catalog_pool = [g for g in catalog_pool if _matches_intense_mood(g)]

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

    _prompt_fields = ("tag", "name", "genres", "themes", "tags", "rating")
    picks = generate_mood_picks(
        query,
        [{k: c[k] for k in _prompt_fields} for c in backlog_candidates],
        [{k: c[k] for k in _prompt_fields} for c in catalog_candidates],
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
