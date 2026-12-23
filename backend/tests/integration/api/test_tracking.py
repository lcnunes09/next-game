"""
Integration tests for recommendation tracking API (Phase 0A).
"""

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from models import Recommendation, RecommendationDelivered, RecommendationInteracted, RecommendationViewed
from tests.conftest import (
    UNKNOWN_STEAM_ID,
    make_game,
    make_recommendation_delivered,
    make_user,
    make_user_game,
)


@pytest.mark.asyncio
async def test_log_viewed_event(client: AsyncClient, db: Session):
    """Test logging a RecommendationViewed event."""
    user = make_user(db)
    game = make_game(db, steam_appid=570, name="Dota 2")
    delivered = make_recommendation_delivered(
        db, user, game, recommendation_batch_id="test-batch-123"
    )

    response = await client.post(
        f"/api/recommendations/tracking/viewed",
        json={"delivered_id": delivered.id},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "logged"
    assert data["delivered_id"] == delivered.id

    viewed = db.query(RecommendationViewed).filter(
        RecommendationViewed.delivered_id == delivered.id
    ).first()
    assert viewed is not None
    assert viewed.delivered_id == delivered.id


@pytest.mark.asyncio
async def test_log_viewed_event_idempotent(client: AsyncClient, db: Session):
    """Viewed events are idempotent (only logged once per delivered_id)."""
    user = make_user(db)
    game = make_game(db, steam_appid=730, name="CS:GO")
    delivered = make_recommendation_delivered(
        db, user, game, recommendation_batch_id="test-batch-456"
    )

    response1 = await client.post(
        f"/api/recommendations/tracking/viewed",
        json={"delivered_id": delivered.id},
    )
    assert response1.status_code == 200

    response2 = await client.post(
        f"/api/recommendations/tracking/viewed",
        json={"delivered_id": delivered.id},
    )
    assert response2.status_code == 200
    assert response2.json()["status"] == "already_logged"

    viewed_count = db.query(RecommendationViewed).filter(
        RecommendationViewed.delivered_id == delivered.id
    ).count()
    assert viewed_count == 1


@pytest.mark.asyncio
async def test_log_interacted_event_click(client: AsyncClient, db: Session):
    """Log RecommendationInteracted with type 'click'."""
    user = make_user(db)
    game = make_game(db, steam_appid=440, name="TF2")
    delivered = make_recommendation_delivered(
        db, user, game, recommendation_batch_id="test-batch-789"
    )

    response = await client.post(
        f"/api/recommendations/tracking/interacted",
        json={"delivered_id": delivered.id, "interaction_type": "click"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "logged"
    assert data["interaction_type"] == "click"

    interacted = db.query(RecommendationInteracted).filter(
        RecommendationInteracted.delivered_id == delivered.id,
        RecommendationInteracted.interaction_type == "click",
    ).first()
    assert interacted is not None


@pytest.mark.asyncio
async def test_log_interacted_event_invalid_type(client: AsyncClient, db: Session):
    """Invalid interaction_type is rejected."""
    user = make_user(db)
    game = make_game(db, steam_appid=271590, name="GTA V")
    delivered = make_recommendation_delivered(
        db, user, game, recommendation_batch_id="test-batch-invalid"
    )

    response = await client.post(
        f"/api/recommendations/tracking/interacted",
        json={"delivered_id": delivered.id, "interaction_type": "invalid_type"},
    )
    assert response.status_code == 400
    assert "Invalid interaction_type" in response.json()["detail"]


@pytest.mark.parametrize(
    "path_suffix,payload",
    [
        ("viewed", {"delivered_id": 99999}),
        ("interacted", {"delivered_id": 888888, "interaction_type": "click"}),
    ],
    ids=["viewed", "interacted"],
)
@pytest.mark.asyncio
async def test_tracking_404_when_delivered_event_missing(
    client: AsyncClient, db: Session, path_suffix: str, payload: dict
):
    """Viewed and interacted reject unknown delivered_id with the same error shape."""
    user = make_user(db)
    response = await client.post(
        f"/api/recommendations/tracking/{path_suffix}",
        json=payload,
    )
    assert response.status_code == 404
    assert response.json()["detail"] == "Delivered event not found"


@pytest.mark.asyncio
async def test_get_recommendations_logs_delivered_events(client: AsyncClient, db: Session):
    """GET /recommendations logs Delivered rows for each returned recommendation."""
    from datetime import datetime, timezone

    user = make_user(db)
    game = make_game(db, steam_appid=570, name="Dota 2")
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

    response = await client.get(f"/api/recommendations")
    assert response.status_code == 200
    recs = response.json()
    assert len(recs) == 1

    delivered_count = db.query(RecommendationDelivered).filter(
        RecommendationDelivered.user_id == user.id
    ).count()
    assert delivered_count >= len(recs)


@pytest.mark.asyncio
async def test_log_viewed_unknown_delivered_id_after_user_bootstrap(client: AsyncClient):
    """User row is created; invalid delivered_id still 404."""
    response = await client.post(
        f"/api/recommendations/tracking/viewed",
        json={"delivered_id": 1},
    )
    assert response.status_code == 404
    assert response.json()["detail"] == "Delivered event not found"


@pytest.mark.asyncio
async def test_log_interacted_unknown_delivered_id_after_user_bootstrap(client: AsyncClient):
    response = await client.post(
        f"/api/recommendations/tracking/interacted",
        json={"delivered_id": 1, "interaction_type": "click"},
    )
    assert response.status_code == 404
    assert response.json()["detail"] == "Delivered event not found"


@pytest.mark.asyncio
async def test_measure_outcomes_endpoint_and_stats(client: AsyncClient, db: Session):
    from datetime import datetime, timedelta, timezone

    user = make_user(db)
    game = make_game(db, steam_appid=777, name="Old Rec")
    delivered = make_recommendation_delivered(db, user, game)
    delivered.delivered_at = datetime.now(timezone.utc) - timedelta(days=10)
    db.commit()

    measured = await client.post("/api/recommendations/outcomes/measure")
    assert measured.status_code == 200
    assert measured.json()["measured"] == 1

    stats = await client.get("/api/recommendations/outcomes/stats")
    assert stats.status_code == 200
    body = stats.json()
    assert body["played_7d_decided"] == 1
    assert body["played_7d_count"] == 0
    assert body["played_7d_rate"] == 0.0


@pytest.mark.asyncio
async def test_calibration_endpoint_reports_insufficient_data(client: AsyncClient, db: Session):
    make_user(db)
    response = await client.post("/api/recommendations/outcomes/calibrate")
    assert response.status_code == 200
    assert response.json()["status"] == "insufficient_data"


@pytest.mark.asyncio
async def test_discover_response_stores_the_strength_it_showed(client: AsyncClient, db: Session):
    from models import RecommendationDelivered

    from unittest.mock import patch

    user = make_user(db)
    make_user_game(db, user, make_game(db, steam_appid=1, genres=["Action"]), playtime_minutes=60)
    catalog = make_game(db, steam_appid=None, igdb_id=100, name="Catalog Game", genres=["Action"], igdb_rating=80.0)
    with patch("recommender.hybrid.generate_discover_recommendations", return_value=[
        {"game_id": catalog.id, "steam_appid": None, "name": catalog.name, "header_image": None,
         "score": 0.85, "als_score": 0.0, "content_score": 0.85}
    ]):
        response = await client.get("/api/recommendations/discover?limit=10")
    assert response.status_code == 200
    items = response.json()
    assert items, "fixture must produce at least one recommendation"
    for item in items:
        row = db.query(RecommendationDelivered).get(item["delivered_id"])
        assert row.strength_score == item["strength_score"]
