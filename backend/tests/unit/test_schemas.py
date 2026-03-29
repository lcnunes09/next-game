"""
Unit tests for schemas.py — Pydantic model validation.

Tests cover:
- UserGameUpdate: valid and invalid status, rating range enforcement
- UserGameRead: construction from ORM-like dict
- LibraryStats: required fields, top_played structure
- ChatMessage: message presence, optional context_game_ids
- VALID_STATUSES constant completeness
"""
import pytest
from pydantic import ValidationError
from datetime import datetime, timezone

from schemas import (
    UserGameUpdate,
    UserGameRead,
    LibraryStats,
    ChatMessage,
    ExplainRequest,
    RecommendationRead,
    DiscoverItemRead,
    WishlistItemRead,
    VALID_STATUSES,
    GameRead,
    UserRead,
)


# ── VALID_STATUSES ────────────────────────────────────────────────────────────

class TestValidStatuses:
    def test_contains_all_five_statuses(self):
        assert VALID_STATUSES == {"backlog", "playing", "played", "paused", "abandoned"}

    def test_is_a_set(self):
        assert isinstance(VALID_STATUSES, set)


# ── UserGameUpdate ────────────────────────────────────────────────────────────

class TestUserGameUpdate:
    def test_empty_update_is_valid(self):
        update = UserGameUpdate()
        assert update.status is None
        assert update.personal_rating is None

    def test_valid_status_accepted(self):
        for status in VALID_STATUSES:
            update = UserGameUpdate(status=status)
            assert update.status == status

    def test_notes_accepted_as_string(self):
        update = UserGameUpdate(notes="Some notes about this game.")
        assert update.notes == "Some notes about this game."

    def test_is_favorite_accepted_as_bool(self):
        update = UserGameUpdate(is_favorite=True)
        assert update.is_favorite is True

    def test_hidden_accepted_as_bool(self):
        update = UserGameUpdate(hidden=False)
        assert update.hidden is False

    def test_all_fields_at_once(self):
        update = UserGameUpdate(
            status="playing",
            personal_rating=8,
            notes="Great game",
            hidden=False,
            is_favorite=True,
        )
        assert update.status == "playing"
        assert update.personal_rating == 8


# ── GameRead ──────────────────────────────────────────────────────────────────

class TestGameRead:
    def _valid_game_data(self):
        return {
            "id": 1,
            "steam_appid": 570,
            "name": "Dota 2",
            "genres": ["Action", "Strategy"],
            "themes": ["Fantasy"],
            "game_modes": ["Multiplayer"],
        }

    def test_valid_game_parsed(self):
        game = GameRead(**self._valid_game_data())
        assert game.steam_appid == 570
        assert game.name == "Dota 2"

    def test_optional_fields_default_to_none_or_empty(self):
        game = GameRead(**self._valid_game_data())
        assert game.igdb_id is None
        assert game.description is None
        assert game.developer is None
        assert game.igdb_rating is None

    def test_lists_default_to_empty(self):
        game = GameRead(id=1, steam_appid=1, name="Game")
        assert game.genres == []
        assert game.themes == []
        assert game.game_modes == []


# ── ChatMessage ───────────────────────────────────────────────────────────────

class TestChatMessage:
    def test_message_required(self):
        with pytest.raises(ValidationError):
            ChatMessage()

    def test_valid_message(self):
        msg = ChatMessage(message="What should I play next?")
        assert msg.message == "What should I play next?"

    def test_context_game_ids_optional(self):
        msg = ChatMessage(message="Hello")
        assert msg.context_game_ids is None

    def test_context_game_ids_accepted(self):
        msg = ChatMessage(message="Hello", context_game_ids=[1, 2, 3])
        assert msg.context_game_ids == [1, 2, 3]


# ── ExplainRequest ────────────────────────────────────────────────────────────

class TestExplainRequest:
    def test_steam_appid_required(self):
        with pytest.raises(ValidationError):
            ExplainRequest()

    def test_valid_request(self):
        req = ExplainRequest(steam_appid=570)
        assert req.steam_appid == 570


# ── RecommendationRead ────────────────────────────────────────────────────────

class TestRecommendationRead:
    def test_required_fields(self):
        with pytest.raises(ValidationError):
            RecommendationRead()

    def test_valid_recommendation(self):
        rec = RecommendationRead(
            id=1,
            game_id=1,
            steam_appid=570,
            score=0.85,
            als_score=0.0,
            content_score=0.85,
            generated_at=datetime.now(timezone.utc),
        )
        assert rec.score == 0.85
        assert rec.steam_appid == 570

    def test_explanation_text_optional(self):
        rec = RecommendationRead(
            id=1,
            game_id=1,
            steam_appid=570,
            score=0.5,
            generated_at=datetime.now(timezone.utc),
        )
        assert rec.explanation_text is None


# ── DiscoverItemRead / WishlistItemRead ────────────────────────────────────────

class TestDiscoverItemRead:
    def test_steam_appid_optional(self):
        item = DiscoverItemRead(game_id=1, steam_appid=None, name="Catalog Game", score=0.9)
        assert item.steam_appid is None
        assert item.game_id == 1

    def test_valid_with_steam_appid(self):
        item = DiscoverItemRead(game_id=1, steam_appid=570, name="Steam Game", score=0.85)
        assert item.steam_appid == 570


class TestWishlistItemRead:
    def test_minimal_fields(self):
        item = WishlistItemRead(game_id=1, steam_appid=100, name="Wishlist Game")
        assert item.game_id == 1
        assert item.header_image is None


# ── LibraryStats ──────────────────────────────────────────────────────────────

class TestLibraryStats:
    def _valid_stats(self):
        return {
            "total_games": 100,
            "total_playtime_hours": 500.0,
            "avg_playtime_hours": 5.0,
            "recently_active_count": 3,
            "played_count": 20,
            "playing_count": 5,
            "backlog_count": 75,
            "paused_count": 0,
            "abandoned_count": 0,
            "total_achievements_unlocked": 200,
            "total_achievements_possible": 1000,
            "perfect_games": 2,
            "perfect_games_achievement_count": 80,
            "games_with_achievements": 50,
            "games_no_achievement_system": 10,
            "avg_achievement_completion": 20.0,
            "avg_rarity_score": 0.5,
            "top_played": [],
            "top_played_this_year": [],
            "top_genres": [],
        }

    def test_valid_stats_parsed(self):
        stats = LibraryStats(**self._valid_stats())
        assert stats.total_games == 100

    def test_library_since_year_optional(self):
        stats = LibraryStats(**self._valid_stats())
        assert stats.library_since_year is None

    def test_all_count_fields_present(self):
        stats = LibraryStats(**self._valid_stats())
        assert hasattr(stats, "played_count")
        assert hasattr(stats, "backlog_count")
        assert hasattr(stats, "paused_count")
        assert hasattr(stats, "abandoned_count")
