import platforms
from services import sync_state
"""
Integration tests for recommendation feedback endpoints (Phase 0A-v2).
"""
import pytest
from httpx import AsyncClient
from datetime import datetime, timezone
from sqlalchemy.orm import Session
from tests.conftest import DEFAULT_STEAM_ID, UNKNOWN_STEAM_ID, make_user, make_game, make_user_game
from models import UserReview


@pytest.mark.asyncio
async def test_give_feedback_like(client: AsyncClient, db: Session):
    """Test giving a like feedback on a recommendation."""
    user = make_user(db, name="TestUser")
    game = make_game(db, steam_appid=570, name="Dota 2", genres=["MOBA", "Strategy"])
    
    response = await client.post(
        f"/api/recommendations/feedback",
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
    user = make_user(db)
    game = make_game(db, steam_appid=570)
    
    response = await client.post(
        f"/api/recommendations/feedback",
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
    user = make_user(db)
    game = make_game(db, steam_appid=570)
    
    response = await client.post(
        f"/api/recommendations/feedback",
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
    user = make_user(db)
    
    response = await client.post(
        f"/api/recommendations/feedback",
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
    user = make_user(db)
    game = make_game(db, steam_appid=570)
    
    # First feedback: like
    response1 = await client.post(
        f"/api/recommendations/feedback",
        json={"game_id": game.id, "feedback_type": "like"}
    )
    assert response1.status_code == 200
    feedback_id = response1.json()["id"]
    
    # Second feedback: dislike (should update, not create new)
    response2 = await client.post(
        f"/api/recommendations/feedback",
        json={"game_id": game.id, "feedback_type": "dislike"}
    )
    assert response2.status_code == 200
    assert response2.json()["id"] == feedback_id  # Same record
    assert response2.json()["feedback_type"] == "dislike"


@pytest.mark.asyncio
async def test_remove_feedback(client: AsyncClient, db: Session):
    """Test soft-deleting feedback."""
    user = make_user(db)
    game = make_game(db, steam_appid=570)
    
    # Give feedback
    await client.post(
        f"/api/recommendations/feedback",
        json={"game_id": game.id, "feedback_type": "like"}
    )
    
    # Remove it
    response = await client.delete(
        f"/api/recommendations/feedback/{game.id}"
    )
    assert response.status_code == 204
    
    # Verify it's not in active feedback
    history = await client.get(f"/api/recommendations/feedback")
    assert history.status_code == 200
    assert len(history.json()) == 0


@pytest.mark.asyncio
async def test_remove_nonexistent_feedback(client: AsyncClient, db: Session):
    """Test that removing nonexistent feedback returns 404."""
    user = make_user(db)
    game = make_game(db, steam_appid=570)
    
    response = await client.delete(
        f"/api/recommendations/feedback/{game.id}"
    )
    
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_get_feedback_history_all(client: AsyncClient, db: Session):
    """Test getting all feedback history."""
    user = make_user(db)
    game1 = make_game(db, steam_appid=570, name="Dota 2")
    game2 = make_game(db, steam_appid=730, name="CS:GO")
    
    # Give some feedback
    await client.post(
        f"/api/recommendations/feedback",
        json={"game_id": game1.id, "feedback_type": "like"}
    )
    await client.post(
        f"/api/recommendations/feedback",
        json={"game_id": game2.id, "feedback_type": "dislike"}
    )
    
    # Get history
    response = await client.get(f"/api/recommendations/feedback")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2


@pytest.mark.asyncio
async def test_get_feedback_history_filtered_by_type(client: AsyncClient, db: Session):
    """Test filtering feedback history by type."""
    user = make_user(db)
    game1 = make_game(db, steam_appid=570, name="Dota 2")
    game2 = make_game(db, steam_appid=730, name="CS:GO")
    
    # Give mixed feedback
    await client.post(
        f"/api/recommendations/feedback",
        json={"game_id": game1.id, "feedback_type": "like"}
    )
    await client.post(
        f"/api/recommendations/feedback",
        json={"game_id": game2.id, "feedback_type": "dislike"}
    )
    
    # Get only likes
    response = await client.get(f"/api/recommendations/feedback?type=like")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["feedback_type"] == "like"
    
    # Get only dislikes
    response = await client.get(f"/api/recommendations/feedback?type=dislike")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["feedback_type"] == "dislike"


@pytest.mark.asyncio
async def test_get_feedback_stats(client: AsyncClient, db: Session):
    """Test getting aggregated feedback statistics. Two likes and two
    dislikes so a genre clears the net-driver minimum on each side —
    below it, a genre never surfaces at all (see test_taste_profile.py's
    TestNetDriverCounts for that threshold's own dedicated tests)."""
    user = make_user(db)
    liked_games = [make_game(db, steam_appid=570 + i, name=f"Liked {i}", genres=["MOBA", "Strategy"]) for i in range(2)]
    disliked_games = [make_game(db, steam_appid=730 + i, name=f"Disliked {i}", genres=["Shooter", "Action"]) for i in range(2)]

    for g in liked_games:
        await client.post(f"/api/recommendations/feedback", json={"game_id": g.id, "feedback_type": "like"})
    for g in disliked_games:
        await client.post(f"/api/recommendations/feedback", json={"game_id": g.id, "feedback_type": "dislike"})

    response = await client.get(f"/api/recommendations/feedback/stats")
    assert response.status_code == 200
    data = response.json()

    assert data["total_likes"] == 2
    assert data["total_dislikes"] == 2
    assert len(data["liked_genres"]) > 0
    assert len(data["disliked_genres"]) > 0


@pytest.mark.asyncio
async def test_feedback_stats_empty(client: AsyncClient, db: Session):
    """Test feedback stats with no feedback."""
    user = make_user(db)
    
    response = await client.get(f"/api/recommendations/feedback/stats")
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

    assert sync_state.get_by_identity(db, platforms.STEAM, DEFAULT_STEAM_ID) is None
    game = make_game(db, steam_appid=570)
    response = await client.post(
        f"/api/recommendations/feedback",
        json={"game_id": game.id, "feedback_type": "like"},
    )
    assert response.status_code == 200
    assert sync_state.get_by_identity(db, platforms.STEAM, DEFAULT_STEAM_ID) is not None


@pytest.mark.asyncio
async def test_remove_feedback_404_when_no_row_for_user(client: AsyncClient, db: Session):
    """User is bootstrapped; removing non-existent feedback still 404."""
    game = make_game(db, steam_appid=571)
    response = await client.delete(
        f"/api/recommendations/feedback/{game.id}",
    )
    assert response.status_code == 404
    assert response.json()["detail"] == "Feedback not found"


@pytest.mark.asyncio
async def test_get_feedback_history_empty_before_sync(client: AsyncClient, db: Session):
    from models import User

    assert sync_state.get_by_identity(db, platforms.STEAM, DEFAULT_STEAM_ID) is None
    response = await client.get(f"/api/recommendations/feedback")
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.asyncio
async def test_get_feedback_stats_empty_before_sync(client: AsyncClient):
    response = await client.get(f"/api/recommendations/feedback/stats")
    assert response.status_code == 200
    data = response.json()
    assert data["total_likes"] == 0
    assert data["total_dislikes"] == 0


@pytest.mark.asyncio
async def test_get_taste_profile_full_shape(client: AsyncClient, db: Session):
    """The /taste-profile endpoint returns the system's inferred signal
    sections only — explicit feedback (likes/dislikes) and ratings/reviews
    live on their own Feedback History endpoints instead, not duplicated
    here."""
    user = make_user(db)

    response = await client.get(f"/api/recommendations/taste-profile")
    assert response.status_code == 200
    data = response.json()

    assert set(data.keys()) == {"play_history", "questionnaire", "taste_description"}
    assert data["play_history"]["games_considered"] == 0
    assert data["questionnaire"]["completed"] is False
    assert data["taste_description"] is None


@pytest.mark.asyncio
async def test_get_ratings_summary(client: AsyncClient, db: Session):
    user = make_user(db)
    game = make_game(db, steam_appid=570, name="Dota 2")
    make_user_game(db, user, game, personal_rating=8)

    response = await client.get(f"/api/recommendations/ratings/stats")
    assert response.status_code == 200
    data = response.json()

    assert data["rated_count"] == 1
    assert data["avg_rating"] == 8.0


@pytest.mark.asyncio
async def test_get_ratings_list(client: AsyncClient, db: Session):
    user = make_user(db)
    game = make_game(db, steam_appid=570, name="Dota 2")
    make_user_game(db, user, game, personal_rating=8)
    db.add(UserReview(user_id=user.id, game_id=game.id, review_text="Great game", would_recommend=True))
    db.commit()

    response = await client.get(f"/api/recommendations/ratings")
    assert response.status_code == 200
    data = response.json()

    assert len(data) == 1
    assert data[0]["name"] == "Dota 2"
    assert data[0]["personal_rating"] == 8
    assert data[0]["review_text"] == "Great game"


@pytest.mark.asyncio
async def test_feedback_stats_includes_themes_and_no_length_stat(client: AsyncClient, db: Session):
    """A like/dislike verdict is about genre/theme/developer fit, not
    game length — the response has no length-derived field at all. Two
    games per side so the theme clears the net-driver minimum."""
    user = make_user(db)
    liked_games = [make_game(db, steam_appid=570 + i, name=f"Liked {i}", genres=["RPG"], themes=["Fantasy"]) for i in range(2)]
    disliked_games = [make_game(db, steam_appid=572 + i, name=f"Disliked {i}", genres=["Sports"], themes=["Modern"]) for i in range(2)]
    for g in liked_games:
        await client.post(f"/api/recommendations/feedback", json={"game_id": g.id, "feedback_type": "like"})
    for g in disliked_games:
        await client.post(f"/api/recommendations/feedback", json={"game_id": g.id, "feedback_type": "dislike"})

    response = await client.get(f"/api/recommendations/feedback/stats")
    assert response.status_code == 200
    data = response.json()

    assert "avg_liked_length" not in data
    assert data["liked_themes"] == [{"theme": "Fantasy", "count": 2}]
    assert data["disliked_themes"] == [{"theme": "Modern", "count": 2}]
