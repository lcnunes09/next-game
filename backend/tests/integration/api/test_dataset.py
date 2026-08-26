"""
Integration tests for dataset management API (api/dataset.py).

Tests all endpoints:
- POST /{steam_id}/pull-library
- POST /{steam_id}/cancel-pull
- GET /{steam_id}/pull-status
- POST /expand
- GET /expand-status
- GET /stats
- GET /search
- GET /export
- POST /embed
- GET /embed-status
- GET /model-status
- POST /enrich-hltb
- GET /hltb-enrichment-status
"""
import os
import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session
from unittest.mock import AsyncMock, patch, MagicMock
from datetime import datetime, timezone

from fastapi import BackgroundTasks
from models import User, Game, UserGame, GameReview

from tests.conftest import UNKNOWN_STEAM_ID


@pytest.mark.asyncio
class TestPullLibraryReviews:
    async def test_returns_error_when_user_not_found(self, client: AsyncClient):
        """
        A signed session always resolves to an account.

        Identity comes from the session, so "unknown user" cannot happen the way it
        did when the caller put an arbitrary id in the URL: first contact creates
        the account.
        """
        response = await client.post(f"/api/dataset/pull-library")
        assert response.status_code == 200
        # No library to pull from yet, but the account itself is valid.
        assert "error" not in response.json()

    async def test_returns_already_running_when_job_in_progress(self, client: AsyncClient, db: Session):
        from tests.conftest import make_user, make_game, make_user_game
        from api.dataset import _pull_jobs
        
        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Dota 2")
        make_user_game(db, user, game)
        
        # Simulate job already running
        _pull_jobs["76561198000000001"] = {"status": "running", "total": 10, "done": 5}
        
        response = await client.post("/api/dataset/pull-library")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "already_running"
        assert data["total"] == 10
        assert data["done"] == 5
        
        # Cleanup
        _pull_jobs.clear()

    async def test_returns_nothing_new_when_all_games_covered(self, client: AsyncClient, db: Session):
        from tests.conftest import make_user, make_game, make_user_game
        
        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Dota 2")
        make_user_game(db, user, game)
        
        # Add review for the game (so it's already covered)
        db.add(GameReview(
            steam_appid=570,
            game_name="Dota 2",
            review_id="12345",
            review_text="Great game!",
            voted_up=True,
            votes_helpful=10,
            author_playtime_hours=100,
            source="library",
            fetched_at=datetime.now(timezone.utc),
        ))
        db.commit()
        
        response = await client.post("/api/dataset/pull-library")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "nothing_new"
        assert data["total"] == 0
        assert data["skipped"] == 1

    async def test_starts_pull_job_for_uncovered_games(self, client: AsyncClient, db: Session):
        from tests.conftest import make_user, make_game, make_user_game
        from api.dataset import _pull_jobs
        
        user = make_user(db)
        game1 = make_game(db, steam_appid=570, name="Dota 2")
        game2 = make_game(db, steam_appid=730, name="CS2")
        make_user_game(db, user, game1)
        make_user_game(db, user, game2)
        
        with patch("starlette.background.BackgroundTasks.add_task", lambda self, fn, *args, **kwargs: None):
            response = await client.post("/api/dataset/pull-library")
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "started"
        assert data["total"] == 2
        assert data["skipped"] == 0
        
        # Verify job was registered (patch prevents bg task from running)
        assert "76561198000000001" in _pull_jobs
        assert _pull_jobs["76561198000000001"]["status"] == "running"
        
        # Cleanup
        _pull_jobs.clear()

    async def test_force_flag_pulls_all_games_including_covered(self, client: AsyncClient, db: Session):
        from tests.conftest import make_user, make_game, make_user_game
        from api.dataset import _pull_jobs
        
        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Dota 2")
        make_user_game(db, user, game)
        
        # Add existing review
        db.add(GameReview(
            steam_appid=570,
            game_name="Dota 2",
            review_id="12345",
            review_text="Great game!",
            voted_up=True,
            votes_helpful=10,
            author_playtime_hours=100,
            source="library",
            fetched_at=datetime.now(timezone.utc),
        ))
        db.commit()
        
        response = await client.post("/api/dataset/pull-library?force=true")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "started"
        assert data["total"] == 1
        assert data["skipped"] == 0
        
        # Cleanup
        _pull_jobs.clear()


@pytest.mark.asyncio
class TestCancelPull:
    async def test_returns_not_running_when_no_job_exists(self, client: AsyncClient):
        response = await client.post("/api/dataset/cancel-pull")
        assert response.status_code == 200
        assert response.json()["status"] == "not_running"

    async def test_sets_cancel_flag_when_job_running(self, client: AsyncClient):
        from api.dataset import _pull_jobs
        
        _pull_jobs["76561198000000001"] = {"status": "running", "total": 10, "done": 5, "cancel": False}
        
        response = await client.post("/api/dataset/cancel-pull")
        assert response.status_code == 200
        assert response.json()["status"] == "cancelling"
        assert _pull_jobs["76561198000000001"]["cancel"] is True
        
        # Cleanup
        _pull_jobs.clear()


@pytest.mark.asyncio
class TestPullStatus:
    async def test_returns_idle_when_no_job_exists(self, client: AsyncClient):
        response = await client.get("/api/dataset/pull-status")
        assert response.status_code == 200
        assert response.json()["status"] == "idle"

    async def test_returns_job_status_when_exists(self, client: AsyncClient):
        from api.dataset import _pull_jobs
        
        _pull_jobs["76561198000000001"] = {
            "status": "running",
            "total": 10,
            "done": 5,
            "errors": 1,
            "skipped": 2,
        }
        
        response = await client.get("/api/dataset/pull-status")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "running"
        assert data["total"] == 10
        assert data["done"] == 5
        assert data["errors"] == 1
        
        # Cleanup
        _pull_jobs.clear()


@pytest.mark.asyncio
class TestExpandDataset:
    async def test_starts_expand_job(self, client: AsyncClient):
        from api.dataset import _expand_job

        # Prevent background task from running so job stays "running"
        with patch("starlette.background.BackgroundTasks.add_task", lambda self, fn, *args, **kwargs: None):
            response = await client.post("/api/dataset/expand?limit=50")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "started"
        assert data["limit"] == 50
        
        # Verify job was registered
        assert _expand_job["status"] == "running"
        assert _expand_job["total"] == 50
        
        # Cleanup
        _expand_job.update({"status": "idle"})

    async def test_returns_already_running_when_job_in_progress(self, client: AsyncClient):
        from api.dataset import _expand_job
        
        _expand_job.update({"status": "running", "total": 100, "done": 50})
        
        response = await client.post("/api/dataset/expand")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "already_running"
        assert data["total"] == 100
        
        # Cleanup
        _expand_job.update({"status": "idle"})

    async def test_respects_limit_parameter(self, client: AsyncClient):
        from api.dataset import _expand_job

        # Do not run real _expand_bg (would fan out to hundreds of Steam fetches).
        with patch("starlette.background.BackgroundTasks.add_task", lambda self, fn, *args, **kwargs: None):
            response = await client.post("/api/dataset/expand?limit=200")
        assert response.status_code == 200
        data = response.json()
        assert data["limit"] == 200

        _expand_job.update({"status": "idle"})

    async def test_rejects_limit_above_500(self, client: AsyncClient):
        response = await client.post("/api/dataset/expand?limit=600")
        assert response.status_code == 422  # Validation error


@pytest.mark.asyncio
class TestExpandStatus:
    async def test_returns_idle_by_default(self, client: AsyncClient):
        from api.dataset import _expand_job
        _expand_job.update({"status": "idle"})
        
        response = await client.get("/api/dataset/expand-status")
        assert response.status_code == 200
        assert response.json()["status"] == "idle"

    async def test_returns_current_job_status(self, client: AsyncClient):
        from api.dataset import _expand_job
        _expand_job.update({"status": "running", "total": 100, "done": 75, "errors": 5})
        
        response = await client.get("/api/dataset/expand-status")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "running"
        assert data["done"] == 75
        
        # Cleanup
        _expand_job.update({"status": "idle"})


@pytest.mark.asyncio
class TestDatasetStats:
    async def test_returns_zero_stats_for_empty_database(self, client: AsyncClient, db: Session):
        response = await client.get("/api/dataset/stats")
        assert response.status_code == 200
        data = response.json()
        assert data["total_reviews"] == 0
        assert data["library_reviews"] == 0
        assert data["expanded_reviews"] == 0
        assert data["games_covered"] == 0
        assert data["training_pairs"] == 0
        assert data["positive_reviews"] == 0
        assert data["negative_reviews"] == 0

    async def test_returns_correct_stats_with_reviews(self, client: AsyncClient, db: Session):
        from tests.conftest import make_user, make_game, make_user_game
        
        user = make_user(db)
        game1 = make_game(db, steam_appid=570, name="Dota 2")
        game2 = make_game(db, steam_appid=730, name="CS2")
        make_user_game(db, user, game1)
        make_user_game(db, user, game2)
        
        # Add library reviews
        db.add(GameReview(
            steam_appid=570,
            game_name="Dota 2",
            review_id="lib1",
            review_text="Great game!",
            voted_up=True,
            votes_helpful=10,
            author_playtime_hours=100,
            source="library",
            fetched_at=datetime.now(timezone.utc),
            training_input="Input 1",
            training_output="Output 1",
        ))
        
        # Add expanded review
        db.add(GameReview(
            steam_appid=730,
            game_name="CS2",
            review_id="exp1",
            review_text="Not my style",
            voted_up=False,
            votes_helpful=5,
            author_playtime_hours=20,
            source="expanded",
            fetched_at=datetime.now(timezone.utc),
            training_input="Input 2",
            training_output="Output 2",
        ))
        db.commit()
        
        response = await client.get("/api/dataset/stats")
        assert response.status_code == 200
        data = response.json()
        assert data["total_reviews"] == 2
        assert data["library_reviews"] == 1
        assert data["expanded_reviews"] == 1
        assert data["games_covered"] == 2
        assert data["training_pairs"] == 2
        assert data["positive_reviews"] == 1
        assert data["negative_reviews"] == 1
        assert data["library_games"] == 2
        assert data["library_covered"] == 1

    async def test_includes_hltb_enrichment_stats(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game
        
        # Game with HLTB data
        make_game(db, steam_appid=570, name="Dota 2", hltb_enriched_at=datetime.now(timezone.utc), hltb_main=120)
        
        # Game enriched but no data
        make_game(db, steam_appid=730, name="CS2", hltb_enriched_at=datetime.now(timezone.utc), hltb_main=None)
        
        # Game not enriched
        make_game(db, steam_appid=440, name="TF2", hltb_enriched_at=None)
        
        response = await client.get("/api/dataset/stats")
        assert response.status_code == 200
        data = response.json()
        assert data["total_catalog_games"] == 3
        assert data["hltb_enriched_games"] == 2
        assert data["hltb_with_data"] == 1


@pytest.mark.asyncio
class TestSearchGame:
    async def test_returns_empty_list_when_no_matches(self, client: AsyncClient):
        response = await client.get("/api/dataset/search?q=NonexistentGame")
        assert response.status_code == 200
        assert response.json() == []

    async def test_finds_games_by_partial_name_case_insensitive(self, client: AsyncClient, db: Session):
        db.add(GameReview(
            steam_appid=570,
            game_name="Dota 2",
            review_id="r1",
            review_text="Great!",
            voted_up=True,
            votes_helpful=10,
            author_playtime_hours=100,
            source="library",
            fetched_at=datetime.now(timezone.utc),
        ))
        db.add(GameReview(
            steam_appid=570,
            game_name="Dota 2",
            review_id="r2",
            review_text="Amazing!",
            voted_up=True,
            votes_helpful=5,
            author_playtime_hours=50,
            source="library",
            fetched_at=datetime.now(timezone.utc),
        ))
        db.commit()
        
        response = await client.get("/api/dataset/search?q=dota")
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 1
        assert data[0]["steam_appid"] == 570
        assert data[0]["game_name"] == "Dota 2"
        assert data[0]["review_count"] == 2
        assert data[0]["avg_playtime_hours"] == 75.0

    async def test_returns_top_10_results_ordered_by_review_count(self, client: AsyncClient, db: Session):
        # Add 15 games with varying review counts
        for i in range(15):
            for j in range(i + 1):  # Game i has i+1 reviews
                db.add(GameReview(
                    steam_appid=i,
                    game_name=f"Game {i}",
                    review_id=f"r{i}_{j}",
                    review_text="Review",
                    voted_up=True,
                    votes_helpful=1,
                    author_playtime_hours=10,
                    source="library",
                    fetched_at=datetime.now(timezone.utc),
                ))
        db.commit()
        
        response = await client.get("/api/dataset/search?q=game")
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 10
        # Should be ordered by review count descending
        assert data[0]["review_count"] >= data[-1]["review_count"]

    async def test_requires_query_parameter(self, client: AsyncClient):
        response = await client.get("/api/dataset/search")
        assert response.status_code == 422  # Validation error


@pytest.mark.asyncio
class TestExportTrainingData:
    async def test_exports_alpaca_format_by_default(self, client: AsyncClient, db: Session):
        db.add(GameReview(
            steam_appid=570,
            game_name="Dota 2",
            review_id="r1",
            review_text="Great game!",
            voted_up=True,
            votes_helpful=10,
            author_playtime_hours=100,
            source="library",
            fetched_at=datetime.now(timezone.utc),
            training_input="What do you think about Dota 2?",
            training_output="It's a great game with deep strategy.",
        ))
        db.commit()
        
        response = await client.get("/api/dataset/export")
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/x-ndjson"
        assert "attachment" in response.headers["content-disposition"]
        assert "nextgame_training_alpaca" in response.headers["content-disposition"]
        
        # Parse JSONL
        import json
        lines = response.text.strip().split("\n")
        assert len(lines) == 1
        row = json.loads(lines[0])
        assert "instruction" in row
        assert "input" in row
        assert "output" in row
        assert row["input"] == "What do you think about Dota 2?"
        assert row["output"] == "It's a great game with deep strategy."

    async def test_exports_sharegpt_format(self, client: AsyncClient, db: Session):
        db.add(GameReview(
            steam_appid=570,
            game_name="Dota 2",
            review_id="r1",
            review_text="Great game!",
            voted_up=True,
            votes_helpful=10,
            author_playtime_hours=100,
            source="library",
            fetched_at=datetime.now(timezone.utc),
            training_input="What do you think about Dota 2?",
            training_output="It's a great game with deep strategy.",
        ))
        db.commit()
        
        response = await client.get("/api/dataset/export?format=sharegpt")
        assert response.status_code == 200
        assert "nextgame_training_sharegpt" in response.headers["content-disposition"]
        
        import json
        lines = response.text.strip().split("\n")
        row = json.loads(lines[0])
        assert "conversations" in row
        assert len(row["conversations"]) == 2
        assert row["conversations"][0]["from"] == "human"
        assert row["conversations"][1]["from"] == "gpt"

    async def test_filters_by_source(self, client: AsyncClient, db: Session):
        db.add(GameReview(
            steam_appid=570,
            game_name="Dota 2",
            review_id="r1",
            review_text="Great!",
            voted_up=True,
            votes_helpful=10,
            author_playtime_hours=100,
            source="library",
            fetched_at=datetime.now(timezone.utc),
            training_input="Input 1",
            training_output="Output 1",
        ))
        db.add(GameReview(
            steam_appid=730,
            game_name="CS2",
            review_id="r2",
            review_text="Good!",
            voted_up=True,
            votes_helpful=5,
            author_playtime_hours=50,
            source="expanded",
            fetched_at=datetime.now(timezone.utc),
            training_input="Input 2",
            training_output="Output 2",
        ))
        db.commit()
        
        response = await client.get("/api/dataset/export?source=library")
        assert response.status_code == 200
        lines = response.text.strip().split("\n")
        assert len(lines) == 1

    async def test_only_exports_reviews_with_training_pairs(self, client: AsyncClient, db: Session):
        # Review with training data
        db.add(GameReview(
            steam_appid=570,
            game_name="Dota 2",
            review_id="r1",
            review_text="Great!",
            voted_up=True,
            votes_helpful=10,
            author_playtime_hours=100,
            source="library",
            fetched_at=datetime.now(timezone.utc),
            training_input="Input 1",
            training_output="Output 1",
        ))
        
        # Review without training data
        db.add(GameReview(
            steam_appid=730,
            game_name="CS2",
            review_id="r2",
            review_text="Good!",
            voted_up=True,
            votes_helpful=5,
            author_playtime_hours=50,
            source="library",
            fetched_at=datetime.now(timezone.utc),
            training_input=None,
            training_output=None,
        ))
        db.commit()
        
        response = await client.get("/api/dataset/export")
        assert response.status_code == 200
        lines = response.text.strip().split("\n")
        assert len(lines) == 1


@pytest.mark.asyncio
class TestEmbedReviews:
    async def test_starts_embed_job_when_pending_reviews_exist(self, client: AsyncClient, db: Session):
        from api.dataset import _embed_job

        # Add review without embedding
        db.add(GameReview(
            steam_appid=570,
            game_name="Dota 2",
            review_id="r1",
            review_text="Great game!",
            voted_up=True,
            votes_helpful=10,
            author_playtime_hours=100,
            source="library",
            fetched_at=datetime.now(timezone.utc),
            embedding=None,
        ))
        db.commit()

        with patch("starlette.background.BackgroundTasks.add_task", lambda self, fn, *args, **kwargs: None):
            response = await client.post("/api/dataset/embed")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "started"
        assert data["total"] == 1
        
        # Cleanup
        _embed_job.update({"status": "idle", "total": 0, "done": 0, "errors": 0})

    async def test_returns_nothing_new_when_all_embedded(self, client: AsyncClient, db: Session):
        # Add review with embedding
        db.add(GameReview(
            steam_appid=570,
            game_name="Dota 2",
            review_id="r1",
            review_text="Great game!",
            voted_up=True,
            votes_helpful=10,
            author_playtime_hours=100,
            source="library",
            fetched_at=datetime.now(timezone.utc),
            embedding=b"fake_embedding_bytes",
        ))
        db.commit()
        
        response = await client.post("/api/dataset/embed")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "nothing_new"
        assert data["total"] == 1
        assert data["done"] == 1

    async def test_returns_already_running_when_job_in_progress(self, client: AsyncClient):
        from api.dataset import _embed_job
        
        _embed_job.update({"status": "running", "total": 100, "done": 50})
        
        response = await client.post("/api/dataset/embed")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "already_running"
        
        # Cleanup
        _embed_job.update({"status": "idle", "total": 0, "done": 0, "errors": 0})


@pytest.mark.asyncio
class TestEmbedStatus:
    async def test_returns_idle_by_default(self, client: AsyncClient):
        from api.dataset import _embed_job
        _embed_job.update({"status": "idle", "total": 0, "done": 0, "errors": 0})
        
        response = await client.get("/api/dataset/embed-status")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "idle"

    async def test_returns_current_job_status(self, client: AsyncClient):
        from api.dataset import _embed_job
        _embed_job.update({"status": "running", "total": 100, "done": 75, "errors": 2})
        
        response = await client.get("/api/dataset/embed-status")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "running"
        assert data["total"] == 100
        assert data["done"] == 75
        assert data["errors"] == 2
        
        # Cleanup
        _embed_job.update({"status": "idle", "total": 0, "done": 0, "errors": 0})


@pytest.mark.asyncio
class TestModelStatus:
    async def test_returns_model_info_when_ollama_reachable(self, client: AsyncClient):
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "models": [
                {"model": "openhermes:latest", "size": 4000000000},
                {"model": "mistral:7b", "size": 7000000000},
            ]
        }
        mock_response.raise_for_status = MagicMock()
        
        mock_settings = MagicMock()
        mock_settings.ollama_model = "openhermes"
        mock_settings.ollama_base_url = os.environ.get("OLLAMA_BASE_URL", "http://test-ollama:11434")
        with patch("api.dataset.settings", mock_settings), patch("httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__.return_value.get = AsyncMock(return_value=mock_response)
            
            response = await client.get("/api/dataset/model-status")
            assert response.status_code == 200
            data = response.json()
            assert data["configured"] == "openhermes"
            assert data["downloaded"] is True
            assert data["status"] == "ready"
            assert "size_gb" in data

    async def test_returns_fallback_when_configured_model_not_downloaded(self, client: AsyncClient):
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "models": [
                {"model": "mistral:7b", "size": 7000000000},
            ]
        }
        mock_response.raise_for_status = MagicMock()
        
        mock_settings = MagicMock()
        mock_settings.ollama_model = "openhermes"
        mock_settings.ollama_base_url = os.environ.get("OLLAMA_BASE_URL", "http://test-ollama:11434")
        with patch("api.dataset.settings", mock_settings), patch("httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__.return_value.get = AsyncMock(return_value=mock_response)
            
            response = await client.get("/api/dataset/model-status")
            assert response.status_code == 200
            data = response.json()
            assert data["configured"] == "openhermes"
            assert data["active"] == "mistral:7b"
            assert data["downloaded"] is False
            assert data["status"] == "downloading"

    async def test_handles_ollama_timeout(self, client: AsyncClient):
        import httpx
        
        with patch("httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__.return_value.get = AsyncMock(
                side_effect=httpx.TimeoutException("Timeout")
            )
            
            response = await client.get("/api/dataset/model-status")
            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "timeout"
            assert "error" in data

    async def test_handles_ollama_unreachable(self, client: AsyncClient):
        with patch("httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__.return_value.get = AsyncMock(
                side_effect=Exception("Connection refused")
            )
            
            response = await client.get("/api/dataset/model-status")
            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "unreachable"
            assert "error" in data


@pytest.mark.asyncio
class TestHLTBEnrichment:
    async def test_triggers_hltb_enrichment_task(self, client: AsyncClient):
        mock_task = MagicMock()
        mock_task.delay = MagicMock()
        
        with patch("tasks.sync_tasks.enrich_hltb_task", mock_task):
            response = await client.post("/api/dataset/enrich-hltb?batch_size=50")
            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "queued"
            assert "batch size: 50" in data["message"]
            mock_task.delay.assert_called_once_with(batch_size=50)

    async def test_uses_default_batch_size(self, client: AsyncClient):
        mock_task = MagicMock()
        mock_task.delay = MagicMock()
        
        with patch("tasks.sync_tasks.enrich_hltb_task", mock_task):
            response = await client.post("/api/dataset/enrich-hltb")
            assert response.status_code == 200
            mock_task.delay.assert_called_once_with(batch_size=100)

    async def test_rejects_batch_size_above_500(self, client: AsyncClient):
        response = await client.post("/api/dataset/enrich-hltb?batch_size=600")
        assert response.status_code == 422

    async def test_returns_503_when_celery_unavailable(self, client: AsyncClient):
        mock_task = MagicMock()
        mock_task.delay.side_effect = Exception("Celery not running")
        with patch("tasks.sync_tasks.enrich_hltb_task", mock_task):
            response = await client.post("/api/dataset/enrich-hltb")
            assert response.status_code == 503
            assert "celery" in response.json()["detail"].lower()


@pytest.mark.asyncio
class TestCancelHltbEnrichment:
    async def test_sets_the_cancel_flag(self, client: AsyncClient):
        mock_redis = MagicMock()
        with patch("services.redis_client.safe_redis_from_url", return_value=mock_redis):
            response = await client.post("/api/dataset/cancel-hltb-enrichment")

        assert response.status_code == 200
        assert response.json()["status"] == "cancelling"
        mock_redis.set.assert_called_once_with("hltb_enrichment_cancel", "1", ex=3600)

    async def test_does_not_error_when_redis_is_unreachable(self, client: AsyncClient):
        with patch("services.redis_client.safe_redis_from_url", return_value=None):
            response = await client.post("/api/dataset/cancel-hltb-enrichment")

        assert response.status_code == 200


@pytest.mark.asyncio
class TestHLTBEnrichmentStatus:
    async def test_returns_idle_when_no_unenriched_games(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game
        
        # All games enriched
        make_game(db, steam_appid=570, hltb_enriched_at=datetime.now(timezone.utc))
        
        response = await client.get("/api/dataset/hltb-enrichment-status")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "complete"
        assert data["total_unenriched"] == 0

    async def test_returns_idle_with_count_when_unenriched_games_exist(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game
        
        # Unenriched games
        make_game(db, steam_appid=570, hltb_enriched_at=None)
        make_game(db, steam_appid=730, hltb_enriched_at=None)
        
        response = await client.get("/api/dataset/hltb-enrichment-status")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "idle"
        assert data["total_unenriched"] == 2
        assert "need HLTB enrichment" in data["message"]

    async def test_returns_running_status_from_redis(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game
        
        make_game(db, steam_appid=570, hltb_enriched_at=None)
        
        # Mock Redis to return active task progress
        mock_redis = MagicMock()
        mock_redis.get.return_value = b"25:50:task-id-123"
        
        with patch("services.redis_client.safe_redis_from_url", return_value=mock_redis):
            response = await client.get("/api/dataset/hltb-enrichment-status")
            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "running"
            assert data["done"] == 25
            assert data["total"] == 50
            assert data["task_id"] == "task-id-123"

    async def test_reports_when_blocked_by_the_shared_hltb_bucket(self, client: AsyncClient, db: Session):
        """
        Regression test for a real reported bug: the routine HLTB task and
        Recheck Unmatched's own HLTB phase draw from the identical
        rate-limited bucket. When Recheck holds it, this status must say
        so rather than silently sitting at "idle" with no explanation.
        """
        from tests.conftest import make_game

        make_game(db, steam_appid=570, hltb_enriched_at=None)

        mock_redis = MagicMock()
        mock_redis.get.side_effect = lambda key: (
            b"recheck_unmatched_task:abc123" if key == "hltb_bucket_active" else None
        )

        with patch("services.redis_client.safe_redis_from_url", return_value=mock_redis):
            response = await client.get("/api/dataset/hltb-enrichment-status")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "idle"
        assert "Recheck Unmatched" in data["message"]
        assert data["blocked_by"] == "recheck_unmatched_task:abc123"

    async def test_last_checked_at_is_null_when_nothing_has_ever_been_checked(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game

        make_game(db, steam_appid=570, hltb_enriched_at=None)

        response = await client.get("/api/dataset/hltb-enrichment-status")
        assert response.json()["last_checked_at"] is None

    async def test_last_checked_at_reflects_the_most_recent_check_from_any_source(self, client: AsyncClient, db: Session):
        """
        Regression test for a real user question: between runs there is
        nothing "in progress" to show (enrich_hltb_task only runs manually
        or once an hour) — this is the one signal proving background work
        actually happened, so it must reflect the MOST RECENT check across
        every game, not just the last-triggered task's own games.
        """
        from tests.conftest import make_game

        older = datetime(2026, 1, 1, tzinfo=timezone.utc)
        newer = datetime(2026, 1, 2, tzinfo=timezone.utc)
        make_game(db, steam_appid=570, name="Older", hltb_enriched_at=older)
        make_game(db, steam_appid=730, name="Newer", hltb_enriched_at=newer)
        make_game(db, steam_appid=999, name="Never checked", hltb_enriched_at=None)

        response = await client.get("/api/dataset/hltb-enrichment-status")
        data = response.json()
        assert data["last_checked_at"].startswith("2026-01-02")


@pytest.mark.asyncio
class TestRecheckUnmatched:
    async def test_triggers_recheck_task(self, client: AsyncClient):
        mock_task = MagicMock()
        mock_task.delay = MagicMock()

        with patch("tasks.sync_tasks.recheck_unmatched_task", mock_task):
            response = await client.post("/api/dataset/recheck-unmatched?batch_size=50")
            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "queued"
            mock_task.delay.assert_called_once_with(batch_size=50)

    async def test_returns_503_when_celery_unavailable(self, client: AsyncClient):
        mock_task = MagicMock()
        mock_task.delay.side_effect = Exception("Celery not running")
        with patch("tasks.sync_tasks.recheck_unmatched_task", mock_task):
            response = await client.post("/api/dataset/recheck-unmatched")
            assert response.status_code == 503

    async def test_does_not_queue_a_second_run_while_one_is_in_progress(self, client: AsyncClient):
        """
        Regression test for a real production case: two runs queued a
        couple seconds apart raced on the same Redis progress key — the
        second finished almost immediately (having lost the race for the
        shared HLTB bucket lock) and its cleanup deleted the key the FIRST,
        still-working run was actively updating, making the UI report
        "idle" with stale counts even though real work was still
        happening. Refusing to even queue a second run here is the cheap
        first line of defense; the task itself (RECHECK_UNMATCHED_LOCK_KEY)
        is the actual guard against the race.
        """
        mock_task = MagicMock()
        mock_redis = MagicMock()
        mock_redis.get.return_value = b"some-task-id"

        with patch("tasks.sync_tasks.recheck_unmatched_task", mock_task), \
             patch("services.redis_client.safe_redis_from_url", return_value=mock_redis):
            response = await client.post("/api/dataset/recheck-unmatched")

        assert response.status_code == 200
        assert response.json()["status"] == "already_running"
        mock_task.delay.assert_not_called()


@pytest.mark.asyncio
class TestCancelRecheckUnmatched:
    async def test_sets_the_cancel_flag(self, client: AsyncClient):
        mock_redis = MagicMock()
        with patch("services.redis_client.safe_redis_from_url", return_value=mock_redis):
            response = await client.post("/api/dataset/cancel-recheck-unmatched")

        assert response.status_code == 200
        assert response.json()["status"] == "cancelling"
        mock_redis.set.assert_called_once_with("recheck_unmatched_cancel", "1", ex=3600)

    async def test_does_not_error_when_redis_is_unreachable(self, client: AsyncClient):
        with patch("services.redis_client.safe_redis_from_url", return_value=None):
            response = await client.post("/api/dataset/cancel-recheck-unmatched")

        assert response.status_code == 200


@pytest.mark.asyncio
class TestRecheckUnmatchedStatus:
    async def test_complete_when_nothing_needs_rechecking(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game

        make_game(db, steam_appid=570, igdb_enriched_at=datetime.now(timezone.utc), igdb_match_method="steam_appid")

        response = await client.get("/api/dataset/recheck-unmatched-status")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "complete"
        assert data["total"] == 0

    async def test_counts_igdb_no_match_games(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game

        make_game(db, steam_appid=570, igdb_enriched_at=datetime.now(timezone.utc), igdb_match_method="none")

        response = await client.get("/api/dataset/recheck-unmatched-status")
        data = response.json()
        assert data["status"] == "idle"
        assert data["igdb_no_match"] == 1
        assert data["total"] == 1

    async def test_counts_hltb_no_match_games(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game

        make_game(
            db, steam_appid=570, hltb_enriched_at=datetime.now(timezone.utc),
            hltb_main=None, hltb_extra=None, hltb_completionist=None,
        )

        response = await client.get("/api/dataset/recheck-unmatched-status")
        data = response.json()
        assert data["hltb_no_match"] == 1

    async def test_a_game_with_real_hltb_data_does_not_count_as_no_match(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game

        make_game(db, steam_appid=570, hltb_enriched_at=datetime.now(timezone.utc), hltb_main=12.5)

        response = await client.get("/api/dataset/recheck-unmatched-status")
        data = response.json()
        assert data["hltb_no_match"] == 0

    async def test_counts_appid_no_match_games(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game

        make_game(
            db, steam_appid=None, igdb_id=12345,
            steam_appid_checked_at=datetime.now(timezone.utc),
        )

        response = await client.get("/api/dataset/recheck-unmatched-status")
        data = response.json()
        assert data["appid_no_match"] == 1

    async def test_returns_running_status_from_redis(self, client: AsyncClient, db: Session):
        mock_redis = MagicMock()
        mock_redis.get.return_value = b"3:10:task-id-456"

        with patch("services.redis_client.safe_redis_from_url", return_value=mock_redis):
            response = await client.get("/api/dataset/recheck-unmatched-status")
            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "running"
            assert data["done"] == 3
            assert data["batch_total"] == 10
            assert data["task_id"] == "task-id-456"


@pytest.mark.asyncio
class TestUnmatchedIgdbGames:
    """Source list for the manual-match modal — the same games counted by
    `igdb_no_match` in recheck-unmatched-status, this time as actual rows."""

    async def test_lists_games_with_no_igdb_match(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game

        make_game(db, steam_appid=None, name="Avowed Standard Edition",
                  igdb_enriched_at=datetime.now(timezone.utc), igdb_match_method="none")

        response = await client.get("/api/dataset/unmatched-igdb-games")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["games"][0]["name"] == "Avowed Standard Edition"

    async def test_a_matched_game_is_not_listed(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game

        make_game(db, steam_appid=570, name="Dota 2",
                  igdb_enriched_at=datetime.now(timezone.utc), igdb_match_method="steam_appid")

        response = await client.get("/api/dataset/unmatched-igdb-games")
        data = response.json()
        assert data["total"] == 0

    async def test_a_game_never_checked_is_not_listed(self, client: AsyncClient, db: Session):
        """igdb_enriched_at is None: never actually attempted, not "attempted
        and failed" — a different case, already covered by the automatic
        batch task, not the manual-match backlog."""
        from tests.conftest import make_game

        make_game(db, steam_appid=570, name="Never Enriched", igdb_enriched_at=None)

        response = await client.get("/api/dataset/unmatched-igdb-games")
        data = response.json()
        assert data["total"] == 0


@pytest.mark.asyncio
class TestManualIgdbMatch:
    async def test_a_valid_link_matches_the_game(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game

        game = make_game(db, steam_appid=None, name="Some Xbox Listing",
                          igdb_enriched_at=datetime.now(timezone.utc), igdb_match_method="none")
        mock_data = {"id": 110248, "name": "Stray", "genres": [{"name": "Adventure"}]}

        with patch("api.igdb.fetch_igdb_game_by_slug", return_value=mock_data):
            response = await client.post(
                f"/api/dataset/manual-igdb-match/{game.id}",
                json={"url": "https://www.igdb.com/games/stray"},
            )

        assert response.status_code == 200
        data = response.json()
        assert data["game"]["igdb_id"] == 110248
        assert data["game"]["genres"] == ["Adventure"]

    async def test_an_invalid_url_returns_400(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game

        game = make_game(db, name="Some Game", igdb_enriched_at=datetime.now(timezone.utc))

        response = await client.post(
            f"/api/dataset/manual-igdb-match/{game.id}",
            json={"url": "https://store.steampowered.com/app/1332010"},
        )
        assert response.status_code == 400

    async def test_a_slug_with_no_igdb_match_returns_400(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game

        game = make_game(db, name="Some Game", igdb_enriched_at=datetime.now(timezone.utc))

        with patch("api.igdb.fetch_igdb_game_by_slug", return_value=None):
            response = await client.post(
                f"/api/dataset/manual-igdb-match/{game.id}",
                json={"url": "https://www.igdb.com/games/not-a-real-slug"},
            )
        assert response.status_code == 400

    async def test_an_unknown_game_id_returns_404(self, client: AsyncClient, db: Session):
        response = await client.post(
            "/api/dataset/manual-igdb-match/999999",
            json={"url": "https://www.igdb.com/games/stray"},
        )
        assert response.status_code == 404


@pytest.mark.asyncio
class TestIgnoreIgdbMatch:
    async def test_marks_the_game_ignored(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game

        game = make_game(db, name="XBPlay", igdb_enriched_at=datetime.now(timezone.utc), igdb_match_method="none")

        response = await client.post(f"/api/dataset/ignore-igdb-match/{game.id}")

        assert response.status_code == 200
        assert response.json() == {"status": "ignored", "game_id": game.id}
        db.refresh(game)
        assert game.igdb_match_method == "ignored"

    async def test_removes_the_game_from_the_unmatched_list(self, client: AsyncClient, db: Session):
        from tests.conftest import make_game

        game = make_game(db, name="XBPlay", igdb_enriched_at=datetime.now(timezone.utc), igdb_match_method="none")

        await client.post(f"/api/dataset/ignore-igdb-match/{game.id}")
        response = await client.get("/api/dataset/unmatched-igdb-games")

        assert response.json()["total"] == 0

    async def test_an_ignored_game_is_not_picked_up_by_recheck_unmatched(self, client: AsyncClient, db: Session):
        """
        recheck_unmatched_task's igdb_candidates query uses the exact same
        filter as unmatched-igdb-games — this is really the same guarantee
        as the list test above, checked at the query level so a future
        change to one filter without the other gets caught here too.
        """
        from tests.conftest import make_game
        from models import Game

        game = make_game(db, name="XBPlay", igdb_enriched_at=datetime.now(timezone.utc), igdb_match_method="none")

        await client.post(f"/api/dataset/ignore-igdb-match/{game.id}")

        candidates = (
            db.query(Game)
            .filter(Game.igdb_enriched_at.isnot(None), Game.igdb_match_method.in_(["none", None]))
            .all()
        )
        assert game.id not in [g.id for g in candidates]

    async def test_an_unknown_game_id_returns_404(self, client: AsyncClient, db: Session):
        response = await client.post("/api/dataset/ignore-igdb-match/999999")
        assert response.status_code == 404
