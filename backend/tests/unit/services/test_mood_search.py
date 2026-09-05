"""
services/mood_search.py — the grounded-retrieval rework of Mood Search.

The regression this whole module exists to prevent: a played, favorited
game (confirmed live as Hades II, 90+ hours) was being recommended back
to the user as a fresh "cozy" discovery, because the old implementation
had no candidate pool at all for its "suggest something to buy" branch.
These tests prove a played game can never enter either candidate pool,
and that the LLM can never name anything outside what it was actually
given.
"""
from unittest.mock import patch

import numpy as np
import pytest

from models import RecommendationFeedback
from services.mood_search import (
    _MAX_TOTAL_PICKS,
    _load_ranked_pool,
    _rank_by_query_similarity,
    _to_candidate_dicts,
    build_mood_search_results,
)
from recommender.hybrid import SCORING_POOL_SIZE
from tests.conftest import make_game, make_user, make_user_game, make_wishlist


def vec(*components: float) -> np.ndarray:
    return np.array(components, dtype=np.float32)


class TestRankByQuerySimilarity:
    def test_orders_by_descending_similarity(self, db):
        query = vec(1.0, 0.0)
        far = make_game(db, steam_appid=1, name="Far")
        near = make_game(db, steam_appid=2, name="Near")
        embeddings = {far.id: vec(0.1, 0.99), near.id: vec(0.99, 0.1)}

        with patch("services.mood_search.candidate_embedding_for", side_effect=lambda g, cache: embeddings[g.id]):
            ranked = _rank_by_query_similarity([far, near], query, {}, top_k=5)

        assert [g.name for g, _ in ranked] == ["Near", "Far"]

    def test_skips_games_with_no_embedding(self, db):
        query = vec(1.0, 0.0)
        embeddable = make_game(db, steam_appid=1, name="Embeddable")
        bare = make_game(db, steam_appid=2, name="Bare")

        def fake_embedding(game, cache):
            return vec(1.0, 0.0) if game.id == embeddable.id else None

        with patch("services.mood_search.candidate_embedding_for", side_effect=fake_embedding):
            ranked = _rank_by_query_similarity([embeddable, bare], query, {}, top_k=5)

        assert [g.name for g, _ in ranked] == ["Embeddable"]

    def test_caps_at_top_k(self, db):
        query = vec(1.0, 0.0)
        games = [make_game(db, steam_appid=i, name=f"g{i}") for i in range(5)]

        with patch("services.mood_search.candidate_embedding_for", return_value=vec(1.0, 0.0)):
            ranked = _rank_by_query_similarity(games, query, {}, top_k=2)

        assert len(ranked) == 2


class TestToCandidateDicts:
    def test_builds_tagged_dicts_with_expected_fields(self, db):
        game = make_game(db, steam_appid=1, name="Hollow Knight", genres=["Metroidvania", "Platform", "Indie", "Extra"])
        out = _to_candidate_dicts([(game, 0.87)], prefix="B")
        assert out == [{
            "tag": "B1", "game": game, "genres": "Metroidvania, Platform, Indie",
            "name": "Hollow Knight", "rating": game.igdb_rating, "similarity": 0.87,
        }]

    def test_tags_increment_per_prefix(self, db):
        a = make_game(db, steam_appid=1, name="A")
        b = make_game(db, steam_appid=2, name="B")
        out = _to_candidate_dicts([(a, 0.9), (b, 0.8)], prefix="C")
        assert [c["tag"] for c in out] == ["C1", "C2"]


class TestLoadRankedPool:
    def test_empty_id_set_returns_empty_without_a_query(self, db):
        assert _load_ranked_pool(db, set(), cap=10) == []

    def test_pre_filter_cap_is_applied_before_ranking(self, db):
        games = [make_game(db, steam_appid=i, name=f"g{i}", igdb_rating=float(i)) for i in range(10)]
        ids = {g.id for g in games}
        pool = _load_ranked_pool(db, ids, cap=3)
        assert len(pool) == 3
        # Highest igdb_rating first — the pre-embedding sort order.
        assert [g.name for g in pool] == ["g9", "g8", "g7"]


@pytest.fixture
def fake_embed_text():
    with patch("services.mood_search.embed_text", return_value=vec(1.0, 0.0)) as mock:
        yield mock


class TestBuildMoodSearchResults:
    def test_a_played_favorited_game_never_enters_either_pool(self, db, fake_embed_text):
        """Direct regression test for the live Hades II bug: a played,
        favorited game must be structurally unreachable as a mood-search
        result, not merely unlikely."""
        user = make_user(db)
        played_favorite = make_game(db, steam_appid=1, name="Hades II")
        make_user_game(db, user, played_favorite, playtime_minutes=5400, is_favorite=True, status="playing")
        make_game(db, steam_appid=2, name="Some Catalog Game")  # keeps the catalog pool non-empty

        with patch("services.mood_search.candidate_embedding_for", return_value=vec(1.0, 0.0)):
            with patch("services.mood_search.generate_mood_picks", return_value=[]) as mock_llm:
                result = build_mood_search_results(user, db, "something cozy and relaxing")

        assert result.matches == []
        # The played/favorited game was never even offered to the model.
        backlog_arg, catalog_arg = mock_llm.call_args[0][1], mock_llm.call_args[0][2]
        all_names = {c["name"] for c in backlog_arg} | {c["name"] for c in catalog_arg}
        assert "Hades II" not in all_names

    def test_backlog_pool_is_unplayed_owned_not_hidden(self, db, fake_embed_text):
        user = make_user(db)
        backlog_game = make_game(db, steam_appid=1, name="Stardew Valley")
        make_user_game(db, user, backlog_game, playtime_minutes=0)
        hidden_game = make_game(db, steam_appid=2, name="Hidden Game")
        make_user_game(db, user, hidden_game, playtime_minutes=0, hidden=True)

        with patch("services.mood_search.candidate_embedding_for", return_value=vec(1.0, 0.0)):
            with patch("services.mood_search.generate_mood_picks", return_value=[]) as mock_llm:
                build_mood_search_results(user, db, "something relaxing")

        backlog_arg = mock_llm.call_args[0][1]
        names = {c["name"] for c in backlog_arg}
        assert "Stardew Valley" in names
        assert "Hidden Game" not in names

    def test_catalog_pool_excludes_dismissed_disliked_and_wishlisted(self, db, fake_embed_text):
        user = make_user(db)
        dismissed = make_game(db, steam_appid=1, name="Dismissed Game")
        disliked = make_game(db, steam_appid=2, name="Disliked Game")
        wishlisted = make_game(db, steam_appid=3, name="Wishlisted Game")
        fine = make_game(db, steam_appid=4, name="Fine Game")
        db.add(RecommendationFeedback(user_id=user.id, game_id=dismissed.id, feedback_type="dismiss"))
        db.add(RecommendationFeedback(user_id=user.id, game_id=disliked.id, feedback_type="dislike"))
        db.commit()
        make_wishlist(db, user, wishlisted)

        with patch("services.mood_search.candidate_embedding_for", return_value=vec(1.0, 0.0)):
            with patch("services.mood_search.generate_mood_picks", return_value=[]) as mock_llm:
                build_mood_search_results(user, db, "something new")

        catalog_arg = mock_llm.call_args[0][2]
        names = {c["name"] for c in catalog_arg}
        assert names == {"Fine Game"}

    def test_empty_pools_return_a_static_note_without_calling_the_llm(self, db, fake_embed_text):
        user = make_user(db)
        with patch("services.mood_search.generate_mood_picks") as mock_llm:
            result = build_mood_search_results(user, db, "anything")

        mock_llm.assert_not_called()
        assert result.matches == []
        assert result.note == "Not enough library or catalog data yet to search by mood."

    def test_zero_validated_picks_returns_an_honest_note(self, db, fake_embed_text):
        user = make_user(db)
        make_game(db, steam_appid=1, name="Some Catalog Game")

        with patch("services.mood_search.candidate_embedding_for", return_value=vec(1.0, 0.0)):
            with patch("services.mood_search.generate_mood_picks", return_value=[]):
                result = build_mood_search_results(user, db, "asdkjaslkdjaslkdj")

        assert result.matches == []
        assert result.note == "Couldn't find a confident match for that mood — try describing it differently."

    def test_a_validated_pick_maps_back_to_a_real_hydrated_game(self, db, fake_embed_text):
        user = make_user(db)
        backlog_game = make_game(db, steam_appid=1, name="Backlog Pick", header_image="http://x/1.jpg")
        make_user_game(db, user, backlog_game, playtime_minutes=0)

        with patch("services.mood_search.candidate_embedding_for", return_value=vec(1.0, 0.0)):
            with patch("services.mood_search.generate_mood_picks", return_value=[{"tag": "B1", "reason": "It's cozy."}]):
                result = build_mood_search_results(user, db, "something cozy")

        assert len(result.matches) == 1
        match = result.matches[0]
        assert match.game_id == backlog_game.id
        assert match.name == "Backlog Pick"
        assert match.in_backlog is True
        assert match.reason == "It's cozy."
        assert match.game is not None and match.game.id == backlog_game.id

    def test_a_tag_the_llm_invents_is_silently_ignored(self, db, fake_embed_text):
        """The LLM's own output is never trusted past ollama_client's
        validation, but if it somehow returned an unknown tag, the
        orchestration layer must not error or fabricate a match for it."""
        user = make_user(db)
        make_game(db, steam_appid=1, name="Real Game")
        with patch("services.mood_search.candidate_embedding_for", return_value=vec(1.0, 0.0)):
            with patch("services.mood_search.generate_mood_picks", return_value=[{"tag": "Z99", "reason": "nope"}]):
                result = build_mood_search_results(user, db, "something")

        assert result.matches == []
        assert result.note is not None

    def test_caps_matches_at_max_total_picks(self, db, fake_embed_text):
        user = make_user(db)
        for i in range(_MAX_TOTAL_PICKS + 3):
            g = make_game(db, steam_appid=i, name=f"Game {i}")
            make_user_game(db, user, g, playtime_minutes=0)

        fake_picks = [{"tag": f"B{i+1}", "reason": "fits"} for i in range(_MAX_TOTAL_PICKS + 3)]
        with patch("services.mood_search.candidate_embedding_for", return_value=vec(1.0, 0.0)):
            with patch("services.mood_search.generate_mood_picks", return_value=fake_picks):
                result = build_mood_search_results(user, db, "something")

        assert len(result.matches) == _MAX_TOTAL_PICKS

    def test_pool_pre_filter_cap_matches_scoring_pool_size(self, db, fake_embed_text):
        """Confirms the perf decision: the pre-embedding cap reuses the
        same SCORING_POOL_SIZE Discover/Library already pay synchronously,
        rather than a new number."""
        user = make_user(db)
        for i in range(SCORING_POOL_SIZE + 20):
            g = make_game(db, steam_appid=i, name=f"g{i}", igdb_rating=float(i))
            make_user_game(db, user, g, playtime_minutes=0)

        with patch("services.mood_search.candidate_embedding_for", return_value=vec(1.0, 0.0)) as mock_embed:
            with patch("services.mood_search.generate_mood_picks", return_value=[]):
                build_mood_search_results(user, db, "something")

        # Called once per distinct game reaching the embedding step, across
        # both pools — the catalog pool is empty here (all games owned), so
        # this is purely the backlog pool's cap.
        assert mock_embed.call_count == min(SCORING_POOL_SIZE, SCORING_POOL_SIZE + 20)
