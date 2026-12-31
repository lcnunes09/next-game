"""
Integration tests for /api/stats/* endpoints.

Tests cover:
- GET /{steam_id} — returns correct aggregated stats
- Redis cache miss path (Redis is not running in test env — graceful fallback)
- Status count accuracy
- Playtime calculation
- Top genres from IGDB data
"""
import json
import pytest
from unittest.mock import patch, MagicMock
from httpx import AsyncClient

from tests.conftest import UNKNOWN_STEAM_ID, make_user, make_game, make_user_game


STEAM_ID = "76561198000000001"


async def test_bootstraps_account_on_first_request(client: AsyncClient):
    """
    A signed session always resolves to an account.

    Identity comes from the session now, so "unknown user" cannot happen the way
    it did when the caller put an arbitrary id in the URL. First contact creates
    the account and returns empty stats.
    """
    response = await client.get(f"/api/stats")
    assert response.status_code == 200
    assert response.json()["total_games"] == 0


async def test_stats_returns_stats_for_user_with_library(client: AsyncClient, db):
    user = make_user(db)
    game = make_game(db, steam_appid=570, name="Dota 2")
    make_user_game(db, user, game, playtime_minutes=600, status="played")
    response = await client.get(f"/api/stats")
    assert response.status_code == 200
    stats = response.json()
    assert stats["total_games"] == 1


async def test_stats_status_counts_accurate(client: AsyncClient, db):
    user = make_user(db)
    games_data = [
        (1, "backlog",   0),
        (2, "playing",   60),
        (3, "played",    1200),
        (4, "paused",    30),
        (5, "abandoned", 15),
    ]
    for appid, status, playtime in games_data:
        game = make_game(db, steam_appid=appid)
        make_user_game(db, user, game, playtime_minutes=playtime, status=status)

    response = await client.get(f"/api/stats")
    assert response.status_code == 200
    stats = response.json()
    assert stats["backlog_count"] == 1
    assert stats["playing_count"] == 1
    assert stats["played_count"] == 1
    assert stats["paused_count"] == 1
    assert stats["abandoned_count"] == 1
    assert stats["total_games"] == 5
    assert stats["playing_count"] == 1
    assert stats["played_count"] == 1
    assert stats["paused_count"] == 1
    assert stats["abandoned_count"] == 1
    assert stats["total_games"] == 5


async def test_stats_total_playtime_in_hours(client: AsyncClient, db):
    user = make_user(db)
    game = make_game(db, steam_appid=570)
    make_user_game(db, user, game, playtime_minutes=120)  # 2 hours
    response = await client.get(f"/api/stats")
    assert response.status_code == 200
    stats = response.json()
    assert stats["total_playtime_hours"] == 2.0


async def test_stats_ignore_hidden_games(client: AsyncClient, db):
    """The library list omits hidden games, so every stat must agree with it."""
    user = make_user(db)
    shown = make_game(db, steam_appid=1, name="Shown", genres=["RPG"])
    hidden = make_game(db, steam_appid=2, name="Hidden", genres=["Puzzle"])
    make_user_game(db, user, shown, playtime_minutes=60, status="played")
    make_user_game(db, user, hidden, playtime_minutes=6000, status="played", hidden=True)

    stats = (await client.get("/api/stats")).json()

    assert stats["total_games"] == 1
    assert stats["played_count"] == 1
    assert stats["total_playtime_hours"] == 1.0
    assert [g["name"] for g in stats["top_played"]] == ["Shown"]
    assert [g["genre"] for g in stats["top_genres"]] == ["RPG"]


async def test_stats_returns_top_played_list(client: AsyncClient, db):
    user = make_user(db)
    for i in range(7):
        game = make_game(db, steam_appid=100 + i, name=f"Game {i}")
        make_user_game(db, user, game, playtime_minutes=(i + 1) * 60)
    response = await client.get(f"/api/stats")
    assert response.status_code == 200
    top_played = response.json()["top_played"]
    assert len(top_played) <= 5


async def test_stats_top_played_carries_the_portrait_cover_url(client: AsyncClient, db):
    """The frontend list needs a real portrait source to render — a
    landscape header_image alone isn't enough (see TopPlayedList)."""
    user = make_user(db)
    game = make_game(db, steam_appid=570, name="Portrait Game", igdb_cover_url="https://images.igdb.com/igdb/image/upload/t_cover_big/co1.jpg")
    make_user_game(db, user, game, playtime_minutes=120)

    response = await client.get(f"/api/stats")

    top_played = response.json()["top_played"]
    assert top_played[0]["igdb_cover_url"] == "https://images.igdb.com/igdb/image/upload/t_cover_big/co1.jpg"


async def test_stats_includes_a_top_played_game_with_no_steam_appid(client: AsyncClient, db):
    """
    Xbox/PSN games have no Steam appid at all. PlayedGameEntry used to
    require steam_appid as a non-optional int, so a non-Steam game landing
    in the top-5-by-playtime list 500'd the whole stats page — reported
    live as "Sync your library to see stats" even though the library was
    fully synced.
    """
    user = make_user(db)
    game = make_game(db, steam_appid=None, name="An Xbox Exclusive")
    make_user_game(db, user, game, playtime_minutes=6000)

    response = await client.get(f"/api/stats")

    assert response.status_code == 200
    top_played = response.json()["top_played"]
    assert len(top_played) == 1
    assert top_played[0]["steam_appid"] is None
    assert top_played[0]["game_id"] == game.id
    assert top_played[0]["name"] == "An Xbox Exclusive"


async def test_stats_top_genres_populated_from_igdb_data(client: AsyncClient, db):
    user = make_user(db)
    game = make_game(db, steam_appid=570, genres=["Action", "RPG"])
    make_user_game(db, user, game)
    response = await client.get(f"/api/stats")
    assert response.status_code == 200
    top_genres = response.json()["top_genres"]
    genre_names = [g["genre"] for g in top_genres]
    assert "Action" in genre_names or "RPG" in genre_names


async def test_stats_graceful_when_redis_unavailable(client: AsyncClient, db):
    """Redis is not running in the test env — should not raise, just skip cache."""
    user = make_user(db)
    response = await client.get(f"/api/stats")
    assert response.status_code == 200


async def test_stats_empty_library_returns_zeros(client: AsyncClient, db):
    make_user(db)
    response = await client.get(f"/api/stats")
    assert response.status_code == 200
    stats = response.json()
    assert stats["total_games"] == 0
    assert stats["total_playtime_hours"] == 0.0
    assert stats["perfect_games"] == 0


async def test_avg_achievement_completion_only_includes_played_games(client: AsyncClient, db):
    """Mean completion excludes never-opened titles (0 playtime), matching Steam-style intent."""
    user = make_user(db)
    g_never = make_game(db, steam_appid=101, name="Never opened")
    g_played = make_game(db, steam_appid=102, name="Played")
    ug_never = make_user_game(db, user, g_never, playtime_minutes=0, status="backlog")
    ug_played = make_user_game(db, user, g_played, playtime_minutes=120, status="playing")
    ug_never.achievement_count = 100
    ug_never.achievement_unlocked = 0
    ug_never.achievement_score = 0.0
    ug_played.achievement_count = 10
    ug_played.achievement_unlocked = 10
    ug_played.achievement_score = 100.0
    db.commit()

    response = await client.get(f"/api/stats")
    assert response.status_code == 200
    assert response.json()["avg_achievement_completion"] == 100.0


async def test_stats_served_from_redis_cache_when_available(client: AsyncClient, db):
    """When Redis has a cached result, the endpoint returns it directly (lines 46-47)."""
    user = make_user(db)

    cached_stats = {
        "total_games": 42,
        "total_playtime_hours": 100.0,
        "avg_playtime_hours": 2.4,
        "library_since_year": None,
        "recently_active_count": 5,
        "played_count": 10,
        "playing_count": 3,
        "backlog_count": 20,
        "paused_count": 5,
        "abandoned_count": 4,
        "total_achievements_unlocked": 300,
        "total_achievements_possible": 500,
        "perfect_games": 2,
        "perfect_games_achievement_count": 80,
        "games_with_achievements": 15,
        "games_no_achievement_system": 10,
        "avg_achievement_completion": 60.0,
        "avg_rarity_score": 45.0,
        "top_played": [],
        "top_played_this_year": [],
        "top_genres": [],
    }

    mock_rc = MagicMock()
    mock_rc.get.return_value = json.dumps(cached_stats)

    with patch("api.stats._get_redis", return_value=mock_rc):
        response = await client.get(f"/api/stats")

    assert response.status_code == 200
    assert response.json()["total_games"] == 42


async def test_stats_get_redis_returns_none_on_import_error():
    """When the redis package raises on import, _get_redis returns None (lines 26-27)."""
    import builtins
    real_import = builtins.__import__

    def broken_import(name, *args, **kwargs):
        if name == "redis":
            raise ImportError("redis not installed")
        return real_import(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=broken_import):
        from api.stats import _get_redis
        result = _get_redis()

    assert result is None


async def test_stats_falls_back_when_redis_get_raises(client: AsyncClient, db):
    """Cache read failure should not break stats — recompute from DB."""
    user = make_user(db)
    game = make_game(db, steam_appid=570)
    make_user_game(db, user, game, playtime_minutes=60)

    mock_rc = MagicMock()
    mock_rc.get.side_effect = ConnectionError("redis read failed")

    with patch("api.stats._get_redis", return_value=mock_rc):
        response = await client.get(f"/api/stats")

    assert response.status_code == 200
    assert response.json()["total_games"] == 1


async def test_stats_falls_back_when_cache_json_invalid(client: AsyncClient, db):
    """Unreadable cache must fall through to a fresh computation, not an error."""
    mock_rc = MagicMock()
    mock_rc.get.return_value = "not-valid-json{{{"

    with patch("api.stats._get_redis", return_value=mock_rc):
        response = await client.get(f"/api/stats")

    assert response.status_code == 200
    assert response.json()["total_games"] == 0


async def test_stats_writes_cache_after_compute(client: AsyncClient, db):
    user = make_user(db)
    game = make_game(db, steam_appid=570)
    make_user_game(db, user, game, playtime_minutes=60)

    mock_rc = MagicMock()
    mock_rc.get.return_value = None

    with patch("api.stats._get_redis", return_value=mock_rc):
        response = await client.get(f"/api/stats")

    assert response.status_code == 200
    mock_rc.setex.assert_called_once()
    args, _kw = mock_rc.setex.call_args
    assert args[0] == f"stats:v8:{user.id}"
    assert args[1] == 300


def test_get_redis_returns_none_when_settings_breaks():
    with patch("config.get_settings", side_effect=RuntimeError("no settings")):
        from api.stats import _get_redis

        assert _get_redis() is None


def test_invalidate_swallows_redis_delete_error():
    mock_rc = MagicMock()
    mock_rc.delete.side_effect = ConnectionError("down")
    with patch("api.stats._get_redis", return_value=mock_rc):
        from api.stats import _invalidate

        _invalidate(1)


# ── GET /api/stats/patterns ─────────────────────────────────────────────

async def test_patterns_returns_every_section_with_honest_no_data_for_a_fresh_account(client: AsyncClient, db):
    make_user(db)
    response = await client.get("/api/stats/patterns")
    assert response.status_code == 200
    data = response.json()
    assert set(data) == {"length_vs_finishing", "shelved_playing", "never_played", "rating_scale", "hours_vs_love", "reality_check", "loyalty_and_era"}
    for section in data.values():
        assert section["status"] == "no_data"
        assert section["headline"] and section["note"]


async def test_patterns_computes_a_real_finding_from_library_rows(client: AsyncClient, db):
    user = make_user(db)
    for i in range(30):
        game = make_game(db, steam_appid=1000 + i, name=f"Owned {i}", genres=["RPG"])
        make_user_game(db, user, game, playtime_minutes=0 if i < 15 else 120)
    response = await client.get("/api/stats/patterns")
    assert response.status_code == 200
    never = response.json()["never_played"]
    assert never["status"] == "found"
    assert never["owned"] == 30 and never["untouched"] == 15
    assert "15 of 30 games (50%)" in never["headline"]


async def test_patterns_served_from_redis_cache_when_available(client: AsyncClient, db):
    make_user(db)
    cached = {
        "length_vs_finishing": {"status": "no_data", "headline": "CACHED", "note": "n", "buckets": []},
        "shelved_playing": {"status": "no_data", "headline": "CACHED", "note": "n", "total_playing": 0, "buckets": [], "top_shelved": []},
        "never_played": {"status": "no_data", "headline": "CACHED", "note": "n", "owned": 0, "untouched": 0, "untouched_pct": None, "by_genre": []},
        "rating_scale": {
            "status": "no_data", "headline": "CACHED", "note": "n", "rated": 0, "histogram": [],
            "vs_critics": {"status": "no_data", "headline": "CACHED", "note": "n", "pairs": 0, "disagreements": []},
        },
        "hours_vs_love": {"status": "no_data", "headline": "CACHED", "note": "n", "rated_played": 0, "groups": [], "run_based": []},
        "reality_check": {"status": "no_data", "headline": "CACHED", "note": "n", "rows": [], "replay": None},
        "loyalty_and_era": {"status": "no_data", "headline": "CACHED", "note": "n", "total_hours": 0, "developers": [], "eras": []},
    }
    mock_rc = MagicMock()
    mock_rc.get.return_value = json.dumps(cached)
    with patch("api.stats._get_redis", return_value=mock_rc):
        response = await client.get("/api/stats/patterns")
    assert response.status_code == 200
    assert response.json()["never_played"]["headline"] == "CACHED"


async def test_patterns_writes_cache_after_compute(client: AsyncClient, db):
    make_user(db)
    mock_rc = MagicMock()
    mock_rc.get.return_value = None
    with patch("api.stats._get_redis", return_value=mock_rc):
        response = await client.get("/api/stats/patterns")
    assert response.status_code == 200
    key, ttl, payload = mock_rc.setex.call_args.args
    assert key.startswith("patterns:v3:")
    assert ttl == 300
    assert "never_played" in payload


def test_invalidate_clears_the_patterns_key_alongside_stats():
    from api.stats import _invalidate
    mock_rc = MagicMock()
    with patch("api.stats._get_redis", return_value=mock_rc):
        _invalidate(7)
    deleted = {call.args[0] for call in mock_rc.delete.call_args_list}
    assert deleted == {"stats:v8:7", "patterns:v3:7"}


async def test_avg_rarity_score_uses_real_unlocked_achievement_rarity(client: AsyncClient, db):
    """avg_rarity_score averages real UserGameAchievement.rarity_pct for unlocked
    rows in non-hidden games, never plain completion %."""
    import platforms
    from models import UserGameAchievement
    from tests.conftest import make_user_game_source

    user = make_user(db)
    shown_game = make_game(db, steam_appid=201, name="Shown")
    hidden_game = make_game(db, steam_appid=202, name="Hidden")
    ug_shown = make_user_game(db, user, shown_game, playtime_minutes=60, status="playing")
    ug_shown.achievement_count = 4
    ug_shown.achievement_unlocked = 2
    ug_shown.achievement_score = 99.0  # must be ignored
    ug_hidden = make_user_game(db, user, hidden_game, playtime_minutes=60, hidden=True)

    src_shown = make_user_game_source(db, ug_shown, platforms.STEAM, platform_game_id="201")
    src_hidden = make_user_game_source(db, ug_hidden, platforms.STEAM, platform_game_id="202")
    db.add_all([
        UserGameAchievement(user_game_source_id=src_shown.id, external_key="A1", unlocked=True, rarity_pct=10.0),
        UserGameAchievement(user_game_source_id=src_shown.id, external_key="A2", unlocked=True, rarity_pct=20.0),
        UserGameAchievement(user_game_source_id=src_shown.id, external_key="A3", unlocked=False, rarity_pct=1.0),
        UserGameAchievement(user_game_source_id=src_shown.id, external_key="A4", unlocked=True, rarity_pct=None),
        UserGameAchievement(user_game_source_id=src_hidden.id, external_key="H1", unlocked=True, rarity_pct=90.0),
    ])
    db.commit()

    response = await client.get("/api/stats")
    assert response.status_code == 200
    assert response.json()["avg_rarity_score"] == 15.0


async def test_avg_rarity_score_defaults_to_zero_without_rarity_data(client: AsyncClient, db):
    user = make_user(db)
    game = make_game(db, steam_appid=301, name="No Rarity")
    ug = make_user_game(db, user, game, playtime_minutes=120, status="played")
    ug.achievement_count = 10
    ug.achievement_unlocked = 10
    ug.achievement_score = 100.0
    db.commit()

    response = await client.get("/api/stats")
    assert response.status_code == 200
    assert response.json()["avg_rarity_score"] == 0.0
