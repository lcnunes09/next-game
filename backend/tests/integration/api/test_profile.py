"""
Integration tests for profile API (Phase 1).
"""

import pytest
import json
from httpx import AsyncClient
from sqlalchemy.orm import Session

from models import UserProfile, UserGameFeedback
from tests.conftest import make_user, make_game, make_user_game


@pytest.mark.asyncio
async def test_get_profile_creates_if_not_exists(client: AsyncClient, db: Session):
    """Test that GET /profile creates empty profile if it doesn't exist."""
    user = make_user(db)
    
    response = await client.get(f"/api/profile")
    assert response.status_code == 200
    
    data = response.json()
    assert data["user_id"] == user.id
    assert data["questionnaire_responses"] is None
    assert data["taste_description"] is None
    assert data["taste_recency_emphasis"] == 0.0


@pytest.mark.asyncio
async def test_get_questionnaire_definition(client: AsyncClient):
    """Test getting questionnaire definition."""
    response = await client.get("/api/profile/questionnaire")
    assert response.status_code == 200
    
    data = response.json()
    assert "questions" in data
    assert len(data["questions"]) == 8
    
    # Verify structure
    q1 = data["questions"][0]
    assert "id" in q1
    assert "text" in q1
    assert "type" in q1


@pytest.mark.asyncio
async def test_get_taste_preview_no_play_history(client: AsyncClient, db: Session):
    """A fresh user with no played games gets empty, honest preview data —
    the frontend falls back to the static question options in this case."""
    make_user(db)

    response = await client.get("/api/profile/taste-preview")
    assert response.status_code == 200

    data = response.json()
    assert data["has_play_history"] is False
    assert data["genres"] == []
    assert data["themes"] == []


@pytest.mark.asyncio
async def test_get_taste_preview_infers_from_play_history(client: AsyncClient, db: Session):
    """Genres/themes from a favorited, highly-rated, played game are
    suggested; a played-but-abandoned, poorly-rated game's genres are
    surfaced (so the user can still add them) but NOT pre-suggested —
    playtime alone must not imply enjoyment."""
    user = make_user(db)

    loved_game = make_game(
        db, steam_appid=1, name="Loved RPG",
        genres=["Role-playing (RPG)"], themes=["Fantasy"],
    )
    make_user_game(
        db, user, loved_game,
        playtime_minutes=600, status="played", personal_rating=9, is_favorite=True,
    )

    abandoned_game = make_game(
        db, steam_appid=2, name="Abandoned Shooter",
        genres=["Shooter"], themes=["Sci-Fi"],
    )
    make_user_game(
        db, user, abandoned_game,
        playtime_minutes=30, status="abandoned", personal_rating=2,
    )

    response = await client.get("/api/profile/taste-preview")
    assert response.status_code == 200

    data = response.json()
    assert data["has_play_history"] is True

    genres_by_name = {g["name"]: g for g in data["genres"]}
    assert genres_by_name["Role-playing (RPG)"]["suggested"] is True
    assert genres_by_name["Shooter"]["suggested"] is False
    assert genres_by_name["Role-playing (RPG)"]["score"] > genres_by_name["Shooter"]["score"]

    themes_by_name = {t["name"]: t for t in data["themes"]}
    assert themes_by_name["Fantasy"]["suggested"] is True
    assert themes_by_name["Sci-Fi"]["suggested"] is False


@pytest.mark.asyncio
async def test_submit_questionnaire(client: AsyncClient, db: Session):
    """Test submitting questionnaire responses."""
    user = make_user(db)
    
    responses = {
        "q1_gameplay_preference": ["Story-driven and narrative-focused"],
        "q2_game_length": "Medium (5-20 hours) - A good weekend game",
        "q3_difficulty": "Normal - Balanced challenge",
        "q4_multiplayer": "Prefer single-player but open to co-op",
        "q5_genres": ["Action", "RPG", "Adventure"],
        "q6_themes": ["Fantasy", "Sci-Fi"],
        "q7_graphics_importance": 4,
        "q8_replayability": "Sometimes, if I really loved it",
    }
    
    response = await client.post(
        f"/api/profile/questionnaire",
        json=responses
    )
    assert response.status_code == 200
    
    data = response.json()
    assert data["questionnaire_completed_at"] is not None
    
    # Verify stored in DB
    profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    assert profile is not None
    stored_responses = json.loads(profile.questionnaire_responses)
    assert stored_responses["q1_gameplay_preference"] == ["Story-driven and narrative-focused"]
    assert stored_responses["q5_genres"] == ["Action", "RPG", "Adventure"]


@pytest.mark.asyncio
async def test_submit_questionnaire_invalid_responses(client: AsyncClient, db: Session):
    """Test that invalid questionnaire responses are rejected."""
    user = make_user(db)
    
    # Missing required fields
    invalid_responses = {
        "q1_gameplay_preference": ["Story-driven and narrative-focused"],
        # Missing other required fields
    }
    
    response = await client.post(
        f"/api/profile/questionnaire",
        json=invalid_responses
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_update_profile_taste_description(client: AsyncClient, db: Session):
    """Test updating taste description."""
    user = make_user(db)
    
    # Create profile first
    await client.get(f"/api/profile")
    
    # Update taste description
    update_payload = {
        "taste_description": "I love immersive RPGs with deep stories and meaningful choices."
    }
    
    response = await client.patch(
        f"/api/profile",
        json=update_payload
    )
    assert response.status_code == 200
    
    data = response.json()
    assert data["taste_description"] == update_payload["taste_description"]


@pytest.mark.asyncio
async def test_submit_feedback_thumbs_up(client: AsyncClient, db: Session):
    """Test submitting thumbs_up feedback."""
    user = make_user(db)
    game = make_game(db, steam_appid=570, name="Dota 2")
    
    payload = {
        "game_id": game.id,
        "feedback_type": "thumbs_up",
    }
    
    response = await client.post(
        f"/api/profile/feedback",
        json=payload
    )
    assert response.status_code == 200
    
    data = response.json()
    assert data["feedback_type"] == "thumbs_up"
    assert data["game_id"] == game.id


@pytest.mark.asyncio
async def test_submit_feedback_upsert_behavior(client: AsyncClient, db: Session):
    """Test that submitting feedback twice updates existing record."""
    user = make_user(db)
    game = make_game(db, steam_appid=730, name="CS:GO")
    
    # First feedback: thumbs_up
    payload1 = {"game_id": game.id, "feedback_type": "thumbs_up"}
    response1 = await client.post(
        f"/api/profile/feedback",
        json=payload1
    )
    assert response1.status_code == 200
    
    # Second feedback: thumbs_down (should update, not create new)
    payload2 = {"game_id": game.id, "feedback_type": "thumbs_down"}
    response2 = await client.post(
        f"/api/profile/feedback",
        json=payload2
    )
    assert response2.status_code == 200
    
    # Verify only one feedback exists
    feedback_count = db.query(UserGameFeedback).filter(
        UserGameFeedback.user_id == user.id,
        UserGameFeedback.game_id == game.id
    ).count()
    assert feedback_count == 1
    
    # Verify it was updated
    feedback = db.query(UserGameFeedback).filter(
        UserGameFeedback.user_id == user.id,
        UserGameFeedback.game_id == game.id
    ).first()
    assert feedback.feedback_type == "thumbs_down"


@pytest.mark.asyncio
async def test_submit_feedback_invalid_type(client: AsyncClient, db: Session):
    """Test that invalid feedback_type is rejected."""
    user = make_user(db)
    game = make_game(db, steam_appid=440, name="TF2")
    
    payload = {
        "game_id": game.id,
        "feedback_type": "invalid_type",
    }
    
    response = await client.post(
        f"/api/profile/feedback",
        json=payload
    )
    assert response.status_code == 400
    assert "Invalid feedback_type" in response.json()["detail"]


@pytest.mark.asyncio
async def test_get_all_feedback(client: AsyncClient, db: Session):
    """Test getting all feedback for a user."""
    user = make_user(db)
    game1 = make_game(db, steam_appid=400, name="Portal")
    game2 = make_game(db, steam_appid=620, name="Portal 2")
    
    # Create feedback
    feedback1 = UserGameFeedback(
        user_id=user.id,
        game_id=game1.id,
        feedback_type="thumbs_up",
    )
    feedback2 = UserGameFeedback(
        user_id=user.id,
        game_id=game2.id,
        feedback_type="save",
    )
    db.add_all([feedback1, feedback2])
    db.commit()
    
    # Get all feedback
    response = await client.get(f"/api/profile/feedback")
    assert response.status_code == 200
    
    feedback_list = response.json()
    assert len(feedback_list) == 2
    feedback_types = {f["feedback_type"] for f in feedback_list}
    assert feedback_types == {"thumbs_up", "save"}


@pytest.mark.asyncio
async def test_patch_taste_recency_emphasis(client: AsyncClient, db: Session):
    """Test updating taste_recency_emphasis (0–1)."""
    user = make_user(db)
    await client.get(f"/api/profile")
    response = await client.patch(
        f"/api/profile",
        json={"taste_recency_emphasis": 0.45},
    )
    assert response.status_code == 200
    assert response.json()["taste_recency_emphasis"] == 0.45
    profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    assert profile is not None
    assert profile.taste_recency_emphasis == 0.45


@pytest.mark.asyncio
async def test_patch_subscription_preferences(client: AsyncClient, db: Session):
    user = make_user(db)
    await client.get(f"/api/profile")

    response = await client.patch(
        f"/api/profile",
        json={"has_gamepass": True, "gamepass_tier": "ultimate", "has_ps_plus": True},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["has_gamepass"] is True
    assert data["gamepass_tier"] == "ultimate"
    assert data["has_ps_plus"] is True

    profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    assert profile.has_gamepass is True
    assert profile.gamepass_tier == "ultimate"
    assert profile.has_ps_plus is True


@pytest.mark.asyncio
async def test_patch_invalid_gamepass_tier_is_rejected(client: AsyncClient, db: Session):
    make_user(db)
    await client.get(f"/api/profile")

    response = await client.patch(f"/api/profile", json={"gamepass_tier": "premium"})

    assert response.status_code == 400
    assert "gamepass_tier" in response.json()["detail"]


@pytest.mark.asyncio
async def test_update_profile_invalid_json(client: AsyncClient, db: Session):
    """Test that invalid JSON in questionnaire_responses is rejected."""
    user = make_user(db)
    
    payload = {
        "questionnaire_responses": "not valid json{{{",
    }
    
    response = await client.patch(
        f"/api/profile",
        json=payload
    )
    assert response.status_code == 400
    assert "Invalid JSON" in response.json()["detail"]
