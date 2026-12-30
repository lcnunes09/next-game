"""
Unit tests for master database ingestion logic.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from services.igdb_catalog import ingest_master_database, _fetch_master_batch


@pytest.mark.asyncio
async def test_ingest_master_database_from_scratch(db, redis_client):
    """Test ingestion starts from batch 0 when no progress exists."""
    mock_batch = [
        {
            "id": 1001,
            "name": "Test Game 1",
            "summary": "A test game",
            "genres": [{"name": "Action"}],
            "themes": [{"name": "Fantasy"}],
            "game_modes": [{"name": "Single player"}],
            "rating": 85.0,
            "rating_count": 100,
            "first_release_date": 1262304000,
            "category": 0,
        }
    ]
    
    with patch("services.igdb_catalog._fetch_master_batch", new_callable=AsyncMock) as mock_fetch:
        # Return one batch, then empty to stop
        mock_fetch.side_effect = [mock_batch, []]

        count = await ingest_master_database(db, redis_client)

        # Verify started from batch 0
        assert mock_fetch.call_count == 2
        first_call = mock_fetch.call_args_list[0]
        assert first_call[0][0] == 0  # offset = 0

        # Verify progress was tracked
        assert redis_client.setex.called

        # Verify completion
        progress = redis_client.get("master_db_progress")
        assert progress.decode() == "complete"


@pytest.mark.asyncio
async def test_ingest_master_database_resume_from_last_batch(db, redis_client):
    """Test ingestion resumes from last completed batch."""
    # Set last batch to 5
    redis_client.setex("master_db_last_batch", 3600, "5")
    
    with patch("services.igdb_catalog._fetch_master_batch", new_callable=AsyncMock) as mock_fetch:
        # Return empty to stop immediately
        mock_fetch.return_value = []

        await ingest_master_database(db, redis_client)

        # Verify started from batch 6 (last_batch + 1)
        first_call = mock_fetch.call_args_list[0]
        assert first_call[0][0] == 3000  # offset = 6 * 500


@pytest.mark.asyncio
async def test_ingest_master_database_tracks_progress(db, redis_client):
    """Test progress is updated after each batch."""
    mock_batch = [
        {
            "id": 1000 + i,
            "name": f"Game {i}",
            "genres": [{"name": "Action"}],
            "themes": [{"name": "Fantasy"}],
            "game_modes": [{"name": "Single player"}],
            "rating": 80.0,
            "rating_count": 50,
            "first_release_date": 1262304000,
            "category": 0,
        }
        for i in range(10)
    ]
    
    with patch("services.igdb_catalog._fetch_master_batch", new_callable=AsyncMock) as mock_fetch:
        # Return 2 batches, then empty
        mock_fetch.side_effect = [mock_batch, mock_batch, []]

        await ingest_master_database(db, redis_client)

        # Verify progress was set multiple times
        setex_calls = [call for call in redis_client.setex.call_args_list if call[0][0] == "master_db_progress"]
        assert len(setex_calls) >= 2  # At least 2 progress updates


@pytest.mark.asyncio
async def test_ingest_master_database_skips_duplicates(db, redis_client):
    """Test ingestion skips games that already exist by igdb_id."""
    from models import Game
    
    # Create existing game
    existing_game = Game(
        igdb_id=1001,
        name="Existing Game",
        genres=["Action"],
        themes=["Fantasy"],
        game_modes=["Single player"]
    )
    db.add(existing_game)
    db.commit()
    
    mock_batch = [
        {
            "id": 1001,  # Same igdb_id as existing
            "name": "Updated Name",
            "genres": [{"name": "Action"}],
            "themes": [{"name": "Fantasy"}],
            "game_modes": [{"name": "Single player"}],
            "rating": 85.0,
            "rating_count": 100,
            "first_release_date": 1262304000,
            "category": 0,
        }
    ]
    
    with patch("services.igdb_catalog._fetch_master_batch", new_callable=AsyncMock) as mock_fetch:
        mock_fetch.side_effect = [mock_batch, []]

        count = await ingest_master_database(db, redis_client)

        # Verify no new games added (duplicate skipped)
        assert count == 0

        # Verify existing game not modified
        db.refresh(existing_game)
        assert existing_game.name == "Existing Game"


@pytest.mark.asyncio
async def test_fetch_master_batch_applies_quality_filters():
    """Test _fetch_master_batch includes correct IGDB quality filters."""
    with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
        mock_query.return_value = []
        
        await _fetch_master_batch(0, 500)
        
        # Verify query was called
        assert mock_query.called
        query = mock_query.call_args[0][1]
        
        # Verify quality filters in query
        assert "themes != (42)" in query  # No erotic content
        assert "rating >= 60" in query  # Quality threshold (updated to 60)
        assert "rating_count >= 10" in query  # Meaningful sample (updated to 10)
        assert "rating != null" in query  # Must have rating
        assert "cover != null" in query  # Must have cover


@pytest.mark.asyncio
async def test_ingest_master_database_handles_empty_batch_gracefully(db, redis_client):
    """Test ingestion stops gracefully when IGDB returns empty batch."""
    with patch("services.igdb_catalog._fetch_master_batch", new_callable=AsyncMock) as mock_fetch:
        mock_fetch.return_value = []
        
        count = await ingest_master_database(db, redis_client)
        
        # Should complete without error
        assert count == 0
        progress = redis_client.get("master_db_progress")
        assert progress.decode() == "complete"


@pytest.mark.asyncio
async def test_ingest_master_database_cleans_up_unwanted_games_first(db, redis_client):
    """Test ingestion cleans up DLC/adult content before starting."""
    from models import Game
    
    # Create games that should be cleaned up
    dlc_game = Game(igdb_id=2001, name="DLC Game", category=1, genres=["Action"], themes=[], game_modes=[])  # category 1 = DLC
    adult_game = Game(igdb_id=2002, name="Adult Game", genres=["Action"], themes=["Erotic"], game_modes=[])
    no_genres_game = Game(igdb_id=2003, name="No Genres", genres=[], themes=[], game_modes=[])
    
    db.add_all([dlc_game, adult_game, no_genres_game])
    db.commit()
    
    with patch("services.igdb_catalog._fetch_master_batch", new_callable=AsyncMock) as mock_fetch:
        mock_fetch.return_value = []

        await ingest_master_database(db, redis_client)

        # Verify unwanted games were deleted
        from models import Game
        remaining_games = db.query(Game).all()
        remaining_ids = [g.igdb_id for g in remaining_games]

        assert 2001 not in remaining_ids  # DLC removed
        assert 2002 not in remaining_ids  # Adult removed
        assert 2003 not in remaining_ids  # No genres removed


@pytest.mark.asyncio
async def test_ingest_master_database_stops_cleanly_when_cancelled(db, redis_client):
    """Cancellation stops before fetching the next batch and preserves resume state."""
    from services.igdb_catalog import (
        MASTER_DB_CANCELLED_KEY,
        MASTER_DB_LAST_BATCH_KEY,
        MASTER_DB_PROGRESS_KEY,
    )

    redis_client.setex(MASTER_DB_LAST_BATCH_KEY, 3600, "2")
    redis_client.setex(MASTER_DB_CANCELLED_KEY, 3600, "1")

    with patch("services.igdb_catalog._fetch_master_batch", new_callable=AsyncMock) as mock_fetch:
        count = await ingest_master_database(db, redis_client)

    assert count == 0
    mock_fetch.assert_not_called()
    assert redis_client.get(MASTER_DB_PROGRESS_KEY).decode() == "idle"
    assert redis_client.get(MASTER_DB_LAST_BATCH_KEY).decode() == "2"


def test_should_auto_resume_master_db_guards(db, redis_client):
    """Verify every safety guard for automatic Master DB resume."""
    from types import SimpleNamespace
    from services.igdb_catalog import (
        MASTER_DB_CANCELLED_KEY,
        MASTER_DB_LAST_BATCH_KEY,
        MASTER_DB_PROGRESS_KEY,
        should_auto_resume_master_db,
    )

    settings = SimpleNamespace(
        igdb_client_id="id",
        igdb_client_secret="secret",
        redis_url="redis://localhost:6379/0",
    )

    # Unconfigured IGDB
    no_igdb = SimpleNamespace(igdb_client_id="", igdb_client_secret="", redis_url=settings.redis_url)
    assert should_auto_resume_master_db(db, redis_client, no_igdb) == (False, "igdb_unconfigured")

    # Redis unavailable
    assert should_auto_resume_master_db(db, None, settings) == (False, "redis_unavailable")

    # Already complete
    redis_client.setex(MASTER_DB_PROGRESS_KEY, 3600, "complete")
    assert should_auto_resume_master_db(db, redis_client, settings) == (False, "already_complete")

    # Already running
    redis_client.setex(MASTER_DB_PROGRESS_KEY, 3600, "3:20:1500")
    assert should_auto_resume_master_db(db, redis_client, settings) == (False, "already_running")

    # Cancelled manually
    redis_client.setex(MASTER_DB_PROGRESS_KEY, 3600, "idle")
    redis_client.setex(MASTER_DB_CANCELLED_KEY, 3600, "1")
    assert should_auto_resume_master_db(db, redis_client, settings) == (False, "cancelled")
    redis_client.delete(MASTER_DB_CANCELLED_KEY)

    # IGDB paused
    with patch("services.call_policy.paused_until", return_value=9999999999.0):
        assert should_auto_resume_master_db(db, redis_client, settings) == (False, "igdb_paused")

    # IGDB breaker open
    with patch("services.call_policy.paused_until", return_value=None), \
         patch("services.call_policy.breaker_until", return_value=9999999999.0):
        assert should_auto_resume_master_db(db, redis_client, settings) == (False, "igdb_breaker_open")

    # IGDB usage unknown (fail closed)
    with patch("services.call_policy.paused_until", return_value=None), \
         patch("services.call_policy.breaker_until", return_value=None), \
         patch("services.call_policy.calls_today", return_value=None):
        assert should_auto_resume_master_db(db, redis_client, settings) == (False, "igdb_usage_unknown")

    # IGDB daily budget at or above 80%
    with patch("services.call_policy.paused_until", return_value=None), \
         patch("services.call_policy.breaker_until", return_value=None), \
         patch("services.call_policy.calls_today", return_value=16000):
        assert should_auto_resume_master_db(db, redis_client, settings) == (False, "igdb_budget_high")

    # Healthy headroom + incomplete (< 5000 games)
    with patch("services.call_policy.paused_until", return_value=None), \
         patch("services.call_policy.breaker_until", return_value=None), \
         patch("services.call_policy.calls_today", return_value=100):
        assert should_auto_resume_master_db(db, redis_client, settings) == (True, "ok")

    # Held back state also eligible when IGDB is healthy again
    redis_client.setex(MASTER_DB_PROGRESS_KEY, 3600, "held_back")
    redis_client.setex(MASTER_DB_LAST_BATCH_KEY, 3600, "4")
    with patch("services.call_policy.paused_until", return_value=None), \
         patch("services.call_policy.breaker_until", return_value=None), \
         patch("services.call_policy.calls_today", return_value=0):
        assert should_auto_resume_master_db(db, redis_client, settings) == (True, "ok")


def test_run_ingest_master_database_persists_held_back(db, redis_client):
    """HeldBack from call_policy marks master_db_progress as held_back."""
    from services import call_policy
    from services.igdb_catalog import MASTER_DB_PROGRESS_KEY
    from tasks.sync_tasks import run_ingest_master_database

    blocked = call_policy.CallBlocked("igdb", call_policy.DAILY_CAP)
    with patch("services.igdb_catalog.ingest_master_database", new_callable=AsyncMock) as mock_ingest:
        mock_ingest.side_effect = call_policy.HeldBack(blocked)
        result = run_ingest_master_database(db, redis_client)

    assert result["status"] == "held_back"
    assert redis_client.get(MASTER_DB_PROGRESS_KEY).decode() == "held_back"


def test_run_auto_resume_master_db_acquires_lock_and_enqueues(db, redis_client):
    """Auto-resume enqueues once and skips while the short lock is held."""
    from types import SimpleNamespace
    from tasks.sync_tasks import run_auto_resume_master_db

    settings = SimpleNamespace(
        igdb_client_id="id",
        igdb_client_secret="secret",
        redis_url="redis://localhost:6379/0",
    )

    with patch("services.igdb_catalog.should_auto_resume_master_db", return_value=(True, "ok")), \
         patch("tasks.sync_tasks.ingest_master_database_task") as mock_task:
        first = run_auto_resume_master_db(db, redis_client, settings)
        second = run_auto_resume_master_db(db, redis_client, settings)

    assert first == {"status": "queued"}
    assert second == {"status": "skipped", "reason": "locked"}
    mock_task.delay.assert_called_once()


def test_master_db_celery_tasks_load_settings_locally():
    """Both Master DB Celery task wrappers must load settings via get_settings()."""
    import ast
    from pathlib import Path

    source = Path(__file__).resolve().parents[3] / "tasks" / "sync_tasks.py"
    tree = ast.parse(source.read_text())
    target_names = {"ingest_master_database_task", "auto_resume_master_database_task"}
    found = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name in target_names
    }
    assert set(found) == target_names

    for name, fn in found.items():
        assigned = {
            target.id
            for stmt in ast.walk(fn)
            if isinstance(stmt, ast.Assign)
            for target in stmt.targets
            if isinstance(target, ast.Name)
        }
        assert "settings" in assigned, f"{name} references settings without assigning it"
