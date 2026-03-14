"""
Unit tests for master database ingestion logic.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from services.igdb_catalog import ingest_master_database, _fetch_master_batch


@pytest.mark.asyncio
async def test_ingest_master_database_from_scratch(db, redis_client):
    """Test ingestion starts from batch 0 when no progress exists."""
    mock_batch = [
        {
            "id": 1001,
            "name": "Test Game 1",
            "summary": "A test game",
            "genres": [{"name": "Action"}],
            "themes": [{"name": "Fantasy"}],
            "game_modes": [{"name": "Single player"}],
            "rating": 85.0,
            "rating_count": 100,
            "first_release_date": 1262304000,
            "category": 0,
        }
    ]
    
    with patch("services.igdb_catalog._fetch_master_batch", new_callable=AsyncMock) as mock_fetch:
        with patch("services.igdb_catalog._fetch_cover_image_ids", new_callable=AsyncMock, return_value={}):
            # Return one batch, then empty to stop
            mock_fetch.side_effect = [mock_batch, []]
            
            count = await ingest_master_database(db, redis_client)
            
            # Verify started from batch 0
            assert mock_fetch.call_count == 2
            first_call = mock_fetch.call_args_list[0]
            assert first_call[0][0] == 0  # offset = 0
            
            # Verify progress was tracked
            assert redis_client.setex.called
            
            # Verify completion
            progress = redis_client.get("master_db_progress")
            assert progress.decode() == "complete"


@pytest.mark.asyncio
async def test_ingest_master_database_resume_from_last_batch(db, redis_client):
    """Test ingestion resumes from last completed batch."""
    # Set last batch to 5
    redis_client.setex("master_db_last_batch", 3600, "5")
    
    with patch("services.igdb_catalog._fetch_master_batch", new_callable=AsyncMock) as mock_fetch:
        with patch("services.igdb_catalog._fetch_cover_image_ids", new_callable=AsyncMock, return_value={}):
            # Return empty to stop immediately
            mock_fetch.return_value = []
            
            await ingest_master_database(db, redis_client)
            
            # Verify started from batch 6 (last_batch + 1)
            first_call = mock_fetch.call_args_list[0]
            assert first_call[0][0] == 3000  # offset = 6 * 500


@pytest.mark.asyncio
async def test_ingest_master_database_tracks_progress(db, redis_client):
    """Test progress is updated after each batch."""
    mock_batch = [
        {
            "id": 1000 + i,
            "name": f"Game {i}",
            "genres": [{"name": "Action"}],
            "themes": [{"name": "Fantasy"}],
            "game_modes": [{"name": "Single player"}],
            "rating": 80.0,
            "rating_count": 50,
            "first_release_date": 1262304000,
            "category": 0,
        }
        for i in range(10)
    ]
    
    with patch("services.igdb_catalog._fetch_master_batch", new_callable=AsyncMock) as mock_fetch:
        with patch("services.igdb_catalog._fetch_cover_image_ids", new_callable=AsyncMock, return_value={}):
            # Return 2 batches, then empty
            mock_fetch.side_effect = [mock_batch, mock_batch, []]
            
            await ingest_master_database(db, redis_client)
            
            # Verify progress was set multiple times
            setex_calls = [call for call in redis_client.setex.call_args_list if call[0][0] == "master_db_progress"]
            assert len(setex_calls) >= 2  # At least 2 progress updates


@pytest.mark.asyncio
async def test_ingest_master_database_skips_duplicates(db, redis_client):
    """Test ingestion skips games that already exist by igdb_id."""
    from models import Game
    
    # Create existing game
    existing_game = Game(
        igdb_id=1001,
        name="Existing Game",
        genres=["Action"],
        themes=["Fantasy"],
        game_modes=["Single player"]
    )
    db.add(existing_game)
    db.commit()
    
    mock_batch = [
        {
            "id": 1001,  # Same igdb_id as existing
            "name": "Updated Name",
            "genres": [{"name": "Action"}],
            "themes": [{"name": "Fantasy"}],
            "game_modes": [{"name": "Single player"}],
            "rating": 85.0,
            "rating_count": 100,
            "first_release_date": 1262304000,
            "category": 0,
        }
    ]
    
    with patch("services.igdb_catalog._fetch_master_batch", new_callable=AsyncMock) as mock_fetch:
        with patch("services.igdb_catalog._fetch_cover_image_ids", new_callable=AsyncMock, return_value={}):
            mock_fetch.side_effect = [mock_batch, []]
            
            count = await ingest_master_database(db, redis_client)
            
            # Verify no new games added (duplicate skipped)
            assert count == 0
            
            # Verify existing game not modified
            db.refresh(existing_game)
            assert existing_game.name == "Existing Game"


@pytest.mark.asyncio
async def test_fetch_master_batch_applies_quality_filters():
    """Test _fetch_master_batch includes correct IGDB quality filters."""
    with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
        mock_query.return_value = []
        
        await _fetch_master_batch(0, 500)
        
        # Verify query was called
        assert mock_query.called
        query = mock_query.call_args[0][1]
        
        # Verify quality filters in query
        assert "themes != (42)" in query  # No erotic content
        assert "rating >= 60" in query  # Quality threshold (updated to 60)
        assert "rating_count >= 10" in query  # Meaningful sample (updated to 10)
        assert "rating != null" in query  # Must have rating
        assert "cover != null" in query  # Must have cover


@pytest.mark.asyncio
async def test_ingest_master_database_handles_empty_batch_gracefully(db, redis_client):
    """Test ingestion stops gracefully when IGDB returns empty batch."""
    with patch("services.igdb_catalog._fetch_master_batch", new_callable=AsyncMock) as mock_fetch:
        mock_fetch.return_value = []
        
        count = await ingest_master_database(db, redis_client)
        
        # Should complete without error
        assert count == 0
        progress = redis_client.get("master_db_progress")
        assert progress.decode() == "complete"


@pytest.mark.asyncio
async def test_ingest_master_database_cleans_up_unwanted_games_first(db, redis_client):
    """Test ingestion cleans up DLC/adult content before starting."""
    from models import Game
    
    # Create games that should be cleaned up
    dlc_game = Game(igdb_id=2001, name="DLC Game", category=1, genres=["Action"], themes=[], game_modes=[])  # category 1 = DLC
    adult_game = Game(igdb_id=2002, name="Adult Game", genres=["Action"], themes=["Erotic"], game_modes=[])
    no_genres_game = Game(igdb_id=2003, name="No Genres", genres=[], themes=[], game_modes=[])
    
    db.add_all([dlc_game, adult_game, no_genres_game])
    db.commit()
    
    with patch("services.igdb_catalog._fetch_master_batch", new_callable=AsyncMock) as mock_fetch:
        with patch("services.igdb_catalog._fetch_cover_image_ids", new_callable=AsyncMock, return_value={}):
            mock_fetch.return_value = []
            
            await ingest_master_database(db, redis_client)
            
            # Verify unwanted games were deleted
            from models import Game
            remaining_games = db.query(Game).all()
            remaining_ids = [g.igdb_id for g in remaining_games]
            
            assert 2001 not in remaining_ids  # DLC removed
            assert 2002 not in remaining_ids  # Adult removed
            assert 2003 not in remaining_ids  # No genres removed
