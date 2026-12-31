"""
Unit tests for api/steam.py

Tests cover:
- upsert_user:  creates a new user or updates an existing one
- upsert_game:  creates a new game or updates an existing one
- compute_auto_status: pure status rules (playtime, achievements, last-played signal)
- upsert_user_game: persists Steam row + wires payloads into compute_auto_status
- fetch_owned_games:    HTTP client mocked via respx
- fetch_player_summary: HTTP client mocked via respx
- fetch_achievements:   HTTP client mocked via respx (success, rate-limit 429, network error)
- steam_web rate budget: bucket/lane per call, shared 429 back-off, call stats
"""
import pytest
import respx
import httpx
from unittest.mock import patch, AsyncMock

from services import sync_state
from services.rate_limiter import Lane, RateLimitTimeout
from tests.conftest import make_user, make_game, make_user_game
from api.steam import (
    upsert_user,
    upsert_game,
    upsert_user_game,
    compute_auto_status,
    fetch_owned_games,
    fetch_player_summary,
    fetch_achievements,
    fetch_achievement_schema,
    fetch_achievement_detail,
    SteamCallStats,
    STEAM_API_BASE,
)


STEAM_ID = "76561198000000001"


@pytest.fixture(autouse=True)
def _no_real_retry_wait():
    """A retry waits for its backoff or the stated time; nothing here waits for real."""
    with patch("api.steam._sleep", new=AsyncMock()):
        yield


# ── upsert_user ───────────────────────────────────────────────────────────────

class TestUpsertUser:
    def test_creates_new_user(self, db):
        from models import User
        profile = {"personaname": "NewGamer", "avatarfull": "http://img", "profileurl": "http://profile"}
        user = upsert_user(db, STEAM_ID, profile)
        assert sync_state.steam_id_for(db, user) == STEAM_ID
        assert user.display_name == "NewGamer"
        assert sync_state.get_by_identity(db, "steam", STEAM_ID) is not None

    def test_updates_existing_user(self, db):
        existing = make_user(db, steam_id=STEAM_ID, name="OldName")
        profile = {"personaname": "NewName", "avatarfull": "http://newimg", "profileurl": "http://newprofile"}
        updated = upsert_user(db, STEAM_ID, profile)
        assert updated.id == existing.id
        assert updated.display_name == "NewName"
        assert updated.avatar_url == "http://newimg"


# ── upsert_game ───────────────────────────────────────────────────────────────

class TestUpsertGame:
    def test_creates_new_game(self, db):
        from models import Game
        steam_game = {"appid": 730, "name": "CS2", "img_icon_url": "abc123"}
        game = upsert_game(db, steam_game)
        assert game.steam_appid == 730
        assert game.name == "CS2"
        assert db.query(Game).filter(Game.steam_appid == 730).count() == 1

    def test_updates_existing_game_name(self, db):
        existing = make_game(db, steam_appid=730, name="CS:GO")
        steam_game = {"appid": 730, "name": "CS2"}
        updated = upsert_game(db, steam_game)
        assert updated.id == existing.id
        assert updated.name == "CS2"

    def test_a_confirmed_igdb_match_keeps_its_name_on_resync(self, db):
        """Once IGDB has matched an edition-specific catalog entry, Steam's
        own store name must not silently override it on every sync (see
        psn_sync.py's upsert_game for the confirmed real-account case)."""
        make_game(db, steam_appid=730, name="Portal: Definitive Edition", igdb_id=12345)
        steam_game = {"appid": 730, "name": "Portal"}
        updated = upsert_game(db, steam_game)
        assert updated.name == "Portal: Definitive Edition"

    def test_sets_header_image_url(self, db):
        steam_game = {"appid": 400, "name": "Portal"}
        game = upsert_game(db, steam_game)
        assert "400" in game.header_image
        assert game.header_image.startswith("https://")

    def test_sets_capsule_image_when_icon_url_present(self, db):
        steam_game = {"appid": 400, "name": "Portal", "img_icon_url": "icon_hash"}
        game = upsert_game(db, steam_game)
        assert game.capsule_image is not None
        assert "icon_hash" in game.capsule_image

    def test_creating_a_new_game_writes_a_platform_ref(self, db):
        """Xbox and PSN sync both record a game_platform_refs row when they
        create a game; Steam's own upsert_game silently skipped it, so a
        freshly synced Steam game had a steam_appid but no matching ref —
        the drift game_merge.py's _platform_ids() has to compensate for."""
        from models import GamePlatformRef

        steam_game = {"appid": 730, "name": "CS2"}
        game = upsert_game(db, steam_game)

        ref = db.query(GamePlatformRef).filter_by(platform="steam", platform_game_id="730").one()
        assert ref.game_id == game.id

    def test_re_upserting_an_existing_game_does_not_duplicate_the_ref(self, db):
        from models import GamePlatformRef

        steam_game = {"appid": 730, "name": "CS2"}
        upsert_game(db, steam_game)
        upsert_game(db, {"appid": 730, "name": "CS2 renamed"})

        assert db.query(GamePlatformRef).filter_by(platform="steam", platform_game_id="730").count() == 1

    def test_does_not_commit_the_transaction(self, db):
        """A per-game commit here meant ~1 round-trip commit per owned game
        during a library sync. The caller (api/library.py's sync loop) now
        owns committing, in batches — this must only flush."""
        with patch.object(db, "commit") as mock_commit:
            game = upsert_game(db, {"appid": 730, "name": "CS2"})
        mock_commit.assert_not_called()
        # Still visible within the (uncommitted) transaction — flush, not a
        # no-op — so the caller can immediately use the returned row.
        assert game.id is not None


# ── compute_auto_status ───────────────────────────────────────────────────────


class TestComputeAutoStatus:
    @pytest.mark.parametrize(
        (
            "minutes",
            "ach_total",
            "ach_unlocked",
            "ach_score",
            "has_last_played_signal",
            "expected",
        ),
        [
            (60, 0, 0, 0.0, False, "playing"),
            (60, 20, 10, 50.0, False, "playing"),
            (60, 50, 50, 100.0, False, "played"),
            (0, 0, 0, 0.0, False, "backlog"),
            (0, 0, 0, 0.0, True, "playing"),
            (0, 46, 12, 26.09, False, "playing"),
            (0, 10, 10, 100.0, False, "played"),
            (0, 20, 0, 0.0, False, "backlog"),
            (0, 20, 0, 0.0, True, "playing"),
        ],
    )
    def test_derives_status(
        self,
        minutes: int,
        ach_total: int,
        ach_unlocked: int,
        ach_score: float,
        has_last_played_signal: bool,
        expected: str,
    ):
        assert (
            compute_auto_status(
                minutes,
                ach_total,
                ach_unlocked,
                ach_score,
                has_last_played_signal=has_last_played_signal,
            )
            == expected
        )


# ── upsert_user_game ──────────────────────────────────────────────────────────

class TestUpsertUserGame:
    async def test_creates_new_user_game(self, db):
        from models import UserGame
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        steam_game = {"appid": 570, "playtime_forever": 0, "playtime_2weeks": 0}
        achievements = {"total": 0, "unlocked": 0, "score": 0.0}

        ug = await upsert_user_game(db, user, game, steam_game, achievements)
        assert ug.user_id == user.id
        assert ug.game_id == game.id
        assert db.query(UserGame).filter(UserGame.user_id == user.id).count() == 1

    async def test_does_not_commit_the_transaction(self, db):
        """Same reasoning as upsert_game's own version of this test — the
        sync loop that calls this now owns committing, in batches."""
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        steam_game = {"appid": 570, "playtime_forever": 0, "playtime_2weeks": 0}
        achievements = {"total": 0, "unlocked": 0, "score": 0.0}

        with patch.object(db, "commit") as mock_commit:
            ug = await upsert_user_game(db, user, game, steam_game, achievements)
        mock_commit.assert_not_called()
        assert ug.id is not None

    @pytest.mark.parametrize(
        ("steam_game", "achievements", "expected_status"),
        [
            (
                {"appid": 570, "playtime_forever": 0},
                {"total": 0, "unlocked": 0, "score": 0.0},
                "backlog",
            ),
            (
                {"appid": 400, "playtime_forever": 0, "rtime_last_played": 1700000000},
                {"total": 0, "unlocked": 0, "score": 0.0},
                "playing",
            ),
            (
                {"appid": 646570, "playtime_forever": 0},
                {"total": 46, "unlocked": 12, "score": 26.09},
                "playing",
            ),
        ],
        ids=["no_playtime_no_signal", "rtime_only", "zero_playtime_achievements"],
    )
    async def test_status_matches_compute_auto_status(
        self, db, steam_game: dict, achievements: dict, expected_status: str
    ):
        """Wiring: GetOwnedGames row + achievement payload → same outcome as compute_auto_status."""
        user = make_user(db)
        game = make_game(db, steam_appid=steam_game["appid"])
        ug = await upsert_user_game(db, user, game, steam_game, achievements)
        assert ug.status == expected_status

    async def test_locked_status_not_overwritten(self, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        existing_ug = make_user_game(db, user, game, status="abandoned", status_locked=True)

        steam_game = {"appid": 570, "playtime_forever": 0}
        achievements = {"total": 0, "unlocked": 0, "score": 0.0}
        ug = await upsert_user_game(db, user, game, steam_game, achievements)
        assert ug.status == "abandoned"

    async def test_sets_last_played_from_rtime(self, db):
        from datetime import datetime
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        steam_game = {"appid": 570, "playtime_forever": 60, "rtime_last_played": 1700000000}
        achievements = {"total": 0, "unlocked": 0, "score": 0.0}

        ug = await upsert_user_game(db, user, game, steam_game, achievements)
        assert ug.last_played is not None

    async def test_recent_fallback_does_not_write_the_sync_day_as_last_played(self, db):
        """A game found only by GetRecentlyPlayedGames has no real last-played
        time, so the sync day must not be stored as one
        (specs/year-wrap-up-truthful-data.md, Steam fallback item)."""
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        steam_game = {"appid": 570, "playtime_forever": 60, "playtime_2weeks": 30, "_from_recent_api": True}
        achievements = {"total": 0, "unlocked": 0, "score": 0.0}

        ug = await upsert_user_game(db, user, game, steam_game, achievements)
        assert ug.last_played is None
        assert ug.sources[0].last_played is None
        assert ug.sources[0].platform_extra["playtime_2weeks"] == 30

    async def test_preserves_achievements_when_none(self, db):
        """API failure / ambiguous Steam response must not zero out existing stats.

        Achievements live on the platform source now, so this seeds them the way
        a real sync would — by syncing once with them — then syncs again without.
        """
        user = make_user(db)
        game = make_game(db, steam_appid=570)

        await upsert_user_game(
            db, user, game,
            {"appid": 570, "playtime_forever": 60},
            {"total": 40, "unlocked": 10, "score": 25.0},
        )

        steam_game = {"appid": 570, "playtime_forever": 90}
        ug = await upsert_user_game(db, user, game, steam_game, None)
        db.refresh(ug)
        assert ug.achievement_count == 40
        assert ug.achievement_unlocked == 10
        assert abs(ug.achievement_score - 25.0) < 0.01
        assert ug.status == compute_auto_status(
            90, 40, 10, 25.0, has_last_played_signal=False
        )


# ── fetch_owned_games ─────────────────────────────────────────────────────────

class TestFetchOwnedGames:
    @respx.mock
    async def test_returns_games_list(self):
        url = f"{STEAM_API_BASE}/IPlayerService/GetOwnedGames/v0001/"
        respx.get(url).mock(return_value=httpx.Response(200, json={
            "response": {
                "games": [
                    {"appid": 570, "name": "Dota 2", "playtime_forever": 100},
                    {"appid": 730, "name": "CS2", "playtime_forever": 0},
                ]
            }
        }))
        games = await fetch_owned_games(STEAM_ID)
        assert len(games) == 2
        assert games[0]["appid"] == 570

    @respx.mock
    async def test_returns_empty_list_when_no_games(self):
        url = f"{STEAM_API_BASE}/IPlayerService/GetOwnedGames/v0001/"
        respx.get(url).mock(return_value=httpx.Response(200, json={"response": {}}))
        games = await fetch_owned_games(STEAM_ID)
        assert games == []


# ── fetch_player_summary ──────────────────────────────────────────────────────

class TestFetchPlayerSummary:
    @respx.mock
    async def test_returns_player_profile(self):
        url = f"{STEAM_API_BASE}/ISteamUser/GetPlayerSummaries/v0002/"
        respx.get(url).mock(return_value=httpx.Response(200, json={
            "response": {
                "players": [{"steamid": STEAM_ID, "personaname": "Gamer", "avatarfull": "http://img"}]
            }
        }))
        profile = await fetch_player_summary(STEAM_ID)
        assert profile is not None
        assert profile["personaname"] == "Gamer"

    @respx.mock
    async def test_returns_none_when_player_not_found(self):
        """
        A signed session always resolves to an account.

        Identity comes from the session, so "unknown user" cannot happen the way it
        did when the caller put an arbitrary id in the URL: first contact creates
        the account.
        """
        url = f"{STEAM_API_BASE}/ISteamUser/GetPlayerSummaries/v0002/"
        respx.get(url).mock(return_value=httpx.Response(200, json={"response": {"players": []}}))
        profile = await fetch_player_summary(STEAM_ID)
        assert profile is None


# ── fetch_achievements ────────────────────────────────────────────────────────

class TestFetchAchievements:
    @respx.mock
    async def test_returns_achievement_stats(self):
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        achievements_data = [
            {"achieved": 1, "apiname": "ACH_1"},
            {"achieved": 1, "apiname": "ACH_2"},
            {"achieved": 0, "apiname": "ACH_3"},
        ]
        respx.get(url).mock(return_value=httpx.Response(200, json={
            "playerstats": {"success": True, "achievements": achievements_data}
        }))
        result = await fetch_achievements(STEAM_ID, 570)
        assert result["total"] == 3
        assert result["unlocked"] == 2
        assert abs(result["score"] - 66.67) < 0.1

    @respx.mock
    async def test_uses_a_passed_in_client_instead_of_opening_its_own(self):
        """The library sync opens one client for the whole run and passes it
        to every call — confirm the response is actually served through
        that client, not a fresh one respx would mock identically either
        way (so this alone doesn't prove reuse; the next test does)."""
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        respx.get(url).mock(return_value=httpx.Response(200, json={
            "playerstats": {"success": True, "achievements": [{"achieved": 1, "apiname": "A"}]}
        }))
        async with httpx.AsyncClient(timeout=15) as shared_client:
            result = await fetch_achievements(STEAM_ID, 570, client=shared_client)
        assert result is not None
        assert result["total"] == 1

    @respx.mock
    async def test_reuses_the_passed_in_client_across_calls_instead_of_opening_new_ones(self):
        """Regression guard: a fresh httpx.AsyncClient() per achievement call
        paid a TCP/TLS handshake ~300 times over one sync. When a client is
        passed, no new AsyncClient should be constructed internally."""
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        respx.get(url).mock(return_value=httpx.Response(200, json={
            "playerstats": {"success": True, "achievements": [{"achieved": 1, "apiname": "A"}]}
        }))
        async with httpx.AsyncClient(timeout=15) as shared_client:
            with patch("api.steam.httpx.AsyncClient", wraps=httpx.AsyncClient) as spy:
                for appid in (570, 730, 400):
                    result = await fetch_achievements(STEAM_ID, appid, client=shared_client)
                    assert result is not None
        spy.assert_not_called()

    @respx.mock
    async def test_omitting_the_client_still_opens_and_closes_its_own(self):
        """Default (no client passed) behaviour is unchanged — a one-off
        caller outside a sync loop still gets a client opened just for it."""
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        respx.get(url).mock(return_value=httpx.Response(200, json={
            "playerstats": {"success": True, "achievements": [{"achieved": 1, "apiname": "A"}]}
        }))
        with patch("api.steam.httpx.AsyncClient", wraps=httpx.AsyncClient) as spy:
            result = await fetch_achievements(STEAM_ID, 570)
        assert result is not None
        spy.assert_called_once()

    @respx.mock
    async def test_parses_when_success_field_omitted_but_achievements_present(self):
        """Steam sometimes omits success when achievements[] is returned."""
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        achievements_data = [{"achieved": 1, "apiname": "ACH_1"}]
        respx.get(url).mock(return_value=httpx.Response(200, json={
            "playerstats": {"achievements": achievements_data}
        }))
        result = await fetch_achievements(STEAM_ID, 570)
        assert result is not None
        assert result["total"] == 1
        assert result["unlocked"] == 1

    @respx.mock
    async def test_counts_boolean_achieved_true(self):
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        achievements_data = [{"achieved": True, "apiname": "A"}, {"achieved": False, "apiname": "B"}]
        respx.get(url).mock(return_value=httpx.Response(200, json={
            "playerstats": {"success": True, "achievements": achievements_data}
        }))
        result = await fetch_achievements(STEAM_ID, 570)
        assert result is not None
        assert result["unlocked"] == 1

    @respx.mock
    async def test_returns_none_when_game_has_no_achievements(self):
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        respx.get(url).mock(return_value=httpx.Response(200, json={
            "playerstats": {"success": False}
        }))
        result = await fetch_achievements(STEAM_ID, 570)
        assert result is None

    @respx.mock
    async def test_returns_none_after_exhausted_429(self):
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        respx.get(url).mock(return_value=httpx.Response(429))

        with patch("asyncio.sleep", new=AsyncMock()):
            result = await fetch_achievements(STEAM_ID, 570)

        assert result is None

    @respx.mock
    async def test_retries_429_then_returns_stats(self):
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        achievements_data = [{"achieved": 1, "apiname": "A1"}]
        respx.get(url).mock(side_effect=[
            httpx.Response(429),
            httpx.Response(200, json={
                "playerstats": {"success": True, "achievements": achievements_data}
            }),
        ])
        with patch("asyncio.sleep", new=AsyncMock()):
            result = await fetch_achievements(STEAM_ID, 570)
        assert result is not None
        assert result["total"] == 1
        assert result["unlocked"] == 1

    @respx.mock
    async def test_returns_none_on_network_error(self):
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        respx.get(url).mock(side_effect=httpx.ConnectError("connection refused"))
        result = await fetch_achievements(STEAM_ID, 570)
        assert result is None

    @respx.mock
    async def test_returns_zero_score_for_zero_total_achievements(self):
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        respx.get(url).mock(return_value=httpx.Response(200, json={
            "playerstats": {"success": True, "achievements": []}
        }))
        result = await fetch_achievements(STEAM_ID, 570)
        assert result["total"] == 0


# ── steam_web rate budget ────────────────────────────────────────────────────

ACH_URL = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
SCHEMA_URL = f"{STEAM_API_BASE}/ISteamUserStats/GetSchemaForGame/v2/"
ACH_OK = httpx.Response(200, json={
    "playerstats": {"success": True, "achievements": [{"achieved": 1, "apiname": "A"}]}
})


def _buckets(acquire_mock: AsyncMock) -> list[tuple[str, Lane]]:
    return [(c.args[1], c.kwargs["lane"]) for c in acquire_mock.await_args_list]


class TestSteamWebRateBudget:
    """Every api.steampowered.com call draws from the shared steam_web bucket
    (services/rate_limiter.py); see specs/enrichment-rate-limiting.md Phase 6."""

    @respx.mock
    async def test_sync_achievement_fetch_acquires_steam_web_on_the_background_lane(self):
        respx.get(ACH_URL).mock(return_value=ACH_OK)
        with patch("api.steam.acquire_async", new=AsyncMock()) as acquire:
            await fetch_achievements(STEAM_ID, 570)
        assert _buckets(acquire) == [("steam_web", Lane.BACKGROUND)]

    @respx.mock
    async def test_achievement_detail_acquires_steam_web_on_the_interactive_lane(self):
        respx.get(ACH_URL).mock(return_value=httpx.Response(200, json={
            "playerstats": {"success": True, "achievements": [{"apiname": "A", "achieved": 1}]}
        }))
        respx.get(SCHEMA_URL).mock(return_value=httpx.Response(200, json={
            "game": {"availableGameStats": {"achievements": [{"name": "A", "displayName": "Alpha"}]}}
        }))
        with patch("api.steam.acquire_async", new=AsyncMock()) as acquire:
            await fetch_achievement_detail(STEAM_ID, 570)
        assert _buckets(acquire) == [
            ("steam_web", Lane.INTERACTIVE),
            ("steam_web", Lane.INTERACTIVE),
            ("steam_web", Lane.INTERACTIVE),
        ]

    @respx.mock
    async def test_owned_games_and_profile_acquire_steam_web(self):
        respx.get(f"{STEAM_API_BASE}/IPlayerService/GetOwnedGames/v0001/").mock(
            return_value=httpx.Response(200, json={"response": {"games": []}}))
        respx.get(f"{STEAM_API_BASE}/IPlayerService/GetRecentlyPlayedGames/v0001/").mock(
            return_value=httpx.Response(200, json={"response": {"games": []}}))
        respx.get(f"{STEAM_API_BASE}/ISteamUser/GetPlayerSummaries/v0002/").mock(
            return_value=httpx.Response(200, json={"response": {"players": []}}))
        with patch("api.steam.acquire_async", new=AsyncMock()) as acquire:
            await fetch_owned_games(STEAM_ID)
            await fetch_player_summary(STEAM_ID)
        assert [b for b, _ in _buckets(acquire)] == ["steam_web"] * 3

    @respx.mock
    async def test_each_http_attempt_costs_a_token_including_retries(self):
        respx.get(ACH_URL).mock(side_effect=[httpx.Response(429), ACH_OK])
        with (
            patch("api.steam.acquire_async", new=AsyncMock()) as acquire,
            patch("api.steam._sleep", new=AsyncMock()),
        ):
            result = await fetch_achievements(STEAM_ID, 570)
        assert result is not None
        assert acquire.await_count == 2

    @respx.mock
    async def test_a_429_waits_for_its_retry_after_before_trying_again(self):
        respx.get(ACH_URL).mock(side_effect=[
            httpx.Response(429, headers={"Retry-After": "7"}), ACH_OK,
        ])
        with (
            patch("api.steam.acquire_async", new=AsyncMock()),
            patch("api.steam._sleep", new=AsyncMock()) as sleep,
        ):
            assert await fetch_achievements(STEAM_ID, 570) is not None
        sleep.assert_awaited_once_with(7.0)

    @respx.mock
    async def test_a_429_without_retry_after_backs_off_with_jitter(self):
        respx.get(ACH_URL).mock(side_effect=[httpx.Response(429), ACH_OK])
        with (
            patch("api.steam.acquire_async", new=AsyncMock()),
            patch("api.steam._sleep", new=AsyncMock()) as sleep,
        ):
            await fetch_achievements(STEAM_ID, 570)
        (wait,) = [c.args[0] for c in sleep.await_args_list]
        assert 0 <= wait <= 2.0

    @respx.mock
    async def test_a_retry_after_in_the_past_still_waits_a_second(self):
        respx.get(ACH_URL).mock(side_effect=[
            httpx.Response(429, headers={"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"}), ACH_OK,
        ])
        with (
            patch("api.steam.acquire_async", new=AsyncMock()),
            patch("api.steam._sleep", new=AsyncMock()) as sleep,
        ):
            await fetch_achievements(STEAM_ID, 570)
        sleep.assert_awaited_once_with(1.0)

    @respx.mock
    async def test_a_very_long_retry_after_rests_the_service_instead_of_waiting(self):
        route = respx.get(ACH_URL).mock(side_effect=[
            httpx.Response(429, headers={"Retry-After": "7200"}), ACH_OK,
        ])
        stats = SteamCallStats()
        with (
            patch("api.steam.acquire_async", new=AsyncMock()),
            patch("api.steam._sleep", new=AsyncMock()) as sleep,
        ):
            result = await fetch_achievements(STEAM_ID, 570, stats=stats)
        assert result is None
        assert route.call_count == 1
        sleep.assert_not_awaited()
        assert stats.stopped == "paused"

    @respx.mock
    async def test_a_person_waiting_gets_one_attempt_not_a_long_retry(self):
        route = respx.get(SCHEMA_URL).mock(return_value=httpx.Response(429, headers={"Retry-After": "5"}))
        with (
            patch("api.steam.acquire_async", new=AsyncMock()),
            patch("api.steam._sleep", new=AsyncMock()) as sleep,
        ):
            assert await fetch_achievement_schema(570) is None
        assert route.call_count == 1
        sleep.assert_not_awaited()

    @respx.mock
    async def test_an_exhausted_budget_returns_none_without_calling_steam(self):
        route = respx.get(ACH_URL).mock(return_value=ACH_OK)
        stats = SteamCallStats()
        with patch("api.steam.acquire_async", new=AsyncMock(side_effect=RateLimitTimeout("empty"))):
            result = await fetch_achievements(STEAM_ID, 570, stats=stats)
        assert result is None
        assert not route.called
        assert stats.budget_timeouts == 1

    @respx.mock
    async def test_stats_count_requests_and_429s(self):
        respx.get(ACH_URL).mock(side_effect=[httpx.Response(429), ACH_OK, ACH_OK])
        stats = SteamCallStats()
        with (
            patch("api.steam.acquire_async", new=AsyncMock()),
            patch("api.steam._sleep", new=AsyncMock()),
        ):
            await fetch_achievements(STEAM_ID, 570, stats=stats)
            await fetch_achievements(STEAM_ID, 730, stats=stats)
        assert (stats.requests, stats.rate_limited, stats.budget_timeouts) == (3, 1, 0)


# ── fetch_achievement_schema ────────────────────────────────────────────────

class TestFetchAchievementSchema:
    @respx.mock
    async def test_returns_name_and_description_keyed_by_apiname(self):
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetSchemaForGame/v2/"
        respx.get(url).mock(return_value=httpx.Response(200, json={
            "game": {"availableGameStats": {"achievements": [
                {"name": "ACH_1", "displayName": "First Steps", "description": "Take your first step."},
                {"name": "ACH_2", "displayName": "Finish The Story", "description": "Complete the campaign.", "hidden": 1},
            ]}}
        }))
        schema = await fetch_achievement_schema(570)
        assert schema == {
            "ACH_1": {"name": "First Steps", "description": "Take your first step.", "hidden": False, "icon_url": None},
            "ACH_2": {"name": "Finish The Story", "description": "Complete the campaign.", "hidden": True, "icon_url": None},
        }

    @respx.mock
    async def test_falls_back_to_apiname_when_no_display_name(self):
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetSchemaForGame/v2/"
        respx.get(url).mock(return_value=httpx.Response(200, json={
            "game": {"availableGameStats": {"achievements": [{"name": "ACH_1"}]}}
        }))
        schema = await fetch_achievement_schema(570)
        assert schema["ACH_1"]["name"] == "ACH_1"

    @respx.mock
    async def test_returns_none_on_non_200(self):
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetSchemaForGame/v2/"
        respx.get(url).mock(return_value=httpx.Response(500))
        assert await fetch_achievement_schema(570) is None

    @respx.mock
    async def test_returns_none_when_achievements_missing(self):
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetSchemaForGame/v2/"
        respx.get(url).mock(return_value=httpx.Response(200, json={"game": {"availableGameStats": {}}}))
        assert await fetch_achievement_schema(570) is None

    @respx.mock
    async def test_returns_none_on_network_error(self):
        url = f"{STEAM_API_BASE}/ISteamUserStats/GetSchemaForGame/v2/"
        respx.get(url).mock(side_effect=httpx.ConnectError("connection refused"))
        assert await fetch_achievement_schema(570) is None


# ── fetch_achievement_detail ─────────────────────────────────────────────────

class TestFetchAchievementDetail:
    @respx.mock
    async def test_joins_unlock_state_with_schema_names(self):
        ach_url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        schema_url = f"{STEAM_API_BASE}/ISteamUserStats/GetSchemaForGame/v2/"
        respx.get(ach_url).mock(return_value=httpx.Response(200, json={
            "playerstats": {"success": True, "achievements": [
                {"apiname": "ACH_1", "achieved": 1, "unlocktime": 1700000000},
                {"apiname": "ACH_2", "achieved": 0, "unlocktime": 0},
            ]}
        }))
        respx.get(schema_url).mock(return_value=httpx.Response(200, json={
            "game": {"availableGameStats": {"achievements": [
                {"name": "ACH_1", "displayName": "First Steps", "description": "Take your first step."},
                {"name": "ACH_2", "displayName": "Finish The Story", "description": "Complete the campaign."},
            ]}}
        }))
        entries = await fetch_achievement_detail(STEAM_ID, 570)
        assert len(entries) == 2
        first = next(e for e in entries if e["external_key"] == "ACH_1")
        assert first["name"] == "First Steps"
        assert first["unlocked"] is True
        assert first["unlocked_at"] is not None
        second = next(e for e in entries if e["external_key"] == "ACH_2")
        assert second["unlocked"] is False
        assert second["unlocked_at"] is None

    @respx.mock
    async def test_still_returns_unlock_state_when_schema_is_unavailable(self):
        ach_url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        schema_url = f"{STEAM_API_BASE}/ISteamUserStats/GetSchemaForGame/v2/"
        respx.get(ach_url).mock(return_value=httpx.Response(200, json={
            "playerstats": {"success": True, "achievements": [{"apiname": "ACH_1", "achieved": 1}]}
        }))
        respx.get(schema_url).mock(return_value=httpx.Response(500))
        entries = await fetch_achievement_detail(STEAM_ID, 570)
        assert entries == [{
            "external_key": "ACH_1", "name": None, "description": None,
            "unlocked": True, "unlocked_at": None,
            "rarity_pct": None, "is_rare": None, "icon_url": None,
        }]

    @respx.mock
    async def test_joins_cached_percentages_without_duplicate_request(self):
        ach_url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        schema_url = f"{STEAM_API_BASE}/ISteamUserStats/GetSchemaForGame/v2/"
        respx.get(ach_url).mock(return_value=httpx.Response(200, json={
            "playerstats": {"success": True, "achievements": [
                {"apiname": "ACH_RARE", "achieved": 1, "unlocktime": 1700000000},
                {"apiname": "ACH_COMMON", "achieved": 0, "unlocktime": 0},
            ]}
        }))
        live_route = respx.get(LIVE_URL).mock(return_value=httpx.Response(200, json={
            "achievementpercentages": {"achievements": [
                {"name": "ACH_RARE", "percent": 4.25},
                {"name": "ACH_COMMON", "percent": 65.5},
            ]}
        }))
        respx.get(schema_url).mock(return_value=httpx.Response(200, json={
            "game": {"availableGameStats": {"achievements": [
                {"name": "ACH_RARE", "displayName": "Rare One", "icon": "https://cdn.example/rare.jpg"},
                {"name": "ACH_COMMON", "displayName": "Common One"},
            ]}}
        }))
        entries = await fetch_achievement_detail(STEAM_ID, 570)
        assert live_route.call_count == 1
        by_key = {e["external_key"]: e for e in entries}
        assert by_key["ACH_RARE"]["rarity_pct"] == 4.25
        assert by_key["ACH_RARE"]["is_rare"] is True
        assert by_key["ACH_RARE"]["icon_url"] == "https://cdn.example/rare.jpg"
        assert by_key["ACH_COMMON"]["rarity_pct"] == 65.5
        assert by_key["ACH_COMMON"]["is_rare"] is False

    @respx.mock
    async def test_requests_global_percentages_only_once_on_error_with_locked_achievements(self):
        ach_url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        schema_url = f"{STEAM_API_BASE}/ISteamUserStats/GetSchemaForGame/v2/"
        respx.get(ach_url).mock(return_value=httpx.Response(200, json={
            "playerstats": {"success": True, "achievements": [
                {"apiname": "ACH_1", "achieved": 1, "unlocktime": 1700000000},
                {"apiname": "ACH_2", "achieved": 0, "unlocktime": 0},
            ]}
        }))
        live_route = respx.get(LIVE_URL).mock(return_value=httpx.Response(500))
        respx.get(schema_url).mock(return_value=httpx.Response(200, json={
            "game": {"availableGameStats": {"achievements": [
                {"name": "ACH_1", "displayName": "First"},
                {"name": "ACH_2", "displayName": "Second"},
            ]}}
        }))
        entries = await fetch_achievement_detail(STEAM_ID, 570)
        assert live_route.call_count == 1
        assert len(entries) == 2

    @respx.mock
    async def test_returns_none_when_player_achievements_unavailable(self):
        ach_url = f"{STEAM_API_BASE}/ISteamUserStats/GetPlayerAchievements/v0001/"
        respx.get(ach_url).mock(return_value=httpx.Response(500))
        assert await fetch_achievement_detail(STEAM_ID, 570) is None


# ── earnable totals: Steam lists achievements nobody can unlock ───────────────

LIVE_URL = f"{STEAM_API_BASE}/ISteamUserStats/GetGlobalAchievementPercentagesForApp/v0002/"


def _player_json(unlocked, locked):
    return {"playerstats": {"success": True, "achievements": (
        [{"apiname": f"A{i}", "achieved": 1} for i in range(unlocked)]
        + [{"apiname": f"L{i}", "achieved": 0} for i in range(locked)]
    )}}


def _live_json(names):
    return {"achievementpercentages": {"achievements": [{"name": n, "percent": 5.0} for n in names]}}


@pytest.fixture(autouse=True)
def _fresh_live_cache():
    from api import steam
    steam._live_names_cache.clear()
    steam._live_percentages_cache.clear()
    yield
    steam._live_names_cache.clear()
    steam._live_percentages_cache.clear()


class TestEarnableTotals:
    @respx.mock
    async def test_total_counts_only_live_achievements(self):
        """Shape of the reported game: 111 listed for the account, 59 live,
        59 unlocked. The total must be 59, not 111."""
        respx.get(ACH_URL).mock(return_value=httpx.Response(200, json=_player_json(59, 52)))
        respx.get(LIVE_URL).mock(return_value=httpx.Response(200, json=_live_json(f"A{i}" for i in range(59))))
        result = await fetch_achievements(STEAM_ID, 2060160)
        assert (result["unlocked"], result["total"], result["score"]) == (59, 59, 100.0)

    @respx.mock
    async def test_live_list_with_every_locked_one_changes_nothing(self):
        respx.get(ACH_URL).mock(return_value=httpx.Response(200, json=_player_json(3, 2)))
        respx.get(LIVE_URL).mock(return_value=httpx.Response(
            200, json=_live_json(["A0", "A1", "A2", "L0", "L1"])))
        result = await fetch_achievements(STEAM_ID, 570)
        assert (result["unlocked"], result["total"]) == (3, 5)

    @respx.mock
    async def test_failed_live_list_keeps_the_players_numbers(self):
        respx.get(ACH_URL).mock(return_value=httpx.Response(200, json=_player_json(3, 2)))
        respx.get(LIVE_URL).mock(return_value=httpx.Response(500))
        result = await fetch_achievements(STEAM_ID, 570)
        assert (result["unlocked"], result["total"]) == (3, 5)

    @respx.mock
    async def test_empty_live_list_keeps_the_players_numbers(self):
        respx.get(ACH_URL).mock(return_value=httpx.Response(200, json=_player_json(3, 2)))
        respx.get(LIVE_URL).mock(return_value=httpx.Response(200, json=_live_json([])))
        result = await fetch_achievements(STEAM_ID, 570)
        assert (result["unlocked"], result["total"]) == (3, 5)

    @respx.mock
    async def test_failed_player_call_still_returns_none(self):
        respx.get(ACH_URL).mock(return_value=httpx.Response(403))
        assert await fetch_achievements(STEAM_ID, 570) is None

    @respx.mock
    async def test_game_without_achievements_is_unchanged(self):
        respx.get(ACH_URL).mock(return_value=httpx.Response(
            200, json={"playerstats": {"success": True, "achievements": []}}))
        live = respx.get(LIVE_URL).mock(return_value=httpx.Response(200, json=_live_json(["A0"])))
        result = await fetch_achievements(STEAM_ID, 570)
        assert result["total"] == 0 and not live.called

    @respx.mock
    async def test_completed_game_skips_the_extra_call(self):
        respx.get(ACH_URL).mock(return_value=httpx.Response(200, json=_player_json(4, 0)))
        live = respx.get(LIVE_URL).mock(return_value=httpx.Response(200, json=_live_json(["A0"])))
        result = await fetch_achievements(STEAM_ID, 570)
        assert (result["unlocked"], result["total"]) == (4, 4) and not live.called

    @respx.mock
    async def test_live_list_is_asked_once_per_game_and_needs_no_key(self):
        respx.get(ACH_URL).mock(return_value=httpx.Response(200, json=_player_json(1, 2)))
        live = respx.get(LIVE_URL).mock(return_value=httpx.Response(200, json=_live_json(["A0", "L0", "L1"])))
        await fetch_achievements(STEAM_ID, 570)
        await fetch_achievements(STEAM_ID, 570)
        assert live.call_count == 1
        assert "key" not in live.calls[0].request.url.params

    @respx.mock
    async def test_a_failed_live_list_is_asked_again_next_time(self):
        respx.get(ACH_URL).mock(return_value=httpx.Response(200, json=_player_json(1, 2)))
        # A server error is retried (three attempts) before the call counts as failed.
        live = respx.get(LIVE_URL).mock(side_effect=[
            httpx.Response(500), httpx.Response(500), httpx.Response(500),
            httpx.Response(200, json=_live_json(["A0", "L0"])),
        ])
        with patch("api.steam._sleep", new=AsyncMock()):
            first = await fetch_achievements(STEAM_ID, 570)
            second = await fetch_achievements(STEAM_ID, 570)
            third = await fetch_achievements(STEAM_ID, 570)
        assert live.call_count == 4
        assert (first["total"], second["total"], third["total"]) == (3, 2, 2)


# ── The shared caps ──────────────────────────────────────────────────────────

class TestSteamCaps:
    """The per-sync and per-day caps stop Steam calls and leave the rest of the sync running."""

    @pytest.fixture(autouse=True)
    def _redis(self, monkeypatch):
        pytest.importorskip("lupa")
        import fakeredis
        from services import call_guard, call_policy, rate_limiter

        client = fakeredis.FakeStrictRedis(server=fakeredis.FakeServer())
        wire = lambda url: client if url else None  # noqa: E731
        for module in (call_policy, call_guard, rate_limiter):
            monkeypatch.setattr(module, "safe_redis_from_url", wire)
        monkeypatch.setattr("api.steam.settings.redis_url", "redis://fake", raising=False)
        call_policy._warned.clear()
        for field in ("SYNC_CAP", "DAY_CAP"):
            monkeypatch.delenv(f"NG_CALLS_STEAM_WEB_{field}", raising=False)

    @respx.mock
    async def test_the_sync_cap_stops_calls_and_is_recorded(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_STEAM_WEB_SYNC_CAP", "2")
        route = respx.get(ACH_URL).mock(return_value=ACH_OK)
        stats = SteamCallStats()
        with patch("api.steam.acquire_async", new=AsyncMock()):
            results = [await fetch_achievements(STEAM_ID, appid, stats=stats) for appid in (1, 2, 3, 4)]
        assert [r is not None for r in results] == [True, True, False, False]
        assert route.call_count == 2
        assert stats.stopped == "sync_cap"

    @respx.mock
    async def test_the_day_cap_stops_calls_across_syncs(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_STEAM_WEB_DAY_CAP", "3")
        route = respx.get(ACH_URL).mock(return_value=ACH_OK)
        with patch("api.steam.acquire_async", new=AsyncMock()):
            first = SteamCallStats()
            for appid in (1, 2):
                await fetch_achievements(STEAM_ID, appid, stats=first)
            second = SteamCallStats()
            results = [await fetch_achievements(STEAM_ID, appid, stats=second) for appid in (3, 4)]
        assert [r is not None for r in results] == [True, False]
        assert second.stopped == "daily_cap"
        assert route.call_count == 3

    def test_a_stop_says_so_in_plain_words_and_is_not_a_profile_problem(self):
        from api.steam import stop_message
        from services import sync_messages

        assert stop_message(None) is None
        assert stop_message("daily_cap") == sync_messages.STEAM_LIMIT_REACHED
        assert stop_message("sync_cap") == sync_messages.STEAM_LIMIT_REACHED
        assert stop_message("paused") == sync_messages.STEAM_THROTTLED
        assert sync_messages.STEAM_THROTTLED not in sync_messages.LEGACY_SIGN_IN_MESSAGES

    @respx.mock
    async def test_a_403_is_an_answer_not_a_sign_in_failure(self):
        respx.get(ACH_URL).mock(return_value=httpx.Response(403))
        stats = SteamCallStats()
        with patch("api.steam.acquire_async", new=AsyncMock()):
            assert await fetch_achievements(STEAM_ID, 570, stats=stats) is None
        assert stats.stopped is None

    @respx.mock
    async def test_a_total_that_could_not_be_checked_is_not_returned(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_STEAM_WEB_SYNC_CAP", "1")
        respx.get(ACH_URL).mock(return_value=httpx.Response(200, json=_player_json(1, 2)))
        live = respx.get(LIVE_URL).mock(return_value=httpx.Response(200, json=_live_json(["A0", "L0"])))
        stats = SteamCallStats()
        with patch("api.steam.acquire_async", new=AsyncMock()):
            result = await fetch_achievements(STEAM_ID, 570, stats=stats)
        assert result is None  # a total that could not be checked is never stored
        assert not live.called
        assert stats.stopped == "sync_cap"

    @respx.mock
    async def test_a_404_is_an_answer_too(self):
        respx.get(ACH_URL).mock(return_value=httpx.Response(404))
        stats = SteamCallStats()
        with patch("api.steam.acquire_async", new=AsyncMock()):
            assert await fetch_achievements(STEAM_ID, 570, stats=stats) is None
        assert stats.stopped is None

    @respx.mock
    async def test_a_persistent_server_error_is_reported_with_its_status(self, monkeypatch):
        from api.steam import FetchOutcome, _fetch_player_achievements_raw

        monkeypatch.setenv("NG_CALLS_MAX_ATTEMPTS", "2")  # fewer than the streak that starts a rest

        respx.get(ACH_URL).mock(return_value=httpx.Response(500))
        outcome = FetchOutcome()
        with patch("api.steam.acquire_async", new=AsyncMock()):
            assert await _fetch_player_achievements_raw(STEAM_ID, 570, outcome=outcome) is None
        assert outcome.reason == "http_500"

    async def test_the_profile_and_owned_games_calls_count_toward_the_sync_cap(self, monkeypatch):
        monkeypatch.setenv("NG_CALLS_STEAM_WEB_SYNC_CAP", "1")
        respx.mock.start()
        try:
            respx.get(f"{STEAM_API_BASE}/ISteamUser/GetPlayerSummaries/v0002/").mock(
                return_value=httpx.Response(200, json={"response": {"players": [{"steamid": STEAM_ID}]}}))
            stats = SteamCallStats()
            with patch("api.steam.acquire_async", new=AsyncMock()):
                assert await fetch_player_summary(STEAM_ID, stats=stats) is not None
                from services import call_policy
                with pytest.raises(call_policy.CallBlocked):
                    await fetch_owned_games(STEAM_ID, stats=stats)
        finally:
            respx.mock.stop()
            respx.mock.reset()
