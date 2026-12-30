"""
Integration tests for master database API endpoints.
"""
import pytest
from unittest.mock import patch, MagicMock, Mock
from httpx import AsyncClient
import sys


async def test_get_master_db_status_idle(client: AsyncClient, db, redis_client):
    """Test GET /api/master-db/status returns idle when no ingestion running."""
    with patch("api.master_db.safe_redis_from_url", return_value=redis_client):
        response = await client.get("/api/master-db/status")
        assert response.status_code == 200
        data = response.json()
        assert "total_games" in data
        assert data["status"] == "idle"
        assert data["progress"] is None


async def test_get_master_db_status_in_progress(client, db, redis_client):
    """Test GET /api/master-db/status returns progress when ingestion running."""
    # Set progress in Redis: batch:total:count
    redis_client.setex("master_db_progress", 3600, "5:30:2500")
    
    with patch("api.master_db.safe_redis_from_url", return_value=redis_client):
        response = await client.get("/api/master-db/status")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "in_progress"
        assert data["progress"] is not None
        assert data["progress"]["current_batch"] == 6  # 1-indexed for UI
        assert data["progress"]["total_batches"] == 30
        assert data["progress"]["games_ingested"] == 2500
        assert data["progress"]["percentage"] == pytest.approx(16.7, rel=0.1)


async def test_get_master_db_status_complete(client, db, redis_client):
    """Test GET /api/master-db/status returns complete when ingestion done."""
    redis_client.setex("master_db_progress", 3600, "complete")
    
    with patch("api.master_db.safe_redis_from_url", return_value=redis_client):
        response = await client.get("/api/master-db/status")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "complete"
        assert data["progress"] is None


async def test_get_master_db_status_unknown_on_malformed_progress(client, db, redis_client):
    """Non-numeric batch progress falls through to status unknown."""
    redis_client.setex("master_db_progress", 3600, "not:valid:numbers")

    with patch("api.master_db.safe_redis_from_url", return_value=redis_client):
        response = await client.get("/api/master-db/status")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "unknown"
    assert data["progress"] is None


async def test_get_master_db_status_failed(client, db, redis_client):
    """Test GET /api/master-db/status returns failed when last ingestion failed."""
    redis_client.setex("master_db_progress", 3600, "failed")
    
    with patch("api.master_db.safe_redis_from_url", return_value=redis_client):
        response = await client.get("/api/master-db/status")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "failed"
        assert data["progress"] is None


async def test_get_master_db_status_held_back_and_idle(client, db, redis_client):
    """Explicitly report held_back and idle instead of falling through to unknown."""
    redis_client.setex("master_db_progress", 3600, "held_back")
    with patch("api.master_db.safe_redis_from_url", return_value=redis_client):
        response = await client.get("/api/master-db/status")
        assert response.status_code == 200
        assert response.json()["status"] == "held_back"

    redis_client.setex("master_db_progress", 3600, "idle")
    with patch("api.master_db.safe_redis_from_url", return_value=redis_client):
        response = await client.get("/api/master-db/status")
        assert response.status_code == 200
        assert response.json()["status"] == "idle"


async def test_start_master_db_clears_cancelled_and_resumes_held_back(client, db, redis_client):
    """Manual start clears master_db_cancelled and can resume from held_back."""
    mock_task = Mock()
    mock_result = Mock()
    mock_result.id = "held-back-resume-id"
    mock_task.delay.return_value = mock_result

    mock_sync_tasks = Mock()
    mock_sync_tasks.ingest_master_database_task = mock_task
    sys.modules['tasks.sync_tasks'] = mock_sync_tasks

    redis_client.setex("master_db_progress", 3600, "held_back")
    redis_client.setex("master_db_cancelled", 3600, "1")

    try:
        with patch("api.master_db.safe_redis_from_url", return_value=redis_client):
            response = await client.post("/api/master-db/start")
            assert response.status_code == 200
            assert response.json()["status"] == "started"
            assert redis_client.get("master_db_cancelled") is None
            mock_task.delay.assert_called_once()
    finally:
        if 'tasks.sync_tasks' in sys.modules:
            del sys.modules['tasks.sync_tasks']


async def test_start_master_db_ingestion(client, db, redis_client):
    """Test POST /api/master-db/start starts ingestion task."""
    # Create a mock Celery task
    mock_task = Mock()
    mock_result = Mock()
    mock_result.id = "test-task-id"
    mock_task.delay.return_value = mock_result
    
    # Mock the module and task
    mock_sync_tasks = Mock()
    mock_sync_tasks.ingest_master_database_task = mock_task
    sys.modules['tasks.sync_tasks'] = mock_sync_tasks
    
    try:
        with patch("api.master_db.safe_redis_from_url", return_value=redis_client):
            response = await client.post("/api/master-db/start")
            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "started"
            assert data["task_id"] == "test-task-id"
            assert "message" in data
            mock_task.delay.assert_called_once()
    finally:
        # Clean up mock module
        if 'tasks.sync_tasks' in sys.modules:
            del sys.modules['tasks.sync_tasks']


async def test_start_master_db_ingestion_already_running(client, db, redis_client):
    """Test POST /api/master-db/start returns error if already running."""
    mock_task = Mock()
    mock_sync_tasks = Mock()
    mock_sync_tasks.ingest_master_database_task = mock_task
    sys.modules['tasks.sync_tasks'] = mock_sync_tasks
    
    # Set in-progress state
    redis_client.setex("master_db_progress", 3600, "5:30:2500")
    
    try:
        with patch("api.master_db.safe_redis_from_url", return_value=redis_client):
            response = await client.post("/api/master-db/start")
            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "already_running"
            assert "already in progress" in data["message"].lower()
            mock_task.delay.assert_not_called()
    finally:
        if 'tasks.sync_tasks' in sys.modules:
            del sys.modules['tasks.sync_tasks']


async def test_start_master_db_ingestion_resume_after_failed(client, db, redis_client):
    """Test POST /api/master-db/start can resume after failed ingestion."""
    mock_task = Mock()
    mock_result = Mock()
    mock_result.id = "resume-task-id"
    mock_task.delay.return_value = mock_result
    
    mock_sync_tasks = Mock()
    mock_sync_tasks.ingest_master_database_task = mock_task
    sys.modules['tasks.sync_tasks'] = mock_sync_tasks
    
    redis_client.setex("master_db_progress", 3600, "failed")
    
    try:
        with patch("api.master_db.safe_redis_from_url", return_value=redis_client):
            response = await client.post("/api/master-db/start")
            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "started"
            assert data["task_id"] == "resume-task-id"
            mock_task.delay.assert_called_once()
    finally:
        if 'tasks.sync_tasks' in sys.modules:
            del sys.modules['tasks.sync_tasks']


async def test_cancel_master_db_ingestion(client, db, redis_client):
    """Test POST /api/master-db/cancel sets status to idle."""
    # Set in-progress state
    redis_client.setex("master_db_progress", 3600, "5:30:2500")
    redis_client.setex("master_db_last_batch", 3600, "4")
    
    with patch("api.master_db.safe_redis_from_url", return_value=redis_client):
        response = await client.post("/api/master-db/cancel")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "cancelled"
        assert "progress saved" in data["message"].lower()
        
        # Verify progress set to idle
        progress = redis_client.get("master_db_progress")
        assert progress.decode() == "idle"
        
        # Verify last_batch preserved for resume
        last_batch = redis_client.get("master_db_last_batch")
        assert last_batch.decode() == "4"

        # Verify manual cancel suppresses auto-resume until restarted
        cancelled = redis_client.get("master_db_cancelled")
        assert cancelled.decode() == "1"


async def test_master_db_status_with_games(client, db, redis_client):
    """Test status endpoint returns correct total_games count."""
    from models import Game
    
    # Create some games
    for i in range(5):
        game = Game(
            steam_appid=1000 + i,
            name=f"Test Game {i}",
            genres=["Action"],
            themes=["Fantasy"],
            game_modes=["Single player"]
        )
        db.add(game)
    db.commit()
    
    with patch("api.master_db.safe_redis_from_url", return_value=redis_client):
        response = await client.get("/api/master-db/status")
        assert response.status_code == 200
        data = response.json()
        assert data["total_games"] == 5
