"""
Integration tests for master database API endpoints.
"""
import pytest
from unittest.mock import patch, MagicMock
from httpx import AsyncClient


async def test_get_master_db_status_idle(client: AsyncClient, db, redis_client):
    """Test GET /api/master-db/status returns idle when no ingestion running."""
    with patch("api.master_db.redis.from_url", return_value=redis_client):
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
    
    with patch("api.master_db.redis.from_url", return_value=redis_client):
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
    
    with patch("api.master_db.redis.from_url", return_value=redis_client):
        response = await client.get("/api/master-db/status")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "complete"
        assert data["progress"] is None


async def test_get_master_db_status_failed(client, db, redis_client):
    """Test GET /api/master-db/status returns failed when last ingestion failed."""
    redis_client.setex("master_db_progress", 3600, "failed")
    
    with patch("api.master_db.redis.from_url", return_value=redis_client):
        response = await client.get("/api/master-db/status")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "failed"
        assert data["progress"] is None


@patch("tasks.sync_tasks.ingest_master_database_task")
async def test_start_master_db_ingestion(mock_task, client, db, redis_client):
    """Test POST /api/master-db/start starts ingestion task."""
    mock_task.delay.return_value = MagicMock(id="test-task-id")
    
    with patch("api.master_db.redis.from_url", return_value=redis_client):
        response = await client.post("/api/master-db/start")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "started"
        assert data["task_id"] == "test-task-id"
        assert "message" in data
        mock_task.delay.assert_called_once()


@patch("tasks.sync_tasks.ingest_master_database_task")
async def test_start_master_db_ingestion_already_running(mock_task, client, db, redis_client):
    """Test POST /api/master-db/start returns error if already running."""
    # Set in-progress state
    redis_client.setex("master_db_progress", 3600, "5:30:2500")
    
    with patch("api.master_db.redis.from_url", return_value=redis_client):
        response = await client.post("/api/master-db/start")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "already_running"
        assert "already in progress" in data["message"].lower()
        mock_task.delay.assert_not_called()


@patch("tasks.sync_tasks.ingest_master_database_task")
async def test_start_master_db_ingestion_resume_after_failed(mock_task, client, db, redis_client):
    """Test POST /api/master-db/start can resume after failed ingestion."""
    mock_task.delay.return_value = MagicMock(id="resume-task-id")
    redis_client.setex("master_db_progress", 3600, "failed")
    
    with patch("api.master_db.redis.from_url", return_value=redis_client):
        response = await client.post("/api/master-db/start")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "started"
        assert data["task_id"] == "resume-task-id"
        mock_task.delay.assert_called_once()


async def test_cancel_master_db_ingestion(client, db, redis_client):
    """Test POST /api/master-db/cancel sets status to idle."""
    # Set in-progress state
    redis_client.setex("master_db_progress", 3600, "5:30:2500")
    redis_client.setex("master_db_last_batch", 3600, "4")
    
    with patch("api.master_db.redis.from_url", return_value=redis_client):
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


async def test_master_db_status_with_games(client, db, game_factory, redis_client):
    """Test status endpoint returns correct total_games count."""
    # Create some games
    for i in range(5):
        game_factory(steam_appid=1000 + i, name=f"Test Game {i}")
    
    with patch("api.master_db.redis.from_url", return_value=redis_client):
        response = await client.get("/api/master-db/status")
        assert response.status_code == 200
        data = response.json()
        assert data["total_games"] == 5
