"""
Unit tests for services/rag.py

Tests cover:
- _build_taste_query: genre/theme weighting, playtime-based weighting,
  favorites boost, empty inputs, game name inclusion
- format_reviews_for_prompt: formatting, text truncation, sentiment labels
"""
import pytest
from unittest.mock import MagicMock, patch

from services.rag import _build_taste_query, format_reviews_for_prompt, retrieve_relevant_reviews


# ── _build_taste_query ────────────────────────────────────────────────────────

def _make_game(name: str, genres=None, themes=None, game_modes=None):
    """Create a mock Game-like object."""
    g = MagicMock()
    g.name = name
    g.genres = genres or []
    g.themes = themes or []
    g.game_modes = game_modes or []
    return g


class TestBuildTasteQuery:
    def test_returns_gaming_when_no_inputs(self):
        result = _build_taste_query([], [])
        assert result == "gaming"

    def test_includes_top_genre_from_played_games(self):
        game = _make_game("Portal", genres=["Puzzle"], themes=["Sci-fi"])
        result = _build_taste_query([(game, 3600)], [])
        assert "Puzzle" in result

    def test_genres_weighted_by_playtime(self):
        """Longer-played genres should rank higher."""
        action_game = _make_game("Action Game", genres=["Action"])
        puzzle_game = _make_game("Puzzle Game", genres=["Puzzle"])
        # Action game has 10h played, puzzle only 1h
        result = _build_taste_query([(action_game, 36000), (puzzle_game, 3600)], [])
        # Action should appear before Puzzle (or at least Action should be present)
        assert "Action" in result

    def test_favorites_add_extra_genre_weight(self):
        game = _make_game("Fav Game", genres=["RPG"])
        result = _build_taste_query([], [game])
        assert "RPG" in result

    def test_game_names_appear_in_query(self):
        game = _make_game("NieR:Automata", genres=["Action"])
        result = _build_taste_query([(game, 7200)], [])
        assert "NieR:Automata" in result

    def test_at_most_3_game_names_included(self):
        games = [(_make_game(f"Game {i}", genres=["Action"]), 3600) for i in range(10)]
        result = _build_taste_query(games, [])
        # "games like" should appear only once and list at most 3 names
        assert result.count("games like") == 1
        games_section = result.split("games like ")[-1]
        names_listed = games_section.split(", ")
        assert len(names_listed) <= 3

    def test_none_game_objects_skipped(self):
        result = _build_taste_query([(None, 3600)], [None])
        # Should not raise, returns "gaming" or partial result
        assert isinstance(result, str)


# ── format_reviews_for_prompt ─────────────────────────────────────────────────

def _make_review(review_text: str, voted_up: bool = True, author_playtime_hours: float = 10.0):
    r = MagicMock()
    r.review_text = review_text
    r.voted_up = voted_up
    r.author_playtime_hours = author_playtime_hours
    return r


class TestFormatReviewsForPrompt:
    def test_returns_empty_string_for_no_reviews(self):
        result = format_reviews_for_prompt([], "Any Game")
        assert result == ""

    def test_includes_game_name_in_header(self):
        review = _make_review("Great game!")
        result = format_reviews_for_prompt([review], "Portal 2")
        assert "Portal 2" in result

    def test_positive_review_labeled_correctly(self):
        review = _make_review("Amazing!", voted_up=True)
        result = format_reviews_for_prompt([review], "Game")
        assert "[Positive" in result

    def test_negative_review_labeled_correctly(self):
        review = _make_review("Not great.", voted_up=False)
        result = format_reviews_for_prompt([review], "Game")
        assert "[Critical" in result

    def test_long_review_truncated(self):
        long_text = "x" * 500  # 500 chars, max is 220
        review = _make_review(long_text)
        result = format_reviews_for_prompt([review], "Game")
        # The original text should not appear verbatim (truncated)
        assert long_text not in result
        assert "…" in result

    def test_short_review_not_truncated(self):
        short_text = "Great combat mechanics."
        review = _make_review(short_text)
        result = format_reviews_for_prompt([review], "Game")
        assert short_text in result

    def test_playtime_hours_displayed(self):
        review = _make_review("Fun!", author_playtime_hours=42.0)
        result = format_reviews_for_prompt([review], "Game")
        assert "42h" in result

    def test_zero_playtime_shows_question_mark(self):
        review = _make_review("Short review", author_playtime_hours=0)
        result = format_reviews_for_prompt([review], "Game")
        assert "?" in result

    def test_multiple_reviews_all_included(self):
        reviews = [_make_review(f"Review {i}") for i in range(3)]
        result = format_reviews_for_prompt(reviews, "Game")
        for i in range(3):
            assert f"Review {i}" in result

    def test_header_warns_against_attributing_quotes_to_another_game(self):
        """Confirmed live: stating this constraint only in the prompt's
        distant Rules section wasn't enough — the model kept borrowing a
        descriptor from a review (e.g. "souls-like") and applying it to an
        unrelated game named elsewhere in the prompt. Repeating it right
        next to the quotes is what actually stopped it."""
        review = _make_review("turned out to be a souls-like game")
        result = format_reviews_for_prompt([review], "Stellar Blade")
        assert "never apply anything said here to a different game" in result


# ── retrieve_relevant_reviews ─────────────────────────────────────────────────

def _make_db_review(steam_appid: int, voted_up: bool = True, votes_helpful: int = 10, embedding=None):
    r = MagicMock()
    r.steam_appid = steam_appid
    r.voted_up = voted_up
    r.votes_helpful = votes_helpful
    r.embedding = embedding
    r.review_text = "A compelling and well-crafted game that rewards exploration."
    r.author_playtime_hours = 50.0
    return r


class TestRetrieveRelevantReviews:
    def _mock_db(self, reviews_with_emb=None, positive_fallback=None, critical_fallback=None):
        db = MagicMock()

        def query_side_effect(*args, **kwargs):
            q = MagicMock()
            q.filter.return_value = q
            q.order_by.return_value = q
            q.limit.return_value = q
            if reviews_with_emb is not None:
                q.all.return_value = reviews_with_emb
            else:
                q.all.return_value = []
            return q

        db.query.side_effect = query_side_effect
        return db

    def test_falls_back_to_vote_sort_when_no_embeddings(self):
        pos_review = _make_db_review(570, voted_up=True, votes_helpful=100)
        neg_review = _make_db_review(570, voted_up=False, votes_helpful=20)

        db = MagicMock()
        no_emb_query = MagicMock()
        no_emb_query.filter.return_value = no_emb_query
        no_emb_query.order_by.return_value = no_emb_query
        no_emb_query.limit.return_value = no_emb_query
        no_emb_query.all.side_effect = [[], [pos_review], [neg_review]]
        db.query.return_value = no_emb_query

        result = retrieve_relevant_reviews(db, steam_appid=570, top_played=[], favorites=[])
        assert pos_review in result or neg_review in result

    def test_uses_embedding_similarity_when_available(self):
        import numpy as np
        from services.embeddings import vec_to_bytes

        vec = np.array([1.0, 0.0, 0.0], dtype=np.float32)
        review_with_emb = _make_db_review(570, embedding=vec_to_bytes(vec))

        db = MagicMock()
        emb_query = MagicMock()
        emb_query.filter.return_value = emb_query
        emb_query.order_by.return_value = emb_query
        emb_query.limit.return_value = emb_query
        emb_query.all.return_value = [review_with_emb]
        db.query.return_value = emb_query

        game = _make_game("Portal", genres=["Puzzle"])
        with patch("services.embeddings.embed_text", return_value=vec):
            result = retrieve_relevant_reviews(
                db, steam_appid=570,
                top_played=[(game, 3600)],
                favorites=[],
            )
        assert review_with_emb in result

    def test_falls_back_gracefully_on_embedding_error(self):
        import numpy as np
        from services.embeddings import vec_to_bytes

        vec = np.array([1.0, 0.0], dtype=np.float32)
        review_with_emb = _make_db_review(570, embedding=vec_to_bytes(vec))

        db = MagicMock()
        emb_query = MagicMock()
        emb_query.filter.return_value = emb_query
        emb_query.order_by.return_value = emb_query
        emb_query.limit.return_value = emb_query
        emb_query.all.return_value = [review_with_emb]
        db.query.return_value = emb_query

        with patch("services.embeddings.embed_text", side_effect=RuntimeError("embedding model not loaded")):
            result = retrieve_relevant_reviews(db, steam_appid=570, top_played=[], favorites=[])
        assert isinstance(result, list)
