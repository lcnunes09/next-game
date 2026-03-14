"""
Integration tests for review API (Phase 1).
"""

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from models import UserReview
from tests.conftest import make_user, make_game


@pytest.mark.asyncio
async def test_get_reviews_empty(client: AsyncClient, db: Session):
    """Test getting reviews when user has none."""
    user = make_user(db, steam_id="76561198000000001")
    
    response = await client.get(f"/api/reviews/{user.steam_id}")
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.asyncio
async def test_create_review(client: AsyncClient, db: Session):
    """Test creating a new review."""
    user = make_user(db, steam_id="76561198000000002")
    game = make_game(db, steam_appid=570, name="Dota 2")
    
    payload = {
        "game_id": game.id,
        "review_text": "Great game! Love the depth and strategy.",
        "rating": 9,
        "would_recommend": True,
    }
    
    response = await client.post(f"/api/reviews/{user.steam_id}", json=payload)
    assert response.status_code == 200
    
    data = response.json()
    assert data["review_text"] == payload["review_text"]
    assert data["rating"] == 9
    assert data["would_recommend"] is True
    assert data["game_id"] == game.id
    assert "game" in data


@pytest.mark.asyncio
async def test_create_review_duplicate_fails(client: AsyncClient, db: Session):
    """Test that creating duplicate review fails."""
    user = make_user(db, steam_id="76561198000000003")
    game = make_game(db, steam_appid=730, name="CS:GO")
    
    payload = {
        "game_id": game.id,
        "review_text": "First review",
        "rating": 8,
    }
    
    # First review succeeds
    response1 = await client.post(f"/api/reviews/{user.steam_id}", json=payload)
    assert response1.status_code == 200
    
    # Second review fails
    response2 = await client.post(f"/api/reviews/{user.steam_id}", json=payload)
    assert response2.status_code == 400
    assert "already exists" in response2.json()["detail"]


@pytest.mark.asyncio
async def test_create_review_invalid_rating(client: AsyncClient, db: Session):
    """Test that invalid rating is rejected."""
    user = make_user(db, steam_id="76561198000000004")
    game = make_game(db, steam_appid=440, name="TF2")
    
    payload = {
        "game_id": game.id,
        "review_text": "Test review",
        "rating": 15,  # Invalid: must be 1-10
    }
    
    response = await client.post(f"/api/reviews/{user.steam_id}", json=payload)
    assert response.status_code == 400
    assert "Rating must be between 1 and 10" in response.json()["detail"]


@pytest.mark.asyncio
async def test_get_review_for_game(client: AsyncClient, db: Session):
    """Test getting a specific review."""
    user = make_user(db, steam_id="76561198000000005")
    game = make_game(db, steam_appid=271590, name="GTA V")
    
    # Create review
    review = UserReview(
        user_id=user.id,
        game_id=game.id,
        review_text="Amazing open world!",
        rating=10,
        would_recommend=True,
    )
    db.add(review)
    db.commit()
    
    # Get review
    response = await client.get(f"/api/reviews/{user.steam_id}/game/{game.id}")
    assert response.status_code == 200
    
    data = response.json()
    assert data["review_text"] == "Amazing open world!"
    assert data["rating"] == 10


@pytest.mark.asyncio
async def test_update_review(client: AsyncClient, db: Session):
    """Test updating an existing review."""
    user = make_user(db, steam_id="76561198000000006")
    game = make_game(db, steam_appid=292030, name="Witcher 3")
    
    # Create review
    review = UserReview(
        user_id=user.id,
        game_id=game.id,
        review_text="Good game",
        rating=7,
    )
    db.add(review)
    db.commit()
    
    # Update review
    update_payload = {
        "review_text": "Actually, this is amazing!",
        "rating": 10,
        "would_recommend": True,
    }
    
    response = await client.patch(
        f"/api/reviews/{user.steam_id}/game/{game.id}",
        json=update_payload
    )
    assert response.status_code == 200
    
    data = response.json()
    assert data["review_text"] == "Actually, this is amazing!"
    assert data["rating"] == 10
    assert data["would_recommend"] is True


@pytest.mark.asyncio
async def test_delete_review(client: AsyncClient, db: Session):
    """Test deleting a review."""
    user = make_user(db, steam_id="76561198000000007")
    game = make_game(db, steam_appid=220, name="Half-Life 2")
    
    # Create review
    review = UserReview(
        user_id=user.id,
        game_id=game.id,
        review_text="Classic game",
        rating=9,
    )
    db.add(review)
    db.commit()
    
    # Delete review
    response = await client.delete(f"/api/reviews/{user.steam_id}/game/{game.id}")
    assert response.status_code == 200
    assert response.json()["status"] == "deleted"
    
    # Verify deletion
    deleted = db.query(UserReview).filter(
        UserReview.user_id == user.id,
        UserReview.game_id == game.id
    ).first()
    assert deleted is None


@pytest.mark.asyncio
async def test_get_all_reviews(client: AsyncClient, db: Session):
    """Test getting all reviews for a user."""
    user = make_user(db, steam_id="76561198000000008")
    game1 = make_game(db, steam_appid=400, name="Portal")
    game2 = make_game(db, steam_appid=620, name="Portal 2")
    
    # Create multiple reviews
    review1 = UserReview(
        user_id=user.id,
        game_id=game1.id,
        review_text="Mind-bending puzzles",
        rating=10,
    )
    review2 = UserReview(
        user_id=user.id,
        game_id=game2.id,
        review_text="Even better than the first",
        rating=10,
    )
    db.add_all([review1, review2])
    db.commit()
    
    # Get all reviews
    response = await client.get(f"/api/reviews/{user.steam_id}")
    assert response.status_code == 200
    
    reviews = response.json()
    assert len(reviews) == 2
    assert all("game" in r for r in reviews)


@pytest.mark.asyncio
async def test_review_not_found(client: AsyncClient, db: Session):
    """Test 404 when review doesn't exist."""
    user = make_user(db, steam_id="76561198000000009")
    
    response = await client.get(f"/api/reviews/{user.steam_id}/game/99999")
    assert response.status_code == 404
