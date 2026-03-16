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
from datetime import datetime, UTC
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Add backend to path so we can import models
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from models import Base, User, Game, UserGame, Recommendation
from config import get_settings

# Test user credentials (known, deterministic)
TEST_STEAM_ID = "76561198000000000"  # Fake Steam ID for testing
TEST_DISPLAY_NAME = "E2E Test User"
TEST_AVATAR_URL = "https://avatars.steamstatic.com/test.jpg"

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

def seed_test_data():
    """Seed test database with known data for E2E tests."""
    engine = get_test_engine()
    
    # Create all tables
    Base.metadata.create_all(engine)
    
    Session = sessionmaker(bind=engine)
    session = Session()
    
    try:
        # Clear existing test data
        session.query(Recommendation).filter(Recommendation.user_id == 1).delete()
        session.query(UserGame).filter(UserGame.user_id == 1).delete()
        session.query(User).filter(User.steam_id == TEST_STEAM_ID).delete()
        session.commit()
        
        # Create test user
        user = User(
            steam_id=TEST_STEAM_ID,
            display_name=TEST_DISPLAY_NAME,
            avatar_url=TEST_AVATAR_URL,
            last_sync_at=datetime.now(UTC)
        )
        session.add(user)
        session.flush()  # Get user.id
        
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
                "igdb_slug": "dota-2",
            },
            {
                "steam_appid": 1091500,  # Cyberpunk 2077
                "name": "Cyberpunk 2077",
                "header_image": "https://cdn.akamai.steamstatic.com/steam/apps/1091500/header.jpg",
                "genres": ["RPG", "Action"],
                "themes": ["Sci-Fi", "Open World"],
                "game_modes": ["Single Player"],
                "igdb_rating": 78.0,
                "igdb_slug": "cyberpunk-2077",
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
                "igdb_slug": "elden-ring",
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
                "igdb_slug": "the-witcher-3-wild-hunt",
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
                "igdb_slug": "red-dead-redemption-2",
                "hltb_main": 50.0,
                "hltb_completionist": 181.0,
            },
        ]
        
        for game_data in games_data:
            game = Game(**game_data)
            session.add(game)
        
        session.flush()  # Get game IDs
        
        # Create user_games (library entries)
        # First 3 games are in library with playtime
        user_games_data = [
            {
                "user_id": user.id,
                "game_id": 1,  # Dota 2
                "playtime_minutes": 12000,  # 200 hours
                "status": "played",
                "achievements_unlocked": 50,
                "achievements_total": 100,
            },
            {
                "user_id": user.id,
                "game_id": 2,  # Cyberpunk 2077
                "playtime_minutes": 3000,  # 50 hours
                "status": "playing",
                "achievements_unlocked": 20,
                "achievements_total": 50,
            },
            {
                "user_id": user.id,
                "game_id": 3,  # Elden Ring
                "playtime_minutes": 600,  # 10 hours
                "status": "backlog",
                "achievements_unlocked": 5,
                "achievements_total": 42,
            },
        ]
        
        for ug_data in user_games_data:
            user_game = UserGame(**ug_data)
            session.add(user_game)
        
        # Create recommendations (last 2 games are recommended)
        recommendations_data = [
            {
                "user_id": user.id,
                "game_id": 4,  # The Witcher 3
                "score": 0.92,
                "content_score": 0.88,
                "explanation_text": "Based on your love for open-world RPGs like Cyberpunk 2077 and Elden Ring, The Witcher 3 is a perfect match. It features a rich fantasy world, deep storytelling, and engaging combat.",
            },
            {
                "user_id": user.id,
                "game_id": 5,  # Red Dead Redemption 2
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
        session.query(Recommendation).filter(Recommendation.user_id == 1).delete()
        session.query(UserGame).filter(UserGame.user_id == 1).delete()
        session.query(User).filter(User.steam_id == TEST_STEAM_ID).delete()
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
