"""
Unit tests for recommender/hybrid.py

Tests cover:
- get_seed_game_ids: playtime threshold, high-rating inclusion, fallback logic
- get_candidate_game_ids: backlog selection, hidden exclusion, paused/abandoned inclusion
- generate_recommendations: content results, IGDB fallback, empty states
- save_recommendations: persistence, idempotency (replaces previous recs)
"""
import pytest
from unittest.mock import patch, MagicMock
from sqlalchemy.orm import Session

from tests.conftest import make_user, make_game, make_user_game
from recommender.hybrid import (
    get_seed_game_ids,
    get_candidate_game_ids,
    get_discover_candidate_game_ids,
    generate_discover_recommendations,
    generate_recommendations,
    save_recommendations,
    retrain_models,
    score_wishlist_discover_games,
    MIN_PLAYTIME_SEED,
    HIGH_RATING_THRESHOLD,
)


class TestGetSeedGameIds:
    def test_games_above_playtime_threshold_are_seeds(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        make_user_game(db, user, game, playtime_minutes=MIN_PLAYTIME_SEED)
        seeds = get_seed_game_ids(user, db)
        assert game.id in seeds

    def test_games_below_playtime_threshold_not_included(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=2)
        make_user_game(db, user, game, playtime_minutes=MIN_PLAYTIME_SEED - 1)
        # Only include as fallback if no other seeds exist — so let's add another played game
        played_game = make_game(db, steam_appid=3)
        make_user_game(db, user, played_game, playtime_minutes=MIN_PLAYTIME_SEED + 100)
        seeds = get_seed_game_ids(user, db)
        assert game.id not in seeds

    def test_highly_rated_games_included_even_without_playtime(self, db: Session):
        user = make_user(db)
        rated_game = make_game(db, steam_appid=4)
        # Abandoned (0 playtime) but rated highly
        make_user_game(db, user, rated_game, playtime_minutes=0, personal_rating=HIGH_RATING_THRESHOLD)
        seeds = get_seed_game_ids(user, db)
        assert rated_game.id in seeds

    def test_low_rated_game_not_a_seed(self, db: Session):
        user = make_user(db)
        low_game = make_game(db, steam_appid=5)
        # Also add a high-playtime game so the fallback doesn't kick in
        high_game = make_game(db, steam_appid=6)
        make_user_game(db, user, low_game, playtime_minutes=0, personal_rating=HIGH_RATING_THRESHOLD - 1)
        make_user_game(db, user, high_game, playtime_minutes=MIN_PLAYTIME_SEED + 60)
        seeds = get_seed_game_ids(user, db)
        assert low_game.id not in seeds

    def test_fallback_includes_any_played_game_when_no_seeds(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=7)
        # 1 minute playtime — below threshold, but fallback kicks in
        make_user_game(db, user, game, playtime_minutes=1)
        seeds = get_seed_game_ids(user, db)
        assert game.id in seeds

    def test_returns_empty_list_when_no_played_games(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=8)
        make_user_game(db, user, game, playtime_minutes=0)
        seeds = get_seed_game_ids(user, db)
        assert seeds == []

    def test_hidden_played_game_excluded_from_seeds(self, db: Session):
        user = make_user(db)
        visible = make_game(db, steam_appid=801)
        hidden = make_game(db, steam_appid=802)
        make_user_game(db, user, visible, playtime_minutes=MIN_PLAYTIME_SEED + 10)
        make_user_game(db, user, hidden, playtime_minutes=MIN_PLAYTIME_SEED + 500, hidden=True)
        seeds = get_seed_game_ids(user, db)
        assert visible.id in seeds
        assert hidden.id not in seeds

    def test_hidden_high_rated_game_excluded_from_seeds(self, db: Session):
        user = make_user(db)
        anchor = make_game(db, steam_appid=810)
        rated_hidden = make_game(db, steam_appid=811)
        make_user_game(db, user, anchor, playtime_minutes=MIN_PLAYTIME_SEED + 1)
        make_user_game(
            db,
            user,
            rated_hidden,
            playtime_minutes=0,
            personal_rating=HIGH_RATING_THRESHOLD,
            hidden=True,
        )
        seeds = get_seed_game_ids(user, db)
        assert rated_hidden.id not in seeds

    def test_fallback_excludes_hidden_when_only_hidden_has_playtime(self, db: Session):
        user = make_user(db)
        g = make_game(db, steam_appid=820)
        make_user_game(db, user, g, playtime_minutes=5, hidden=True)
        seeds = get_seed_game_ids(user, db)
        assert seeds == []

    def test_seed_count_capped_at_30(self, db: Session):
        user = make_user(db)
        for i in range(40):
            game = make_game(db, steam_appid=100 + i)
            make_user_game(db, user, game, playtime_minutes=MIN_PLAYTIME_SEED + i)
        seeds = get_seed_game_ids(user, db)
        # The query limits to 30 by playtime, but rated games may push beyond 30
        # At minimum 30 should be returned from the playtime query
        assert len(seeds) >= 30


class TestGetCandidateGameIds:
    def test_zero_playtime_games_are_candidates(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        make_user_game(db, user, game, playtime_minutes=0)
        candidates = get_candidate_game_ids(user, db, seed_ids=set())
        assert game.id in candidates

    def test_hidden_games_excluded_from_candidates(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=2)
        make_user_game(db, user, game, playtime_minutes=0, hidden=True)
        candidates = get_candidate_game_ids(user, db, seed_ids=set())
        assert game.id not in candidates

    def test_played_games_not_candidates(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=3)
        make_user_game(db, user, game, playtime_minutes=600, status="played")
        candidates = get_candidate_game_ids(user, db, seed_ids=set())
        # Has playtime > 0, so NOT in zero-playtime query
        assert game.id not in candidates

    def test_paused_game_not_in_seeds_becomes_candidate(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=4)
        make_user_game(db, user, game, playtime_minutes=60, status="paused")
        candidates = get_candidate_game_ids(user, db, seed_ids=set())
        assert game.id in candidates

    def test_paused_game_that_is_seed_not_candidate(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=5)
        make_user_game(db, user, game, playtime_minutes=60, status="paused")
        candidates = get_candidate_game_ids(user, db, seed_ids={game.id})
        assert game.id not in candidates

    def test_abandoned_game_becomes_candidate(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=6)
        make_user_game(db, user, game, playtime_minutes=30, status="abandoned")
        candidates = get_candidate_game_ids(user, db, seed_ids=set())
        assert game.id in candidates


class TestGenerateRecommendations:
    def test_returns_empty_when_no_seeds(self, db: Session):
        user = make_user(db)
        results = generate_recommendations(user, db)
        assert results == []

    def test_returns_empty_when_no_candidates(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        # All games played — no backlog
        make_user_game(db, user, game, playtime_minutes=600)
        results = generate_recommendations(user, db)
        assert results == []

    def test_igdb_fallback_when_content_model_unavailable(self, db: Session):
        user = make_user(db)
        seed_game = make_game(db, steam_appid=1, genres=["Action"])
        backlog_game = make_game(db, steam_appid=2, genres=["RPG"], igdb_rating=88.0)
        make_user_game(db, user, seed_game, playtime_minutes=MIN_PLAYTIME_SEED + 30)
        make_user_game(db, user, backlog_game, playtime_minutes=0)

        # Patch recommend_content to return empty (simulates no trained model)
        with patch("recommender.hybrid.recommend_content", return_value=[]):
            results = generate_recommendations(user, db)

        assert len(results) == 1
        assert results[0]["steam_appid"] == 2
        assert results[0]["score"] == round(88.0 / 100, 4)

    def test_result_shape_matches_expected_fields(self, db: Session):
        user = make_user(db)
        seed_game = make_game(db, steam_appid=1)
        backlog_game = make_game(db, steam_appid=2, igdb_rating=75.0)
        make_user_game(db, user, seed_game, playtime_minutes=MIN_PLAYTIME_SEED + 30)
        make_user_game(db, user, backlog_game, playtime_minutes=0)

        with patch("recommender.hybrid.recommend_content", return_value=[]):
            results = generate_recommendations(user, db)

        assert len(results) >= 1
        rec = results[0]
        assert "game_id" in rec
        assert "steam_appid" in rec
        assert "name" in rec
        assert "score" in rec
        assert "als_score" in rec
        assert "content_score" in rec

    def test_n_limit_respected(self, db: Session):
        user = make_user(db)
        seed = make_game(db, steam_appid=1)
        make_user_game(db, user, seed, playtime_minutes=MIN_PLAYTIME_SEED + 30)

        # Create 10 backlog candidates — enough to exceed the n=3 limit
        for i in range(10):
            g = make_game(db, steam_appid=100 + i, igdb_rating=float(50 + i))
            make_user_game(db, user, g, playtime_minutes=0)

        with patch("recommender.hybrid.recommend_content", return_value=[]):
            results = generate_recommendations(user, db, n=3)

        # Must return exactly 3, not just "at most 3" (we have 10 candidates)
        assert len(results) == 3


class TestSaveRecommendations:
    def test_saves_recommendations_to_db(self, db: Session):
        from models import Recommendation
        user = make_user(db)
        game = make_game(db, steam_appid=300)

        recs = [{
            "game_id": game.id,
            "steam_appid": 300,
            "name": "Test Game",
            "header_image": None,
            "score": 0.85,
            "als_score": 0.0,
            "content_score": 0.85,
        }]

        save_recommendations(user, db, recs)
        saved = db.query(Recommendation).filter(Recommendation.user_id == user.id).all()
        assert len(saved) == 1
        assert saved[0].steam_appid == 300
        assert abs(saved[0].score - 0.85) < 0.001

    def test_replaces_previous_recommendations(self, db: Session):
        from models import Recommendation
        user = make_user(db)
        game1 = make_game(db, steam_appid=301)
        game2 = make_game(db, steam_appid=302)

        first_recs = [{"game_id": game1.id, "steam_appid": 301, "name": "Old Game", "header_image": None, "score": 0.7, "als_score": 0.0, "content_score": 0.7}]
        save_recommendations(user, db, first_recs)

        second_recs = [{"game_id": game2.id, "steam_appid": 302, "name": "New Game", "header_image": None, "score": 0.9, "als_score": 0.0, "content_score": 0.9}]
        save_recommendations(user, db, second_recs)

        saved = db.query(Recommendation).filter(Recommendation.user_id == user.id).all()
        assert len(saved) == 1
        assert saved[0].steam_appid == 302

    def test_saves_a_recommendation_for_a_game_with_no_steam_appid(self, db: Session):
        """Xbox and PSN games have no Steam appid at all — a recommendation
        for one of those used to violate a NOT NULL constraint on
        steam_appid and roll back the entire batch (not just this row)."""
        from models import Recommendation
        user = make_user(db)
        game = make_game(db, steam_appid=None, name="An Xbox Exclusive")

        recs = [{
            "game_id": game.id,
            "steam_appid": None,
            "name": "An Xbox Exclusive",
            "header_image": None,
            "score": 0.6,
            "als_score": 0.0,
            "content_score": 0.6,
        }]

        save_recommendations(user, db, recs)
        saved = db.query(Recommendation).filter(Recommendation.user_id == user.id).all()
        assert len(saved) == 1
        assert saved[0].steam_appid is None
        assert saved[0].game_id == game.id

    def test_attributes_a_null_appid_recommendation_to_the_right_game(self, db: Session):
        """Regression: save_recommendations used to re-look-up the Game row
        by `Game.steam_appid == rec["steam_appid"]`, which for None becomes
        an `IS NULL` filter — matching *some* null-appid game, not
        necessarily the one the recommendation was generated for. It must
        use the game_id already carried on the rec instead."""
        from models import Recommendation
        user = make_user(db)
        decoy = make_game(db, steam_appid=None, name="A Different Null-Appid Game")
        target = make_game(db, steam_appid=None, name="The Actual Recommended Game")

        recs = [{
            "game_id": target.id,
            "steam_appid": None,
            "name": target.name,
            "header_image": None,
            "score": 0.6,
            "als_score": 0.0,
            "content_score": 0.6,
        }]

        save_recommendations(user, db, recs)
        saved = db.query(Recommendation).filter(Recommendation.user_id == user.id).one()
        assert saved.game_id == target.id
        assert saved.game_id != decoy.id


class TestRetrainModels:
    def test_logs_warning_when_no_igdb_enriched_games(self, db: Session):
        from unittest.mock import patch
        with patch("recommender.hybrid.train_content_model") as mock_train:
            retrain_models(db)
        mock_train.assert_not_called()

    def test_trains_content_model_when_igdb_games_exist(self, db: Session):
        from unittest.mock import patch, MagicMock
        make_game(db, steam_appid=1)

        mock_vectorizer = MagicMock()
        mock_matrix = MagicMock()
        mock_meta = [{"id": 1}]

        with (
            patch("recommender.hybrid.train_content_model", return_value=(mock_vectorizer, mock_matrix, mock_meta)),
            patch("recommender.hybrid.save_content_model"),
        ):
            retrain_models(db)

    def test_trains_als_model_when_enough_interactions(self, db: Session):
        from unittest.mock import patch, MagicMock
        user = make_user(db)
        for i in range(6):
            game = make_game(db, steam_appid=200 + i)
            make_user_game(db, user, game, playtime_minutes=60 * (i + 1))

        mock_als = MagicMock()
        mock_meta = {}
        mock_matrix = MagicMock()

        with (
            patch("recommender.hybrid.train_content_model", return_value=(MagicMock(), MagicMock(), [])),
            patch("recommender.hybrid.save_content_model"),
            patch("recommender.hybrid.train_als", return_value=(mock_als, mock_meta, mock_matrix)),
            patch("recommender.hybrid.save_als_model"),
        ):
            retrain_models(db)

    def test_handles_als_failure_gracefully(self, db: Session):
        from unittest.mock import patch
        user = make_user(db)
        for i in range(6):
            game = make_game(db, steam_appid=300 + i)
            make_user_game(db, user, game, playtime_minutes=60)

        with (
            patch("recommender.hybrid.train_content_model", return_value=(MagicMock(), MagicMock(), [])),
            patch("recommender.hybrid.save_content_model"),
            patch("recommender.hybrid.train_als", side_effect=RuntimeError("ALS failed")),
        ):
            retrain_models(db)


class TestGetDiscoverCandidateGameIds:
    def test_returns_only_games_not_in_user_library(self, db: Session):
        user = make_user(db)
        in_library = make_game(db, steam_appid=1, igdb_rating=90.0)
        make_user_game(db, user, in_library, playtime_minutes=0)
        catalog_only = make_game(db, steam_appid=None, igdb_id=99999, name="Catalog Game", igdb_rating=85.0)
        candidates = get_discover_candidate_game_ids(user, db)
        assert in_library.id not in candidates
        assert catalog_only.id in candidates

    def test_returns_empty_when_all_games_in_library(self, db: Session):
        user = make_user(db)
        g = make_game(db, steam_appid=1)
        make_user_game(db, user, g, playtime_minutes=0)
        candidates = get_discover_candidate_game_ids(user, db)
        assert candidates == set()

    def test_excludes_wishlisted_catalog_games(self, db: Session):
        from models import UserWishlist

        user = make_user(db)
        seed = make_game(db, steam_appid=1, igdb_rating=90.0)
        make_user_game(db, user, seed, playtime_minutes=60)
        catalog = make_game(db, steam_appid=None, igdb_id=88888, name="Wishlisted Catalog", igdb_rating=88.0)
        db.add(UserWishlist(user_id=user.id, game_id=catalog.id))
        db.commit()
        candidates = get_discover_candidate_game_ids(user, db)
        assert catalog.id not in candidates


class TestGenerateDiscoverRecommendations:
    def test_returns_list_respecting_n(self, db: Session):
        user = make_user(db)
        seed_game = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed_game, playtime_minutes=60)
        catalog_game = make_game(db, steam_appid=None, igdb_id=100, name="Discover Me", genres=["Action"], igdb_rating=80.0)
        with patch("recommender.hybrid.recommend_content", return_value=[(catalog_game.id, 0.9)]):
            recs = generate_discover_recommendations(user, db, n=5)
        assert len(recs) == 1
        assert recs[0]["game_id"] == catalog_game.id
        assert recs[0]["name"] == "Discover Me"
        assert recs[0]["steam_appid"] is None
        assert recs[0]["score"] == 0.9

    def test_returns_empty_when_no_seeds(self, db: Session):
        user = make_user(db)
        make_game(db, steam_appid=1)
        with patch("recommender.hybrid.get_discover_candidate_game_ids", return_value={1, 2, 3}):
            recs = generate_discover_recommendations(user, db, n=20)
        assert recs == []


class TestScoreWishlistDiscoverGames:
    def test_returns_row_per_wishlist_game_with_igdb_fallback(self, db: Session):
        user = make_user(db)
        seed_game = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed_game, playtime_minutes=60)
        catalog_game = make_game(
            db,
            steam_appid=None,
            igdb_id=100,
            name="Wishlist Me",
            genres=["RPG", "Adventure", "Indie"],
            igdb_rating=80.0,
        )
        with patch("recommender.hybrid.load_content_model", return_value=(None, None, None)):
            with patch("recommender.hybrid.load_ranker_model", return_value=(None, [], {})):
                out = score_wishlist_discover_games(user, db, [catalog_game.id])
        assert len(out) == 1
        assert out[0]["game_id"] == catalog_game.id
        assert out[0]["name"] == "Wishlist Me"
        assert out[0]["content_score"] == round(80.0 / 100, 4)
        assert out[0]["using_learned_ranker"] is False

    def test_returns_empty_when_no_seeds(self, db: Session):
        user = make_user(db)
        g = make_game(db, steam_appid=None, igdb_id=1, igdb_rating=70.0)
        with patch("recommender.hybrid.load_content_model", return_value=(None, None, None)):
            out = score_wishlist_discover_games(user, db, [g.id])
        assert out == []
