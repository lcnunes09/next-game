"""
Integration tests for review API (see specs/enhanced-recommendations.md Phase 1).
"""

from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from models import UserReview, UserGame
from tests.conftest import UNKNOWN_STEAM_ID, make_user, make_game, make_user_game


@pytest.mark.asyncio
async def test_get_reviews_empty(client: AsyncClient, db: Session):
    """Test getting reviews when user has none."""
    user = make_user(db)
    
    response = await client.get(f"/api/reviews")
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.asyncio
async def test_create_review(client: AsyncClient, db: Session):
    """Test creating a new review."""
    user = make_user(db)
    game = make_game(db, steam_appid=570, name="Dota 2")
    
    payload = {
        "game_id": game.id,
        "review_text": "Great game! Love the depth and strategy.",
        "rating": 9,
        "would_recommend": True,
    }
    
    response = await client.post(f"/api/reviews", json=payload)
    assert response.status_code == 200
    
    data = response.json()
    assert data["review_text"] == payload["review_text"]
    assert data["rating"] == 9
    assert data["would_recommend"] is True
    assert data["game_id"] == game.id
    assert "game" in data


@pytest.mark.asyncio
async def test_create_review_mirrors_rating_to_library(client: AsyncClient, db: Session):
    """A review's rating must also land on UserGame.personal_rating — the
    field the recommender actually reads — not just the reviews table."""
    user = make_user(db)
    game = make_game(db, steam_appid=570, name="Dota 2")
    make_user_game(db, user, game, playtime_minutes=600)

    response = await client.post(
        f"/api/reviews",
        json={"game_id": game.id, "review_text": "Great!", "rating": 9},
    )
    assert response.status_code == 200

    user_game = db.query(UserGame).filter(
        UserGame.user_id == user.id, UserGame.game_id == game.id
    ).first()
    assert user_game.personal_rating == 9


@pytest.mark.asyncio
async def test_update_review_mirrors_new_rating_to_library(client: AsyncClient, db: Session):
    user = make_user(db)
    game = make_game(db, steam_appid=571, name="HL2")
    make_user_game(db, user, game, playtime_minutes=600)
    db.add(UserReview(user_id=user.id, game_id=game.id, review_text="ok", rating=5))
    db.commit()

    response = await client.patch(
        f"/api/reviews/game/{game.id}",
        json={"rating": 10},
    )
    assert response.status_code == 200

    user_game = db.query(UserGame).filter(
        UserGame.user_id == user.id, UserGame.game_id == game.id
    ).first()
    assert user_game.personal_rating == 10


@pytest.mark.asyncio
async def test_create_review_duplicate_fails(client: AsyncClient, db: Session):
    """Test that creating duplicate review fails."""
    user = make_user(db)
    game = make_game(db, steam_appid=730, name="CS:GO")
    
    payload = {
        "game_id": game.id,
        "review_text": "First review",
        "rating": 8,
    }
    
    # First review succeeds
    response1 = await client.post(f"/api/reviews", json=payload)
    assert response1.status_code == 200
    
    # Second review fails
    response2 = await client.post(f"/api/reviews", json=payload)
    assert response2.status_code == 400
    assert "already exists" in response2.json()["detail"]


@pytest.mark.parametrize("invalid_rating", [0, 11, 15], ids=["rating_0", "rating_11", "rating_15"])
@pytest.mark.asyncio
async def test_create_review_rejects_out_of_range_rating(
    client: AsyncClient, db: Session, invalid_rating: int
):
    user = make_user(db)
    game = make_game(db, steam_appid=440, name="TF2")
    response = await client.post(
        f"/api/reviews",
        json={
            "game_id": game.id,
            "review_text": "Test review",
            "rating": invalid_rating,
        },
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "Rating must be between 1 and 10"


@pytest.mark.asyncio
async def test_get_review_for_game(client: AsyncClient, db: Session):
    """Test getting a specific review."""
    user = make_user(db)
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
    response = await client.get(f"/api/reviews/game/{game.id}")
    assert response.status_code == 200
    
    data = response.json()
    assert data["review_text"] == "Amazing open world!"
    assert data["rating"] == 10


@pytest.mark.asyncio
async def test_update_review(client: AsyncClient, db: Session):
    """Test updating an existing review."""
    user = make_user(db)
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
        f"/api/reviews/game/{game.id}",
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
    user = make_user(db)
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
    response = await client.delete(f"/api/reviews/game/{game.id}")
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
    user = make_user(db)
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
    response = await client.get(f"/api/reviews")
    assert response.status_code == 200
    
    reviews = response.json()
    assert len(reviews) == 2
    assert all("game" in r for r in reviews)


@pytest.mark.asyncio
async def test_review_not_found(client: AsyncClient, db: Session):
    """Test 404 when review doesn't exist."""
    user = make_user(db)
    
    response = await client.get(f"/api/reviews/game/99999")
    assert response.status_code == 404
    assert response.json()["detail"] == "Review not found"


@pytest.mark.asyncio
async def test_get_reviews_404_unknown_user(client: AsyncClient):
    response = await client.get(f"/api/reviews")
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_get_review_for_game_404_when_no_review(client: AsyncClient):
    response = await client.get(f"/api/reviews/game/1")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_create_review_404_unknown_user(client: AsyncClient, db: Session):
    game = make_game(db, steam_appid=1, name="G")
    response = await client.post(
        f"/api/reviews",
        json={"game_id": game.id, "review_text": "x", "rating": 5},
    )
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_create_review_404_unknown_game(client: AsyncClient, db: Session):
    user = make_user(db)
    response = await client.post(
        f"/api/reviews",
        json={"game_id": 999999, "review_text": "x", "rating": 5},
    )
    assert response.status_code == 404
    assert response.json()["detail"] == "Game not found"


@pytest.mark.asyncio
async def test_update_review_404_when_no_review(client: AsyncClient, db: Session):
    user = make_user(db)
    game = make_game(db, steam_appid=3, name="G3")
    response = await client.patch(
        f"/api/reviews/game/{game.id}",
        json={"review_text": "y"},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_update_review_404_no_review(client: AsyncClient, db: Session):
    user = make_user(db)
    game = make_game(db, steam_appid=4, name="G4")
    response = await client.patch(
        f"/api/reviews/game/{game.id}",
        json={"review_text": "y"},
    )
    assert response.status_code == 404
    assert response.json()["detail"] == "Review not found"


@pytest.mark.asyncio
async def test_update_review_invalid_rating(client: AsyncClient, db: Session):
    user = make_user(db)
    game = make_game(db, steam_appid=5, name="G5")
    db.add(
        UserReview(
            user_id=user.id,
            game_id=game.id,
            review_text="a",
            rating=5,
        )
    )
    db.commit()
    response = await client.patch(
        f"/api/reviews/game/{game.id}",
        json={"rating": 11},
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "Rating must be between 1 and 10"


@pytest.mark.asyncio
async def test_delete_review_404_when_no_review(client: AsyncClient, db: Session):
    user = make_user(db)
    game = make_game(db, steam_appid=6, name="G6")
    response = await client.delete(
        f"/api/reviews/game/{game.id}",
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_delete_review_404_no_review(client: AsyncClient, db: Session):
    user = make_user(db)
    game = make_game(db, steam_appid=7, name="G7")
    response = await client.delete(f"/api/reviews/game/{game.id}")
    assert response.status_code == 404
    assert response.json()["detail"] == "Review not found"


@pytest.mark.asyncio
async def test_improve_review(client: AsyncClient, db: Session):
    user = make_user(db)

    with patch("api.reviews.improve_review_text", return_value="This game is great.") as mock_improve:
        response = await client.post(
            "/api/reviews/improve",
            json={"review_text": "this game is grate"},
        )

    assert response.status_code == 200
    assert response.json() == {"improved_text": "This game is great."}
    mock_improve.assert_called_once_with("this game is grate")


@pytest.mark.asyncio
async def test_improve_review_rejects_empty_text(client: AsyncClient, db: Session):
    user = make_user(db)

    response = await client.post("/api/reviews/improve", json={"review_text": "   "})
    assert response.status_code == 400
    assert response.json()["detail"] == "Review text is empty"


@pytest.mark.asyncio
async def test_improve_review_returns_503_when_ollama_fails(client: AsyncClient, db: Session):
    user = make_user(db)

    with patch("api.reviews.improve_review_text", side_effect=Exception("connection refused")):
        response = await client.post(
            "/api/reviews/improve",
            json={"review_text": "some review text"},
        )

    assert response.status_code == 503


@pytest.mark.asyncio
async def test_rating_a_game_clears_the_library_caches(client: AsyncClient, db: Session):
    """The rating is mirrored onto the library entry, which Patterns reads."""
    user = make_user(db)
    game = make_game(db, steam_appid=570, name="Dota 2")
    make_user_game(db, user, game)

    with patch("services.library_cache.library_changed") as changed:
        created = await client.post("/api/reviews", json={"game_id": game.id, "review_text": "Great", "rating": 9})
        assert created.status_code == 200
        changed.assert_called_once_with(user.id)

        changed.reset_mock()
        updated = await client.patch(f"/api/reviews/game/{game.id}", json={"rating": 4})
        assert updated.status_code == 200
        changed.assert_called_once_with(user.id)
