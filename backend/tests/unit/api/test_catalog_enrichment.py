"""
Unit tests for catalog enrichment endpoint.
Tests that enrichment only happens when data is missing.
"""
import pytest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch, MagicMock
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from main import app
from database import get_db
from models import Base, User, Game


# In-memory SQLite for testing
SQLALCHEMY_DATABASE_URL = "sqlite:///:memory:"
engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture
def db_session():
    """Create a fresh database for each test."""
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client(db_session):
    """Create a test client with dependency override."""
    def override_get_db():
        try:
            yield db_session
        finally:
            pass
    
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def test_user(db_session):
    """Create a test user."""
    user = User(
        steam_id="76561198010384944",
        display_name="Test User",
        avatar_url="https://example.com/avatar.jpg"
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def game_without_hltb(db_session):
    """Create a game without HLTB data."""
    game = Game(
        steam_appid=123456,
        igdb_id=999,
        name="Test Game Without HLTB",
        header_image="https://example.com/header.jpg",
        hltb_enriched_at=None
    )
    db_session.add(game)
    db_session.commit()
    db_session.refresh(game)
    return game


@pytest.fixture
def game_with_hltb(db_session):
    """Create a game with HLTB data already enriched."""
    game = Game(
        steam_appid=789012,
        igdb_id=888,
        name="Test Game With HLTB",
        header_image="https://example.com/header2.jpg",
        hltb_main=10.5,
        hltb_extra=15.0,
        hltb_completionist=25.0,
        hltb_enriched_at=datetime.now(timezone.utc)
    )
    db_session.add(game)
    db_session.commit()
    db_session.refresh(game)
    return game


@pytest.fixture
def game_without_steam_appid(db_session):
    """Create a catalog game without Steam appid."""
    game = Game(
        steam_appid=None,
        igdb_id=777,
        name="Catalog Game Without Steam",
        header_image="https://example.com/header3.jpg",
        hltb_enriched_at=None
    )
    db_session.add(game)
    db_session.commit()
    db_session.refresh(game)
    return game


class TestCatalogEnrichment:
    """Test catalog enrichment endpoint behavior."""
    
    @patch("api.hltb.enrich_game_hltb")
    def test_enrich_game_without_hltb_data(self, mock_enrich_hltb, client, test_user, game_without_hltb, db_session):
        """Should enrich HLTB data when game doesn't have it."""
        # Mock HLTB enrichment to succeed
        async def mock_enrich(game, db):
            game.hltb_main = 12.0
            game.hltb_extra = 18.0
            game.hltb_completionist = 30.0
            game.hltb_enriched_at = datetime.now(timezone.utc)
            db.commit()
            return True
        
        mock_enrich_hltb.side_effect = mock_enrich
        
        response = client.post(
            f"/api/catalog/{test_user.steam_id}/enrich/{game_without_hltb.id}",
            headers={"Authorization": "Bearer test-secret-key"}
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "enriched"
        assert data["enriched_hltb"] is True
        assert data["game_id"] == game_without_hltb.id
        
        # Verify HLTB enrichment was called
        mock_enrich_hltb.assert_called_once()
    
    @patch("api.hltb.enrich_game_hltb")
    def test_skip_enrichment_when_already_enriched(self, mock_enrich_hltb, client, test_user, game_with_hltb):
        """Should NOT enrich HLTB data when game already has it."""
        response = client.post(
            f"/api/catalog/{test_user.steam_id}/enrich/{game_with_hltb.id}",
            headers={"Authorization": "Bearer test-secret-key"}
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "already_enriched"
        assert data["enriched_hltb"] is False
        assert data["game_id"] == game_with_hltb.id
        
        # Verify HLTB enrichment was NOT called
        mock_enrich_hltb.assert_not_called()
    
    @patch("api.igdb.igdb_query")
    @patch("api.hltb.enrich_game_hltb")
    def test_enrich_steam_appid_when_missing(self, mock_enrich_hltb, mock_igdb_query, client, test_user, game_without_steam_appid, db_session):
        """Should fetch Steam appid from IGDB when missing."""
        # Mock IGDB response with Steam appid
        mock_igdb_query.return_value = [
            {
                "id": 777,
                "external_games": [
                    {"category": 1, "uid": "123456"}  # category 1 = Steam
                ]
            }
        ]
        
        # Mock HLTB enrichment
        async def mock_enrich(game, db):
            game.hltb_enriched_at = datetime.now(timezone.utc)
            db.commit()
            return True
        
        mock_enrich_hltb.side_effect = mock_enrich
        
        response = client.post(
            f"/api/catalog/{test_user.steam_id}/enrich/{game_without_steam_appid.id}",
            headers={"Authorization": "Bearer test-secret-key"}
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["enriched_steam"] is True
        assert data["steam_appid"] == 123456
        
        # Verify the game was updated in the database
        db_session.refresh(game_without_steam_appid)
        assert game_without_steam_appid.steam_appid == 123456
    
    @patch("api.igdb.igdb_query")
    def test_skip_steam_enrichment_when_already_present(self, mock_igdb_query, client, test_user, game_with_hltb):
        """Should NOT fetch Steam appid when game already has it."""
        response = client.post(
            f"/api/catalog/{test_user.steam_id}/enrich/{game_with_hltb.id}",
            headers={"Authorization": "Bearer test-secret-key"}
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["enriched_steam"] is False
        
        # Verify IGDB was NOT called
        mock_igdb_query.assert_not_called()
    
    def test_enrich_nonexistent_game(self, client, test_user):
        """Should return not_found for nonexistent game."""
        response = client.post(
            f"/api/catalog/{test_user.steam_id}/enrich/99999",
            headers={"Authorization": "Bearer test-secret-key"}
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "not_found"
        assert data["game_id"] == 99999
    
    def test_enrich_requires_authentication(self, client, test_user, game_without_hltb):
        """Should require API key authentication."""
        response = client.post(
            f"/api/catalog/{test_user.steam_id}/enrich/{game_without_hltb.id}"
        )
        
        assert response.status_code == 401
