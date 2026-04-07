"""
Integration tests for recommendation feedback endpoints (Phase 0A-v2).
"""
import pytest
from httpx import AsyncClient
from datetime import datetime, timezone
from sqlalchemy.orm import Session
from tests.conftest import UNKNOWN_STEAM_ID, make_user, make_game


@pytest.mark.asyncio
async def test_give_feedback_like(client: AsyncClient, db: Session):
    """Test giving a like feedback on a recommendation."""
    user = make_user(db, steam_id="12345", name="TestUser")
    game = make_game(db, steam_appid=570, name="Dota 2", genres=["MOBA", "Strategy"])
    
    response = await client.post(
        f"/api/recommendations/{user.steam_id}/feedback",
        json={
            "game_id": game.id,
            "feedback_type": "like",
            "rank_position": 0,
        }
    )
    
    assert response.status_code == 200
    data = response.json()
    assert data["feedback_type"] == "like"
    assert data["game_id"] == game.id
    assert data["user_id"] == user.id
    assert data["removed_at"] is None


@pytest.mark.asyncio
async def test_give_feedback_dislike(client: AsyncClient, db: Session):
    """Test giving a dislike feedback on a recommendation."""
    user = make_user(db, steam_id="12345")
    game = make_game(db, steam_appid=570)
    
    response = await client.post(
        f"/api/recommendations/{user.steam_id}/feedback",
        json={
            "game_id": game.id,
            "feedback_type": "dislike",
        }
    )
    
    assert response.status_code == 200
    data = response.json()
    assert data["feedback_type"] == "dislike"


@pytest.mark.asyncio
async def test_give_feedback_invalid_type(client: AsyncClient, db: Session):
    """Test that invalid feedback types are rejected."""
    user = make_user(db, steam_id="12345")
    game = make_game(db, steam_appid=570)
    
    response = await client.post(
        f"/api/recommendations/{user.steam_id}/feedback",
        json={
            "game_id": game.id,
            "feedback_type": "invalid",
        }
    )
    
    assert response.status_code == 400
    assert "like" in response.json()["detail"] and "dislike" in response.json()["detail"]


@pytest.mark.asyncio
async def test_give_feedback_nonexistent_game(client: AsyncClient, db: Session):
    """Test that feedback on nonexistent game returns 404."""
    user = make_user(db, steam_id="12345")
    
    response = await client.post(
        f"/api/recommendations/{user.steam_id}/feedback",
        json={
            "game_id": 99999,
            "feedback_type": "like",
        }
    )
    
    assert response.status_code == 404
    assert "Game not found" in response.json()["detail"]


@pytest.mark.asyncio
async def test_update_existing_feedback(client: AsyncClient, db: Session):
    """Test that giving feedback twice updates the existing record."""
    user = make_user(db, steam_id="12345")
    game = make_game(db, steam_appid=570)
    
    # First feedback: like
    response1 = await client.post(
        f"/api/recommendations/{user.steam_id}/feedback",
        json={"game_id": game.id, "feedback_type": "like"}
    )
    assert response1.status_code == 200
    feedback_id = response1.json()["id"]
    
    # Second feedback: dislike (should update, not create new)
    response2 = await client.post(
        f"/api/recommendations/{user.steam_id}/feedback",
        json={"game_id": game.id, "feedback_type": "dislike"}
    )
    assert response2.status_code == 200
    assert response2.json()["id"] == feedback_id  # Same record
    assert response2.json()["feedback_type"] == "dislike"


@pytest.mark.asyncio
async def test_remove_feedback(client: AsyncClient, db: Session):
    """Test soft-deleting feedback."""
    user = make_user(db, steam_id="12345")
    game = make_game(db, steam_appid=570)
    
    # Give feedback
    await client.post(
        f"/api/recommendations/{user.steam_id}/feedback",
        json={"game_id": game.id, "feedback_type": "like"}
    )
    
    # Remove it
    response = await client.delete(
        f"/api/recommendations/{user.steam_id}/feedback/{game.id}"
    )
    assert response.status_code == 204
    
    # Verify it's not in active feedback
    history = await client.get(f"/api/recommendations/{user.steam_id}/feedback")
    assert history.status_code == 200
    assert len(history.json()) == 0


@pytest.mark.asyncio
async def test_remove_nonexistent_feedback(client: AsyncClient, db: Session):
    """Test that removing nonexistent feedback returns 404."""
    user = make_user(db, steam_id="12345")
    game = make_game(db, steam_appid=570)
    
    response = await client.delete(
        f"/api/recommendations/{user.steam_id}/feedback/{game.id}"
    )
    
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_get_feedback_history_all(client: AsyncClient, db: Session):
    """Test getting all feedback history."""
    user = make_user(db, steam_id="12345")
    game1 = make_game(db, steam_appid=570, name="Dota 2")
    game2 = make_game(db, steam_appid=730, name="CS:GO")
    
    # Give some feedback
    await client.post(
        f"/api/recommendations/{user.steam_id}/feedback",
        json={"game_id": game1.id, "feedback_type": "like"}
    )
    await client.post(
        f"/api/recommendations/{user.steam_id}/feedback",
        json={"game_id": game2.id, "feedback_type": "dislike"}
    )
    
    # Get history
    response = await client.get(f"/api/recommendations/{user.steam_id}/feedback")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2


@pytest.mark.asyncio
async def test_get_feedback_history_filtered_by_type(client: AsyncClient, db: Session):
    """Test filtering feedback history by type."""
    user = make_user(db, steam_id="12345")
    game1 = make_game(db, steam_appid=570, name="Dota 2")
    game2 = make_game(db, steam_appid=730, name="CS:GO")
    
    # Give mixed feedback
    await client.post(
        f"/api/recommendations/{user.steam_id}/feedback",
        json={"game_id": game1.id, "feedback_type": "like"}
    )
    await client.post(
        f"/api/recommendations/{user.steam_id}/feedback",
        json={"game_id": game2.id, "feedback_type": "dislike"}
    )
    
    # Get only likes
    response = await client.get(f"/api/recommendations/{user.steam_id}/feedback?type=like")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["feedback_type"] == "like"
    
    # Get only dislikes
    response = await client.get(f"/api/recommendations/{user.steam_id}/feedback?type=dislike")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["feedback_type"] == "dislike"


@pytest.mark.asyncio
async def test_get_feedback_stats(client: AsyncClient, db: Session):
    """Test getting aggregated feedback statistics."""
    user = make_user(db, steam_id="12345")
    game1 = make_game(db, steam_appid=570, name="Dota 2", genres=["MOBA", "Strategy"])
    game2 = make_game(db, steam_appid=730, name="CS:GO", genres=["Shooter", "Action"])
    
    # Give feedback
    await client.post(
        f"/api/recommendations/{user.steam_id}/feedback",
        json={"game_id": game1.id, "feedback_type": "like"}
    )
    await client.post(
        f"/api/recommendations/{user.steam_id}/feedback",
        json={"game_id": game2.id, "feedback_type": "dislike"}
    )
    
    # Get stats
    response = await client.get(f"/api/recommendations/{user.steam_id}/feedback/stats")
    assert response.status_code == 200
    data = response.json()
    
    assert data["total_likes"] == 1
    assert data["total_dislikes"] == 1
    assert len(data["liked_genres"]) > 0
    assert len(data["disliked_genres"]) > 0


@pytest.mark.asyncio
async def test_feedback_stats_empty(client: AsyncClient, db: Session):
    """Test feedback stats with no feedback."""
    user = make_user(db, steam_id="12345")
    
    response = await client.get(f"/api/recommendations/{user.steam_id}/feedback/stats")
    assert response.status_code == 200
    data = response.json()
    
    assert data["total_likes"] == 0
    assert data["total_dislikes"] == 0
    assert data["liked_genres"] == []
    assert data["disliked_genres"] == []


@pytest.mark.asyncio
async def test_give_feedback_creates_user_when_missing(client: AsyncClient, db: Session):
    """Session bootstrap: POST feedback succeeds once a Game row exists."""
    from models import User

    assert db.query(User).filter(User.steam_id == UNKNOWN_STEAM_ID).first() is None
    game = make_game(db, steam_appid=570)
    response = await client.post(
        f"/api/recommendations/{UNKNOWN_STEAM_ID}/feedback",
        json={"game_id": game.id, "feedback_type": "like"},
    )
    assert response.status_code == 200
    assert db.query(User).filter(User.steam_id == UNKNOWN_STEAM_ID).first() is not None


@pytest.mark.asyncio
async def test_remove_feedback_404_when_no_row_for_user(client: AsyncClient, db: Session):
    """User is bootstrapped; removing non-existent feedback still 404."""
    game = make_game(db, steam_appid=571)
    response = await client.delete(
        f"/api/recommendations/{UNKNOWN_STEAM_ID}/feedback/{game.id}",
    )
    assert response.status_code == 404
    assert response.json()["detail"] == "Feedback not found"


@pytest.mark.asyncio
async def test_get_feedback_history_empty_before_sync(client: AsyncClient, db: Session):
    from models import User

    assert db.query(User).filter(User.steam_id == UNKNOWN_STEAM_ID).first() is None
    response = await client.get(f"/api/recommendations/{UNKNOWN_STEAM_ID}/feedback")
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.asyncio
async def test_get_feedback_stats_empty_before_sync(client: AsyncClient):
    response = await client.get(f"/api/recommendations/{UNKNOWN_STEAM_ID}/feedback/stats")
    assert response.status_code == 200
    data = response.json()
    assert data["total_likes"] == 0
    assert data["total_dislikes"] == 0
