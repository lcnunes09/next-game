"""
Integration tests for profile API (see specs/enhanced-recommendations.md Phase 1).
"""

import pytest
import json
from httpx import AsyncClient
from sqlalchemy.orm import Session

from models import UserProfile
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


def _seed_library(db: Session, user, count: int) -> None:
    """A realistic-size library: `count` played games across a spread of genres."""
    _seed_library_more(db, user, start=0, count=count)


def _seed_library_more(db: Session, user, start: int, count: int) -> None:
    genres = ["Role-playing (RPG)", "Shooter", "Strategy", "Adventure", "Puzzle"]
    themes = ["Fantasy", "Sci-Fi", "Horror", "Open world"]
    for i in range(start, start + count):
        game = make_game(
            db, steam_appid=1000 + i, name=f"Game {i}",
            genres=[genres[i % len(genres)]], themes=[themes[i % len(themes)]],
        )
        make_user_game(db, user, game, playtime_minutes=60 + i, status="played")


@pytest.mark.asyncio
async def test_taste_preview_does_not_embed_or_load_feedback(
    client: AsyncClient, db: Session, monkeypatch
):
    """The preview only lists inferred genres/themes. Embedding the taste text
    (a model call, and a cold start when the embedder is idle) and reading
    recommendation feedback are for ranking, so the preview must skip both."""
    user = make_user(db)
    _seed_library(db, user, 10)

    from recommender import hybrid

    def _fail(*_args, **_kwargs):
        raise AssertionError("taste-preview must not do ranking-only work")

    monkeypatch.setattr(hybrid, "embed_text", _fail)
    monkeypatch.setattr(hybrid, "_feedback_signals", _fail)

    response = await client.get("/api/profile/taste-preview")
    assert response.status_code == 200
    assert response.json()["has_play_history"] is True


@pytest.mark.asyncio
async def test_taste_preview_matches_the_full_profile(client: AsyncClient, db: Session):
    """Skipping the ranking-only work must not change what the preview shows."""
    from recommender.hybrid import build_user_profile_dict

    user = make_user(db)
    _seed_library(db, user, 25)

    full = build_user_profile_dict(user, db)
    response = await client.get("/api/profile/taste-preview")
    data = response.json()

    assert {g["name"]: g["score"] for g in data["genres"]} == full["genre_prefs"]
    assert {t["name"]: t["score"] for t in data["themes"]} == full["theme_prefs"]
    assert [g["name"] for g in data["genres"] if g["suggested"]] == [
        g for g in full["top_genres"] if full["genre_prefs"][g] > 0
    ]


async def _count_statements(client: AsyncClient) -> list[str]:
    from sqlalchemy import event
    from tests.conftest import test_engine

    statements: list[str] = []

    def _record(_conn, _cursor, statement, *_rest):
        statements.append(statement)

    event.listen(test_engine, "before_cursor_execute", _record)
    try:
        response = await client.get("/api/profile/taste-preview")
    finally:
        event.remove(test_engine, "before_cursor_execute", _record)
    assert response.status_code == 200
    return statements


@pytest.mark.asyncio
async def test_taste_preview_queries_do_not_grow_with_the_library(
    client: AsyncClient, db: Session
):
    """About 260 games must cost the same number of queries as 10 (no
    per-game lookups), and the ranking-only feedback query must not run."""
    user = make_user(db)
    _seed_library(db, user, 10)
    small = await _count_statements(client)

    _seed_library_more(db, user, start=10, count=250)
    large = await _count_statements(client)

    assert len(large) == len(small)
    assert not any("recommendation_feedback" in q for q in large)
