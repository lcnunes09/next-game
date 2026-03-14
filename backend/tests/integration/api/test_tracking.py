"""
Integration tests for recommendation tracking API (Phase 0A).
"""

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from models import RecommendationDelivered, RecommendationViewed, RecommendationInteracted
from tests.conftest import make_user, make_game


@pytest.mark.asyncio
async def test_log_viewed_event(client: AsyncClient, db: Session):
    """Test logging a RecommendationViewed event."""
    user = make_user(db, steam_id="76561198000000001")
    game = make_game(db, steam_appid=570, name="Dota 2")
    
    # First, create a Delivered event
    delivered = RecommendationDelivered(
        user_id=user.id,
        game_id=game.id,
        rank_position=1,
        recommendation_batch_id="test-batch-123",
        model_version="tfidf_v1",
        ranking_config_version="baseline_v1",
    )
    db.add(delivered)
    db.commit()
    db.refresh(delivered)

    # Log Viewed event
    response = await client.post(
        f"/api/recommendations/{user.steam_id}/tracking/viewed",
        json={"delivered_id": delivered.id},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "logged"
    assert data["delivered_id"] == delivered.id

    # Verify event was saved
    viewed = db.query(RecommendationViewed).filter(
        RecommendationViewed.delivered_id == delivered.id
    ).first()
    assert viewed is not None
    assert viewed.delivered_id == delivered.id


@pytest.mark.asyncio
async def test_log_viewed_event_idempotent(client: AsyncClient, db: Session):
    """Test that Viewed events are idempotent (only logged once per delivered_id)."""
    user = make_user(db, steam_id="76561198000000002")
    game = make_game(db, steam_appid=730, name="CS:GO")
    
    # Create Delivered event
    delivered = RecommendationDelivered(
        user_id=user.id,
        game_id=game.id,
        rank_position=1,
        recommendation_batch_id="test-batch-456",
        model_version="tfidf_v1",
        ranking_config_version="baseline_v1",
    )
    db.add(delivered)
    db.commit()
    db.refresh(delivered)

    # Log Viewed event first time
    response1 = await client.post(
        f"/api/recommendations/{user.steam_id}/tracking/viewed",
        json={"delivered_id": delivered.id},
    )
    assert response1.status_code == 200

    # Log Viewed event second time (should be idempotent)
    response2 = await client.post(
        f"/api/recommendations/{user.steam_id}/tracking/viewed",
        json={"delivered_id": delivered.id},
    )
    assert response2.status_code == 200
    data = response2.json()
    assert data["status"] == "already_logged"

    # Verify only one event was saved
    viewed_count = db.query(RecommendationViewed).filter(
        RecommendationViewed.delivered_id == delivered.id
    ).count()
    assert viewed_count == 1


@pytest.mark.asyncio
async def test_log_interacted_event_click(client: AsyncClient, db: Session):
    """Test logging a RecommendationInteracted event with type 'click'."""
    user = make_user(db, steam_id="76561198000000003")
    game = make_game(db, steam_appid=440, name="TF2")
    
    # Create Delivered event
    delivered = RecommendationDelivered(
        user_id=user.id,
        game_id=game.id,
        rank_position=1,
        recommendation_batch_id="test-batch-789",
        model_version="tfidf_v1",
        ranking_config_version="baseline_v1",
    )
    db.add(delivered)
    db.commit()
    db.refresh(delivered)

    # Log Interacted event
    response = await client.post(
        f"/api/recommendations/{user.steam_id}/tracking/interacted",
        json={"delivered_id": delivered.id, "interaction_type": "click"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "logged"
    assert data["interaction_type"] == "click"

    # Verify event was saved
    interacted = db.query(RecommendationInteracted).filter(
        RecommendationInteracted.delivered_id == delivered.id,
        RecommendationInteracted.interaction_type == "click",
    ).first()
    assert interacted is not None


@pytest.mark.asyncio
async def test_log_interacted_event_invalid_type(client: AsyncClient, db: Session):
    """Test that invalid interaction_type is rejected."""
    user = make_user(db, steam_id="76561198000000004")
    game = make_game(db, steam_appid=271590, name="GTA V")
    
    # Create Delivered event
    delivered = RecommendationDelivered(
        user_id=user.id,
        game_id=game.id,
        rank_position=1,
        recommendation_batch_id="test-batch-invalid",
        model_version="tfidf_v1",
        ranking_config_version="baseline_v1",
    )
    db.add(delivered)
    db.commit()
    db.refresh(delivered)

    # Try to log with invalid type
    response = await client.post(
        f"/api/recommendations/{user.steam_id}/tracking/interacted",
        json={"delivered_id": delivered.id, "interaction_type": "invalid_type"},
    )
    assert response.status_code == 400
    assert "Invalid interaction_type" in response.json()["detail"]


@pytest.mark.asyncio
async def test_log_viewed_event_nonexistent_delivered_id(client: AsyncClient, db: Session):
    """Test that logging Viewed with non-existent delivered_id returns 404."""
    user = make_user(db, steam_id="76561198000000005")
    
    response = await client.post(
        f"/api/recommendations/{user.steam_id}/tracking/viewed",
        json={"delivered_id": 99999},
    )
    assert response.status_code == 404
    assert "Delivered event not found" in response.json()["detail"]


@pytest.mark.asyncio
async def test_get_recommendations_logs_delivered_events(client: AsyncClient, db: Session):
    """Test that GET /recommendations logs Delivered events for each returned recommendation."""
    from models import Recommendation
    from datetime import datetime, timezone
    
    user = make_user(db, steam_id="76561198000000006")
    game = make_game(db, steam_appid=570, name="Dota 2")
    
    # Create a recommendation
    rec = Recommendation(
        user_id=user.id,
        game_id=game.id,
        steam_appid=game.steam_appid,
        name=game.name,
        score=0.85,
        content_score=0.85,
        als_score=0.0,
        generated_at=datetime.now(timezone.utc),
    )
    db.add(rec)
    db.commit()
    
    # Fetch recommendations
    response = await client.get(f"/api/recommendations/{user.steam_id}")
    assert response.status_code == 200
    recs = response.json()
    assert len(recs) == 1
    
    # Verify Delivered events were logged
    delivered_count = db.query(RecommendationDelivered).filter(
        RecommendationDelivered.user_id == user.id
    ).count()
    assert delivered_count >= len(recs)
