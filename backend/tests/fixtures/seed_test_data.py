"""
Test data seeding script for E2E tests.

This script creates a test user with a known library and recommendations
in a dedicated test database. It should be run before E2E tests to ensure
consistent, predictable data.

Usage:
    python -m tests.fixtures.seed_test_data

Environment:
    Requires TEST_DATABASE_URL to be set, pointing to a dedicated test database.
    Never run this against production or development databases.
"""
import os
import sys
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Add backend to path so we can import models
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

import platforms
from models import Base, User, Game, UserGame, Recommendation, PlatformAccount
from services import sync_state
from config import get_settings

# Test user credentials (known, deterministic)
TEST_STEAM_ID = "76561198000000000"  # Fake Steam ID for testing
TEST_DISPLAY_NAME = "E2E Test User"
TEST_AVATAR_URL = "https://avatars.steamstatic.com/test.jpg"
# steam_appid has a unique constraint (models.Game) — reseeding must clear
# these exact rows too, or a second run fails outright instead of resetting
# to a known state, the same idempotency the user/library/rec cleanup below
# already assumes.
TEST_GAME_STEAM_APPIDS = [570, 1091500, 1245620, 292030, 1174180]

def get_test_engine():
    """Get SQLAlchemy engine for test database."""
    test_db_url = os.getenv("TEST_DATABASE_URL")
    if not test_db_url:
        raise ValueError(
            "TEST_DATABASE_URL environment variable must be set. "
            "Never run E2E data seeding against production or development databases."
        )
    
    if "test" not in test_db_url.lower():
        raise ValueError(
            f"TEST_DATABASE_URL must contain 'test' in the name for safety. "
            f"Got: {test_db_url}"
        )
    
    return create_engine(test_db_url)

def _existing_test_user_id(session):
    """Identity now lives on PlatformAccount, not a User.steam_id column
    (see models.User's own comment) — resolve the seeded user's id the same
    way the app does everywhere else, via services.sync_state."""
    account = sync_state.get_by_identity(session, platforms.STEAM, TEST_STEAM_ID)
    return account.user_id if account else None

def seed_test_data():
    """Seed test database with known data for E2E tests."""
    engine = get_test_engine()
    
    # Create all tables
    Base.metadata.create_all(engine)
    
    Session = sessionmaker(bind=engine)
    session = Session()
    
    try:
        # Clear existing test data — makes reseeding idempotent instead of
        # failing on the steam_appid/PlatformAccount unique constraints a
        # second run would otherwise hit.
        existing_user_id = _existing_test_user_id(session)
        if existing_user_id is not None:
            session.query(Recommendation).filter(Recommendation.user_id == existing_user_id).delete()
            session.query(UserGame).filter(UserGame.user_id == existing_user_id).delete()
            # Bulk .delete() doesn't fire ORM cascades — PlatformAccount
            # must go before User explicitly, or the FK delete below fails.
            session.query(PlatformAccount).filter(PlatformAccount.user_id == existing_user_id).delete()
            session.query(User).filter(User.id == existing_user_id).delete()
        session.query(Game).filter(Game.steam_appid.in_(TEST_GAME_STEAM_APPIDS)).delete(synchronize_session=False)
        session.commit()

        # Create test user — identity (Steam id) lives on PlatformAccount,
        # linked via sync_state.ensure_account, the same path every real
        # sign-in and tests/conftest.py's own make_user() already use.
        user = User(display_name=TEST_DISPLAY_NAME, avatar_url=TEST_AVATAR_URL, profile_url="")
        session.add(user)
        session.flush()  # Get user.id
        sync_state.ensure_account(
            session, user, platforms.STEAM, TEST_STEAM_ID, display_name=TEST_DISPLAY_NAME
        )
        
        # Create test games
        games_data = [
            {
                "steam_appid": 570,  # Dota 2
                "name": "Dota 2",
                "header_image": "https://cdn.akamai.steamstatic.com/steam/apps/570/header.jpg",
                "genres": ["Action", "Free to Play", "Strategy"],
                "themes": ["Fantasy"],
                "game_modes": ["Multiplayer"],
                "igdb_rating": 85.0,
            },
            {
                "steam_appid": 1091500,  # Cyberpunk 2077
                "name": "Cyberpunk 2077",
                "header_image": "https://cdn.akamai.steamstatic.com/steam/apps/1091500/header.jpg",
                "genres": ["RPG", "Action"],
                "themes": ["Sci-Fi", "Open World"],
                "game_modes": ["Single Player"],
                "igdb_rating": 78.0,
                "hltb_main": 25.0,
                "hltb_completionist": 103.0,
            },
            {
                "steam_appid": 1245620,  # Elden Ring
                "name": "Elden Ring",
                "header_image": "https://cdn.akamai.steamstatic.com/steam/apps/1245620/header.jpg",
                "genres": ["RPG", "Action"],
                "themes": ["Fantasy", "Open World"],
                "game_modes": ["Single Player", "Multiplayer"],
                "igdb_rating": 93.0,
                "hltb_main": 53.0,
                "hltb_completionist": 133.0,
            },
            {
                "steam_appid": 292030,  # The Witcher 3
                "name": "The Witcher 3: Wild Hunt",
                "header_image": "https://cdn.akamai.steamstatic.com/steam/apps/292030/header.jpg",
                "genres": ["RPG", "Action"],
                "themes": ["Fantasy", "Open World"],
                "game_modes": ["Single Player"],
                "igdb_rating": 92.0,
                "hltb_main": 51.0,
                "hltb_completionist": 173.0,
            },
            {
                "steam_appid": 1174180,  # Red Dead Redemption 2
                "name": "Red Dead Redemption 2",
                "header_image": "https://cdn.akamai.steamstatic.com/steam/apps/1174180/header.jpg",
                "genres": ["Action", "Adventure"],
                "themes": ["Western", "Open World"],
                "game_modes": ["Single Player", "Multiplayer"],
                "igdb_rating": 93.0,
                "hltb_main": 50.0,
                "hltb_completionist": 181.0,
            },
        ]
        
        # Real inserted ids, not assumed positions — a fresh auto-increment
        # sequence does NOT reset on DELETE (only TRUNCATE does), so a
        # second seed run allocates new ids past whatever the first run
        # used. Hardcoding game_id 1-5 here worked only ever once.
        created_games = [Game(**game_data) for game_data in games_data]
        for game in created_games:
            session.add(game)
        session.flush()  # Get game IDs
        dota2, cyberpunk, elden_ring, witcher3, rdr2 = created_games

        # Create user_games (library entries)
        # First 3 games are in library with playtime
        user_games_data = [
            {
                "user_id": user.id,
                "game_id": dota2.id,
                "playtime_minutes": 12000,  # 200 hours
                "status": "played",
                "achievement_unlocked": 50,
                "achievement_count": 100,
            },
            {
                "user_id": user.id,
                "game_id": cyberpunk.id,
                "playtime_minutes": 3000,  # 50 hours
                "status": "playing",
                "achievement_unlocked": 20,
                "achievement_count": 50,
            },
            {
                "user_id": user.id,
                "game_id": elden_ring.id,
                "playtime_minutes": 600,  # 10 hours
                "status": "backlog",
                "achievement_unlocked": 5,
                "achievement_count": 42,
            },
        ]
        
        for ug_data in user_games_data:
            user_game = UserGame(**ug_data)
            session.add(user_game)
        
        # Create recommendations (last 2 games are recommended)
        recommendations_data = [
            {
                "user_id": user.id,
                "game_id": witcher3.id,
                "score": 0.92,
                "content_score": 0.88,
                "explanation_text": "Based on your love for open-world RPGs like Cyberpunk 2077 and Elden Ring, The Witcher 3 is a perfect match. It features a rich fantasy world, deep storytelling, and engaging combat.",
            },
            {
                "user_id": user.id,
                "game_id": rdr2.id,
                "score": 0.85,
                "content_score": 0.82,
                "explanation_text": "If you enjoyed the open-world exploration in Elden Ring, Red Dead Redemption 2 offers a similarly immersive experience with a stunning Western setting and compelling narrative.",
            },
        ]
        
        for rec_data in recommendations_data:
            recommendation = Recommendation(**rec_data)
            session.add(recommendation)
        
        session.commit()
        
        print(f"✅ Test data seeded successfully!")
        print(f"   Test user: {TEST_STEAM_ID} ({TEST_DISPLAY_NAME})")
        print(f"   Library games: {len(user_games_data)}")
        print(f"   Recommendations: {len(recommendations_data)}")
        
    except Exception as e:
        session.rollback()
        print(f"❌ Error seeding test data: {e}")
        raise
    finally:
        session.close()

def clean_test_data():
    """Clean all test data from database."""
    engine = get_test_engine()
    Session = sessionmaker(bind=engine)
    session = Session()
    
    try:
        existing_user_id = _existing_test_user_id(session)
        if existing_user_id is not None:
            session.query(Recommendation).filter(Recommendation.user_id == existing_user_id).delete()
            session.query(UserGame).filter(UserGame.user_id == existing_user_id).delete()
            # Bulk .delete() doesn't fire ORM cascades — PlatformAccount
            # must go before User explicitly, or the FK delete below fails.
            session.query(PlatformAccount).filter(PlatformAccount.user_id == existing_user_id).delete()
            session.query(User).filter(User.id == existing_user_id).delete()
        session.query(Game).filter(Game.steam_appid.in_(TEST_GAME_STEAM_APPIDS)).delete(synchronize_session=False)
        session.commit()
        print("✅ Test data cleaned successfully!")
    except Exception as e:
        session.rollback()
        print(f"❌ Error cleaning test data: {e}")
        raise
    finally:
        session.close()

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="Seed or clean E2E test data")
    parser.add_argument(
        "action",
        choices=["seed", "clean"],
        help="Action to perform: seed (create test data) or clean (remove test data)"
    )
    
    args = parser.parse_args()
    
    if args.action == "seed":
        seed_test_data()
    elif args.action == "clean":
        clean_test_data()
