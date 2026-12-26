import platforms
from services import sync_state
"""
Integration tests for /api/library/* endpoints.

Uses httpx AsyncClient + in-memory SQLite (via conftest fixtures).
All requests carry the test API_SECRET_KEY injected by the `client` fixture.

Tests cover:
- GET  /{steam_id}           — returns library, pagination, hidden exclusion
- GET  /{steam_id}/hidden    — returns only hidden games
- GET  /{steam_id}/game/{id} — single game, 404 on missing
- PATCH /{steam_id}/game/{id} — update status/rating/notes/hidden/favorite, validation errors
- POST /{steam_id}/recalculate-statuses — matches compute_auto_status (parametrized cases)
- GET  /{steam_id}/sync-status — polling states
- POST /{steam_id}/sync       — triggers background sync (mocked)
- Health check
"""
import re

import pytest
from unittest.mock import patch, AsyncMock
from httpx import AsyncClient

from models import User
from tests.conftest import DEFAULT_STEAM_ID, UNKNOWN_STEAM_ID, make_user, make_game, make_user_game, steam_account


STEAM_ID = "76561198000000001"


async def _noop_sync_clear_flag(steam_id: str) -> None:
    """Stand-in for _sync_library_bg when tests skip real Steam work; releases the sync claim."""
    from services import sync_state

    sync_state.clear_steam_started(steam_id)


@pytest.mark.asyncio
class TestHealthCheck:
    async def test_health_returns_ok(self, client: AsyncClient):
        response = await client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}


@pytest.mark.asyncio
class TestGetLibrary:
    async def test_returns_empty_list_for_new_user(self, client: AsyncClient, db):
        make_user(db)
        response = await client.get(f"/api/library")
        assert response.status_code == 200
        assert response.json() == []

    async def test_returns_library_games(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Dota 2")
        make_user_game(db, user, game)
        response = await client.get(f"/api/library")
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 1
        assert data[0]["game"]["name"] == "Dota 2"

    async def test_excludes_hidden_games_by_default(self, client: AsyncClient, db):
        user = make_user(db)
        visible_game = make_game(db, steam_appid=100, name="Visible")
        hidden_game = make_game(db, steam_appid=200, name="Hidden")
        make_user_game(db, user, visible_game, hidden=False)
        make_user_game(db, user, hidden_game, hidden=True)
        response = await client.get(f"/api/library")
        assert response.status_code == 200
        names = [g["game"]["name"] for g in response.json()]
        assert "Visible" in names
        assert "Hidden" not in names

    async def test_includes_hidden_games_when_requested(self, client: AsyncClient, db):
        user = make_user(db)
        hidden_game = make_game(db, steam_appid=200, name="Hidden")
        make_user_game(db, user, hidden_game, hidden=True)
        response = await client.get(f"/api/library?include_hidden=true")
        assert response.status_code == 200
        names = [g["game"]["name"] for g in response.json()]
        assert "Hidden" in names

    async def test_returns_empty_list_before_first_sync(self, client: AsyncClient, db):
        assert sync_state.get_by_identity(db, platforms.STEAM, DEFAULT_STEAM_ID) is None
        response = await client.get(f"/api/library")
        assert response.status_code == 200
        assert response.json() == []
        # first contact creates the account behind the session
        assert sync_state.get_by_identity(db, platforms.STEAM, DEFAULT_STEAM_ID) is not None

    async def test_pagination_with_limit(self, client: AsyncClient, db):
        user = make_user(db)
        for i in range(5):
            game = make_game(db, steam_appid=1000 + i, name=f"Game {i}")
            make_user_game(db, user, game)
        response = await client.get(f"/api/library?limit=3")
        assert response.status_code == 200
        assert len(response.json()) == 3


@pytest.mark.asyncio
class TestGetHiddenGames:
    async def test_returns_only_hidden_games(self, client: AsyncClient, db):
        user = make_user(db)
        visible = make_game(db, steam_appid=1, name="Visible")
        hidden = make_game(db, steam_appid=2, name="Hidden")
        make_user_game(db, user, visible, hidden=False)
        make_user_game(db, user, hidden, hidden=True)
        response = await client.get(f"/api/library/hidden")
        assert response.status_code == 200
        names = [g["game"]["name"] for g in response.json()]
        assert names == ["Hidden"]

    async def test_returns_empty_when_no_hidden_games(self, client: AsyncClient, db):
        make_user(db)
        response = await client.get(f"/api/library/hidden")
        assert response.status_code == 200
        assert response.json() == []


@pytest.mark.asyncio
class TestGetUserGame:
    async def test_returns_specific_game(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=730, name="CS2")
        make_user_game(db, user, game)
        response = await client.get(f"/api/library/game/{game.id}")
        assert response.status_code == 200
        assert response.json()["game"]["name"] == "CS2"

    async def test_returns_404_for_missing_game(self, client: AsyncClient, db):
        make_user(db)
        response = await client.get(f"/api/library/game/999999")
        assert response.status_code == 404

    async def test_includes_steam_tags(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=1245620, name="Elden Ring", steam_tags=["Souls-like", "Difficult"])
        make_user_game(db, user, game)
        response = await client.get(f"/api/library/game/{game.id}")
        assert response.json()["game"]["steam_tags"] == ["Souls-like", "Difficult"]

    async def test_steam_tags_is_null_when_not_yet_enriched(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=730, name="CS2")
        make_user_game(db, user, game)
        response = await client.get(f"/api/library/game/{game.id}")
        assert response.json()["game"]["steam_tags"] is None


@pytest.mark.asyncio
class TestUpdateUserGame:
    async def test_update_status_to_playing(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game, status="backlog")
        response = await client.patch(
            f"/api/library/game/{game.id}",
            json={"status": "playing"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "playing"
        assert data["status_locked"] is True

    async def test_update_status_to_paused_persists(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game, status="playing", playtime_minutes=300)
        response = await client.patch(
            f"/api/library/game/{game.id}",
            json={"status": "paused"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "paused"
        assert data["status_locked"] is True

        refetched = await client.get(f"/api/library/game/{game.id}")
        assert refetched.json()["status"] == "paused"
        assert refetched.json()["status_locked"] is True

    async def test_status_change_invalidates_the_stats_cache(self, client: AsyncClient, db):
        """Without invalidation here, the stats header (status breakdown
        counts) can keep showing pre-edit numbers after a manual status
        change made from the game detail modal — this endpoint never
        busted the 5-minute Redis cache the way a full sync or "reset to
        auto" recalculation already did, so a paused-vs-playing count
        could read wrong for up to 5 minutes after every single manual
        edit."""
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game, status="backlog")

        with patch("api.stats._invalidate") as mock_invalidate:
            response = await client.patch(
                f"/api/library/game/{game.id}",
                json={"status": "paused"},
            )
        assert response.status_code == 200
        mock_invalidate.assert_called_once_with(user.id)

    async def test_status_change_invalidates_the_discover_cache(self, client: AsyncClient, db):
        """Same reasoning as the stats-cache test above — Discover/New
        Releases are now cache-backed too (see specs/enhanced-recommendations.md
        Phase 8), and their own candidate filtering can change on a status/
        hidden/favorite edit here."""
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game, status="backlog")

        with patch("api.recommendations.invalidate_discover_batches") as mock_invalidate:
            response = await client.patch(
                f"/api/library/game/{game.id}",
                json={"status": "paused"},
            )
        assert response.status_code == 200
        mock_invalidate.assert_called_once_with(user.id)

    async def test_status_updated_at_is_set_on_manual_status_change(self, client: AsyncClient, db):
        from models import UserGame

        user = make_user(db)
        game = make_game(db, steam_appid=570)
        ug = make_user_game(db, user, game, status="backlog")
        assert ug.status_updated_at is None

        response = await client.patch(f"/api/library/game/{game.id}", json={"status": "paused"})
        assert response.status_code == 200

        db.refresh(ug)
        assert ug.status_updated_at is not None

    async def test_reset_to_auto_recomputes_status_server_side(self, client: AsyncClient, db):
        """The server recomputes from the row's own playtime, not whatever
        `status` the client also sent — a stale client-side guess must not
        win over the authoritative computation."""
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game, status="paused", status_locked=True, playtime_minutes=300)

        response = await client.patch(
            f"/api/library/game/{game.id}",
            json={"status": "abandoned", "status_locked": False},
        )
        assert response.status_code == 200
        data = response.json()
        # playtime > 0, no achievements → compute_auto_status returns "playing",
        # not the "abandoned" the client sent alongside status_locked: false.
        assert data["status"] == "playing"
        assert data["status_locked"] is False

    async def test_update_personal_rating(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game)
        response = await client.patch(
            f"/api/library/game/{game.id}",
            json={"personal_rating": 8}
        )
        assert response.status_code == 200
        assert response.json()["personal_rating"] == 8

    async def test_invalid_rating_above_10_returns_422(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game)
        response = await client.patch(
            f"/api/library/game/{game.id}",
            json={"personal_rating": 11}
        )
        assert response.status_code == 422

    async def test_invalid_rating_below_1_returns_422(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game)
        response = await client.patch(
            f"/api/library/game/{game.id}",
            json={"personal_rating": 0}
        )
        assert response.status_code == 422

    async def test_clears_personal_rating_with_explicit_null(self, client: AsyncClient, db):
        """An explicit null clears the rating — distinct from omitting the
        field entirely, which must leave it untouched (see below)."""
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game, personal_rating=8)

        response = await client.patch(f"/api/library/game/{game.id}", json={"personal_rating": None})
        assert response.status_code == 200
        assert response.json()["personal_rating"] is None

        refetched = await client.get(f"/api/library/game/{game.id}")
        assert refetched.json()["personal_rating"] is None

    async def test_omitting_personal_rating_leaves_it_untouched(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game, personal_rating=8)

        response = await client.patch(f"/api/library/game/{game.id}", json={"is_favorite": True})
        assert response.status_code == 200
        assert response.json()["personal_rating"] == 8

    async def test_invalid_status_returns_422(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game)
        response = await client.patch(
            f"/api/library/game/{game.id}",
            json={"status": "napping"}
        )
        assert response.status_code == 422

    async def test_hide_game(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game)
        response = await client.patch(
            f"/api/library/game/{game.id}",
            json={"hidden": True}
        )
        assert response.status_code == 200
        assert response.json()["hidden"] is True

    async def test_toggle_favorite(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game, is_favorite=False)
        response = await client.patch(
            f"/api/library/game/{game.id}",
            json={"is_favorite": True}
        )
        assert response.status_code == 200
        assert response.json()["is_favorite"] is True

    async def test_toggle_favorite_off_persists_across_a_refetch(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game, is_favorite=True)

        response = await client.patch(f"/api/library/game/{game.id}", json={"is_favorite": False})
        assert response.status_code == 200
        assert response.json()["is_favorite"] is False

        refetched = await client.get(f"/api/library/game/{game.id}")
        assert refetched.json()["is_favorite"] is False

    async def test_update_notes(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game)
        response = await client.patch(
            f"/api/library/game/{game.id}",
            json={"notes": "My personal thoughts on this game."}
        )
        assert response.status_code == 200
        assert response.json()["notes"] == "My personal thoughts on this game."

    async def test_update_game_not_in_library_returns_404(self, client: AsyncClient, db):
        make_user(db)
        response = await client.patch(
            f"/api/library/game/999999",
            json={"status": "playing"},
        )
        assert response.status_code == 404


@pytest.mark.asyncio
class TestUpdateSourceFormat:
    """
    PATCH /api/library/sources/{source_id} — corrects whether one ownership
    record is digital or physical, the one fact no sync provider can report
    on its own (see UserGameSource.format's own docstring). Available for
    any owned game on any platform, not just manually-added ones.
    """

    async def test_marks_a_source_physical(self, client: AsyncClient, db):
        from tests.conftest import make_user_game_source

        user = make_user(db)
        game = make_game(db, steam_appid=None)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.PS5)
        assert source.format == "digital"

        response = await client.patch(
            f"/api/library/sources/{source.id}", json={"format": "physical"},
        )

        assert response.status_code == 200
        updated = next(s for s in response.json()["sources"] if s["id"] == source.id)
        assert updated["format"] == "physical"

        db.refresh(source)
        assert source.format == "physical"

    async def test_marks_a_source_back_to_digital(self, client: AsyncClient, db):
        from tests.conftest import make_user_game_source

        user = make_user(db)
        game = make_game(db, steam_appid=None)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.PS4, format="physical")

        response = await client.patch(
            f"/api/library/sources/{source.id}", json={"format": "digital"},
        )

        assert response.status_code == 200
        db.refresh(source)
        assert source.format == "digital"

    async def test_rejects_an_invalid_format_value(self, client: AsyncClient, db):
        from tests.conftest import make_user_game_source

        user = make_user(db)
        game = make_game(db, steam_appid=None)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.PS5)

        response = await client.patch(
            f"/api/library/sources/{source.id}", json={"format": "cartridge"},
        )

        assert response.status_code == 400

    async def test_a_collision_with_an_existing_source_returns_a_clear_error(self, client: AsyncClient, db):
        """A game already owned both digitally and physically on the same
        platform — flipping one to match the other's format would violate
        the (user_game_id, platform, format) uniqueness. Must fail cleanly,
        not 500."""
        from tests.conftest import make_user_game_source

        user = make_user(db)
        game = make_game(db, steam_appid=None)
        ug = make_user_game(db, user, game)
        digital = make_user_game_source(db, ug, platforms.PS5)
        make_user_game_source(db, ug, platforms.PS5, format="physical")

        response = await client.patch(
            f"/api/library/sources/{digital.id}", json={"format": "physical"},
        )

        assert response.status_code == 400

    async def test_unknown_source_returns_404(self, client: AsyncClient, db):
        make_user(db)
        response = await client.patch(
            "/api/library/sources/999999", json={"format": "physical"},
        )
        assert response.status_code == 404

    async def test_cannot_update_another_users_source(self, client: AsyncClient, db):
        """The ownership check joins through UserGame.user_id — a source id
        alone must not be enough to edit someone else's library."""
        from tests.conftest import make_user_game_source

        other_user = User(display_name="Someone Else", avatar_url="", profile_url="")
        db.add(other_user)
        db.commit()
        game = make_game(db, steam_appid=None)
        other_ug = make_user_game(db, other_user, game)
        other_source = make_user_game_source(db, other_ug, platforms.PS5)

        make_user(db)  # the requesting user, unrelated to the source above
        response = await client.patch(
            f"/api/library/sources/{other_source.id}", json={"format": "physical"},
        )

        assert response.status_code == 404


@pytest.mark.asyncio
class TestCorrectSourcePlatform:
    """
    PATCH /api/library/sources/{source_id}/platform — corrects a source
    still stuck on the generic PLAYSTATION bucket to a specific console.
    Reported live: a real PSN-synced source (Ghost of Tsushima, with real
    playtime/trophies attached) landed on generic PLAYSTATION because its
    trophy data had nothing console-specific — updates in place so that
    synced data survives, unlike delete-and-re-add via add_source.
    """

    async def test_corrects_the_platform_and_keeps_everything_else(self, client: AsyncClient, db):
        from tests.conftest import make_user_game_source

        user = make_user(db)
        game = make_game(db, steam_appid=None)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(
            db, ug, platforms.PLAYSTATION, format="physical", playtime_minutes=6083,
        )

        response = await client.patch(
            f"/api/library/sources/{source.id}/platform", json={"platform": "ps5"},
        )

        assert response.status_code == 200
        updated = next(s for s in response.json()["sources"] if s["id"] == source.id)
        assert updated["platform"] == "ps5"
        assert updated["format"] == "physical"
        assert updated["playtime_minutes"] == 6083

    async def test_rejects_correcting_onto_the_generic_playstation_value(self, client: AsyncClient, db):
        """Would just recreate the exact confusion this endpoint exists
        to resolve."""
        from tests.conftest import make_user_game_source

        user = make_user(db)
        game = make_game(db, steam_appid=None)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.PLAYSTATION)

        response = await client.patch(
            f"/api/library/sources/{source.id}/platform", json={"platform": "playstation"},
        )

        assert response.status_code == 400
        db.refresh(source)
        assert source.platform == platforms.PLAYSTATION

    async def test_rejects_an_unrecognized_platform(self, client: AsyncClient, db):
        from tests.conftest import make_user_game_source

        user = make_user(db)
        game = make_game(db, steam_appid=None)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.PLAYSTATION)

        response = await client.patch(
            f"/api/library/sources/{source.id}/platform", json={"platform": "nintendo_switch"},
        )

        assert response.status_code == 400

    async def test_a_collision_with_an_existing_source_returns_a_clear_error(self, client: AsyncClient, db):
        """The game already has a ps5/physical source — correcting the
        generic one onto ps5 too would violate the unique constraint."""
        from tests.conftest import make_user_game_source

        user = make_user(db)
        game = make_game(db, steam_appid=None)
        ug = make_user_game(db, user, game)
        generic = make_user_game_source(db, ug, platforms.PLAYSTATION, format="physical")
        make_user_game_source(db, ug, platforms.PS5, format="physical")

        response = await client.patch(
            f"/api/library/sources/{generic.id}/platform", json={"platform": "ps5"},
        )

        assert response.status_code == 400
        db.refresh(generic)
        assert generic.platform == platforms.PLAYSTATION

    async def test_unknown_source_returns_404(self, client: AsyncClient, db):
        make_user(db)
        response = await client.patch(
            "/api/library/sources/999999/platform", json={"platform": "ps5"},
        )
        assert response.status_code == 404

    async def test_cannot_correct_another_users_source(self, client: AsyncClient, db):
        from tests.conftest import make_user_game_source

        other_user = User(display_name="Someone Else", avatar_url="", profile_url="")
        db.add(other_user)
        db.commit()
        game = make_game(db, steam_appid=None)
        other_ug = make_user_game(db, other_user, game)
        other_source = make_user_game_source(db, other_ug, platforms.PLAYSTATION)

        make_user(db)  # the requesting user, unrelated to the source above
        response = await client.patch(
            f"/api/library/sources/{other_source.id}/platform", json={"platform": "ps5"},
        )

        assert response.status_code == 404
        db.refresh(other_source)
        assert other_source.platform == platforms.PLAYSTATION


@pytest.mark.asyncio
class TestAddSource:
    """
    POST /api/library/game/{game_id}/sources — records an additional copy
    of a game, creating the library entry itself (the UserGame row) if
    this is the game's first recorded source. The "additional copy" half
    covers a title owned three separate ways at once (Steam digital, PS4
    physical, PS4 digital) — none of the existing
    update paths could create that third record; update_source_format
    above only edits an existing one. The create-on-demand half exists for
    a catalog-only game (found via search, or just added from a pasted
    Steam link) that has a Game row but no UserGame row yet.
    """

    async def test_adds_a_new_platform_to_a_game_already_owned_elsewhere(self, client: AsyncClient, db):
        from tests.conftest import make_user_game_source

        user = make_user(db)
        game = make_game(db, steam_appid=570)
        ug = make_user_game(db, user, game)
        make_user_game_source(db, ug, platforms.STEAM)

        response = await client.post(
            f"/api/library/game/{game.id}/sources",
            json={"platform": platforms.PS4, "format": "physical"},
        )

        assert response.status_code == 200
        data = response.json()
        by_platform = {s["platform"]: s["format"] for s in data["sources"]}
        assert by_platform == {"steam": "digital", "ps4": "physical"}

    async def test_the_same_platform_can_be_added_twice_with_different_formats(self, client: AsyncClient, db):
        """What this endpoint exists for: PS4 physical *and* PS4 digital,
        both genuinely owned at once."""
        user = make_user(db)
        game = make_game(db, steam_appid=None)
        ug = make_user_game(db, user, game)

        await client.post(
            f"/api/library/game/{game.id}/sources",
            json={"platform": platforms.PS4, "format": "physical"},
        )
        response = await client.post(
            f"/api/library/game/{game.id}/sources",
            json={"platform": platforms.PS4, "format": "digital"},
        )

        assert response.status_code == 200
        formats = sorted(s["format"] for s in response.json()["sources"] if s["platform"] == "ps4")
        assert formats == ["digital", "physical"]

    async def test_defaults_to_digital_when_format_is_omitted(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=None)
        make_user_game(db, user, game)

        response = await client.post(
            f"/api/library/game/{game.id}/sources",
            json={"platform": platforms.PS5},
        )

        assert response.status_code == 200
        source = next(s for s in response.json()["sources"] if s["platform"] == "ps5")
        assert source["format"] == "digital"

    async def test_calling_it_again_with_the_same_platform_and_format_is_a_no_op(self, client: AsyncClient, db):
        """Idempotent by design — via upsert_source's find-or-create, not a
        second row."""
        user = make_user(db)
        game = make_game(db, steam_appid=None)
        make_user_game(db, user, game)

        await client.post(
            f"/api/library/game/{game.id}/sources",
            json={"platform": platforms.PS5, "format": "physical"},
        )
        response = await client.post(
            f"/api/library/game/{game.id}/sources",
            json={"platform": platforms.PS5, "format": "physical"},
        )

        assert response.status_code == 200
        matching = [s for s in response.json()["sources"] if s["platform"] == "ps5"]
        assert len(matching) == 1

    async def test_rejects_an_invalid_format(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=None)
        make_user_game(db, user, game)

        response = await client.post(
            f"/api/library/game/{game.id}/sources",
            json={"platform": platforms.PS5, "format": "cartridge"},
        )

        assert response.status_code == 400

    async def test_rejects_an_unrecognized_platform(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=None)
        make_user_game(db, user, game)

        response = await client.post(
            f"/api/library/game/{game.id}/sources",
            json={"platform": "nintendo_switch", "format": "physical"},
        )

        assert response.status_code == 400

    async def test_unknown_game_returns_404(self, client: AsyncClient, db):
        """Unlike the UserGame row, the Game row itself is never invented
        by this endpoint — a game_id that names no real Game still 404s."""
        make_user(db)

        response = await client.post(
            "/api/library/game/999999/sources",
            json={"platform": platforms.PS5, "format": "physical"},
        )

        assert response.status_code == 404

    async def test_creates_the_library_entry_for_a_catalog_only_game(self, client: AsyncClient, db):
        """The core create-on-demand case: a Game exists (from a catalog
        search or add_catalog_game) but the user has never owned it."""
        from models import UserGame

        user = make_user(db)
        game = make_game(db, steam_appid=1245620, name="Elden Ring")
        assert not db.query(UserGame).filter(UserGame.game_id == game.id).count()

        response = await client.post(
            f"/api/library/game/{game.id}/sources",
            json={"platform": platforms.PS5, "format": "physical"},
        )

        assert response.status_code == 200
        data = response.json()
        assert len(data["sources"]) == 1
        assert data["sources"][0]["platform"] == "ps5"
        assert data["sources"][0]["format"] == "physical"
        ug = db.query(UserGame).filter(UserGame.user_id == user.id, UserGame.game_id == game.id).first()
        assert ug is not None
        assert ug.status == "backlog"

    async def test_invalidates_the_stats_cache(self, client: AsyncClient, db):
        """A new source can add a game to the library for the first time,
        or shift playtime/status via recompute() — either way the cached
        stats header needs to reflect it (see TestUpdateUserGame's own
        invalidation test for the confirmed real bug this covers)."""
        user = make_user(db)
        game = make_game(db, steam_appid=None)
        make_user_game(db, user, game)

        with patch("api.stats._invalidate") as mock_invalidate:
            response = await client.post(
                f"/api/library/game/{game.id}/sources",
                json={"platform": platforms.PS5, "format": "physical"},
            )
        assert response.status_code == 200
        mock_invalidate.assert_called_once_with(user.id)


@pytest.mark.asyncio
class TestRemoveSource:
    """
    DELETE /api/library/sources/{source_id} — the counterpart to add_source:
    drops one ownership record. Reported live: toggling a source's format
    (PATCH) fails with a collision error when the target format already
    exists as its own source — the user's actual intent in that case is to
    remove the copy they no longer have, which nothing supported.
    """

    async def test_removes_a_source(self, client: AsyncClient, db):
        from tests.conftest import make_user_game_source

        user = make_user(db)
        game = make_game(db, steam_appid=570)
        ug = make_user_game(db, user, game)
        make_user_game_source(db, ug, platforms.STEAM)
        physical = make_user_game_source(db, ug, platforms.PS4, format="physical")

        response = await client.delete(f"/api/library/sources/{physical.id}")

        assert response.status_code == 200
        platforms_left = {s["platform"] for s in response.json()["sources"]}
        assert platforms_left == {"steam"}

    async def test_refuses_to_remove_the_only_source(self, client: AsyncClient, db):
        from tests.conftest import make_user_game_source

        user = make_user(db)
        game = make_game(db, steam_appid=None)
        ug = make_user_game(db, user, game)
        only = make_user_game_source(db, ug, platforms.PS5)

        response = await client.delete(f"/api/library/sources/{only.id}")

        assert response.status_code == 400
        db.refresh(only)  # still there

    async def test_recomputes_aggregates_after_removal(self, client: AsyncClient, db):
        """Removing a source that was carrying real playtime/achievement
        data must not leave the totals counting a row that no longer
        exists."""
        from tests.conftest import make_user_game_source

        user = make_user(db)
        game = make_game(db, steam_appid=570)
        ug = make_user_game(db, user, game)
        make_user_game_source(db, ug, platforms.STEAM, playtime_minutes=120)
        removed = make_user_game_source(
            db, ug, platforms.PS4, format="physical", playtime_minutes=300,
        )
        from services import library_rollup
        library_rollup.recompute(db, ug)
        db.commit()
        assert ug.playtime_minutes == 420

        response = await client.delete(f"/api/library/sources/{removed.id}")

        assert response.status_code == 200
        assert response.json()["playtime_minutes"] == 120

    async def test_unknown_source_returns_404(self, client: AsyncClient, db):
        make_user(db)
        response = await client.delete("/api/library/sources/999999")
        assert response.status_code == 404

    async def test_invalidates_the_stats_cache(self, client: AsyncClient, db):
        from tests.conftest import make_user_game_source

        user = make_user(db)
        game = make_game(db, steam_appid=570)
        ug = make_user_game(db, user, game)
        make_user_game_source(db, ug, platforms.STEAM)
        physical = make_user_game_source(db, ug, platforms.PS4, format="physical")

        with patch("api.stats._invalidate") as mock_invalidate:
            response = await client.delete(f"/api/library/sources/{physical.id}")
        assert response.status_code == 200
        mock_invalidate.assert_called_once_with(user.id)

    async def test_cannot_remove_another_users_source(self, client: AsyncClient, db):
        from tests.conftest import make_user_game_source

        other_user = User(display_name="Someone Else", avatar_url="", profile_url="")
        db.add(other_user)
        db.commit()
        game = make_game(db, steam_appid=None)
        other_ug = make_user_game(db, other_user, game)
        make_user_game_source(db, other_ug, platforms.STEAM)
        other_source = make_user_game_source(db, other_ug, platforms.PS5, format="physical")

        make_user(db)  # the requesting user, unrelated to the source above
        response = await client.delete(f"/api/library/sources/{other_source.id}")

        assert response.status_code == 404
        db.refresh(other_source)  # still there


@pytest.mark.asyncio
class TestSetSourceCurrent:
    """
    PATCH /api/library/sources/{source_id}/current — a user-set override for
    "which platform am I playing," for the case auto-detecting it from
    last_played can't cover: a manually recorded copy (see add_source) never
    has one, since nothing synced it. Reported live: a physical-only PS5
    copy had no way to be marked as the one being played.
    """

    async def test_marks_a_source_current(self, client: AsyncClient, db):
        from tests.conftest import make_user_game_source

        user = make_user(db)
        game = make_game(db, steam_appid=None)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.PS5, format="physical")
        assert source.is_current is False

        response = await client.patch(
            f"/api/library/sources/{source.id}/current", json={"current": True},
        )

        assert response.status_code == 200
        updated = next(s for s in response.json()["sources"] if s["id"] == source.id)
        assert updated["is_current"] is True
        db.refresh(source)
        assert source.is_current is True

    async def test_marking_one_source_current_clears_the_others(self, client: AsyncClient, db):
        from tests.conftest import make_user_game_source

        user = make_user(db)
        game = make_game(db, steam_appid=570)
        ug = make_user_game(db, user, game)
        steam = make_user_game_source(db, ug, platforms.STEAM)
        physical = make_user_game_source(db, ug, platforms.PS5, format="physical")
        physical.is_current = True
        db.commit()

        response = await client.patch(
            f"/api/library/sources/{steam.id}/current", json={"current": True},
        )

        assert response.status_code == 200
        by_id = {s["id"]: s["is_current"] for s in response.json()["sources"]}
        assert by_id == {steam.id: True, physical.id: False}

    async def test_unmarking_a_source_leaves_none_current(self, client: AsyncClient, db):
        from tests.conftest import make_user_game_source

        user = make_user(db)
        game = make_game(db, steam_appid=None)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.PS5, format="physical")
        source.is_current = True
        db.commit()

        response = await client.patch(
            f"/api/library/sources/{source.id}/current", json={"current": False},
        )

        assert response.status_code == 200
        updated = next(s for s in response.json()["sources"] if s["id"] == source.id)
        assert updated["is_current"] is False

    async def test_unknown_source_returns_404(self, client: AsyncClient, db):
        make_user(db)
        response = await client.patch(
            "/api/library/sources/999999/current", json={"current": True},
        )
        assert response.status_code == 404

    async def test_cannot_mark_another_users_source_current(self, client: AsyncClient, db):
        from tests.conftest import make_user_game_source

        other_user = User(display_name="Someone Else", avatar_url="", profile_url="")
        db.add(other_user)
        db.commit()
        game = make_game(db, steam_appid=None)
        other_ug = make_user_game(db, other_user, game)
        other_source = make_user_game_source(db, other_ug, platforms.PS5, format="physical")

        make_user(db)  # the requesting user, unrelated to the source above
        response = await client.patch(
            f"/api/library/sources/{other_source.id}/current", json={"current": True},
        )

        assert response.status_code == 404
        db.refresh(other_source)
        assert other_source.is_current is False


@pytest.mark.asyncio
class TestRecalculateStatuses:
    @pytest.mark.parametrize(
        (
            "appid",
            "playtime_minutes",
            "ach_count",
            "ach_unlocked",
            "ach_score",
            "last_played",
            "wrong_status",
            "expected_status",
            "expect_updated",
        ),
        [
            (570, 0, 0, 0, 0.0, None, "backlog", "backlog", 0),
            (570, 600, 10, 10, 100.0, None, "backlog", "played", 1),
            (570, 120, 0, 0, 0.0, None, "backlog", "playing", 1),
            (646570, 0, 46, 10, 26.09, None, "backlog", "playing", 1),
            (400, 0, 0, 0, 0.0, "set", "backlog", "playing", 1),
        ],
        ids=[
            "backlog_unchanged",
            "played_from_full_achievements",
            "playing_from_playtime",
            "zero_playtime_achievement_progress",
            "last_played_only_signal",
        ],
    )
    async def test_recalculate_matches_compute_auto_status(
        self,
        client: AsyncClient,
        db,
        appid: int,
        playtime_minutes: int,
        ach_count: int,
        ach_unlocked: int,
        ach_score: float,
        last_played: str | None,
        wrong_status: str,
        expected_status: str,
        expect_updated: int,
    ):
        from datetime import datetime, timezone

        user = make_user(db)
        game = make_game(db, steam_appid=appid)
        ug = make_user_game(
            db, user, game, playtime_minutes=playtime_minutes, status=wrong_status, status_locked=False
        )
        ug.achievement_count = ach_count
        ug.achievement_unlocked = ach_unlocked
        ug.achievement_score = ach_score
        if last_played == "set":
            ug.last_played = datetime(2024, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
        db.commit()

        response = await client.post(f"/api/library/recalculate-statuses")
        assert response.status_code == 200
        body = response.json()
        assert body["updated"] == expect_updated
        db.refresh(ug)
        assert ug.status == expected_status

    async def test_locked_status_not_overwritten(self, client: AsyncClient, db):
        from models import UserGame
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game, playtime_minutes=0, status="paused", status_locked=True)
        await client.post(f"/api/library/recalculate-statuses")
        # Check DB directly
        ug = db.query(UserGame).filter(UserGame.user_id == user.id).first()
        assert ug.status == "paused"


@pytest.mark.asyncio
class TestSyncStatus:
    async def test_returns_not_started_for_unknown_user(self, client: AsyncClient):
        """
        A signed session always resolves to an account.

        Identity comes from the session, so "unknown user" cannot happen the way it
        did when the caller put an arbitrary id in the URL: first contact creates
        the account.
        """
        response = await client.get("/api/library/sync-status")
        assert response.status_code == 200
        # The account is created on contact but has never synced.
        assert response.json()["status"] == "syncing"

    async def test_returns_syncing_when_user_has_no_last_sync_at(self, client: AsyncClient, db):
        make_user(db)
        response = await client.get(f"/api/library/sync-status")
        assert response.status_code == 200
        assert response.json()["status"] == "syncing"

    async def test_returns_complete_after_sync(self, client: AsyncClient, db):
        from datetime import datetime, timezone
        user = make_user(db)
        steam_account(db, STEAM_ID).last_sync_at = datetime.now(timezone.utc)
        steam_account(db, STEAM_ID).sync_started_at = None
        db.commit()
        response = await client.get(f"/api/library/sync-status")
        assert response.status_code == 200
        assert response.json()["status"] == "complete"

    async def test_returns_syncing_when_library_sync_in_progress(self, client: AsyncClient, db):
        from datetime import datetime, timezone

        user = make_user(db)
        steam_account(db, STEAM_ID).last_sync_at = datetime.now(timezone.utc)
        steam_account(db, STEAM_ID).sync_started_at = datetime.now(timezone.utc)
        db.commit()
        response = await client.get(f"/api/library/sync-status")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "syncing"
        assert "game_count" in body

    async def test_clears_stale_sync_claim(self, client: AsyncClient, db):
        """Stale started-at is cleared so a crashed sync does not block forever."""
        from datetime import datetime, timedelta, timezone

        user = make_user(db)
        steam_account(db, STEAM_ID).last_sync_at = datetime.now(timezone.utc)
        steam_account(db, STEAM_ID).sync_started_at = datetime.now(timezone.utc) - timedelta(minutes=91)
        db.commit()
        response = await client.get(f"/api/library/sync-status")
        assert response.status_code == 200
        assert response.json()["status"] == "complete"
        assert steam_account(db, STEAM_ID).sync_started_at is None

    async def test_clears_a_steam_claim_left_behind_by_a_restart(self, client: AsyncClient, db):
        """A sync killed by a rebuild stops refreshing its claim; the page must recover within minutes."""
        from datetime import datetime, timedelta, timezone

        user = make_user(db)
        steam_account(db, STEAM_ID).last_sync_at = datetime.now(timezone.utc) - timedelta(hours=2)
        steam_account(db, STEAM_ID).sync_started_at = datetime.now(timezone.utc) - timedelta(minutes=20)
        db.commit()
        response = await client.get("/api/library/sync-status")
        body = response.json()
        assert body["status"] == "complete"
        assert {s["platform"]: s["status"] for s in body["sources"]}["steam"] == "synced"
        assert steam_account(db, STEAM_ID).sync_started_at is None

    async def test_returns_error_when_last_sync_failed(self, client: AsyncClient, db):
        from datetime import datetime, timezone

        user = make_user(db)
        steam_account(db, STEAM_ID).last_sync_at = datetime.now(timezone.utc)
        steam_account(db, STEAM_ID).sync_started_at = None
        steam_account(db, STEAM_ID).sync_last_error = "Library sync failed. Check logs."
        db.commit()
        response = await client.get(f"/api/library/sync-status")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "error"
        assert body["error"] == "Library sync failed. Check logs."


@pytest.mark.asyncio
class TestTriggerSync:
    async def test_sync_requires_authentication(self):
        """Verify endpoint rejects unauthenticated requests."""
        from httpx import AsyncClient as PureClient, ASGITransport
        from main import app
        transport = ASGITransport(app=app)
        async with PureClient(transport=transport, base_url="http://test") as unauthenticated:
            response = await unauthenticated.post(f"/api/library/sync")
        assert response.status_code == 401

    async def test_sync_returns_202(self, client: AsyncClient, db):
        from unittest.mock import patch

        with patch("api.library._sync_library_bg", new=_noop_sync_clear_flag):
            response = await client.post(f"/api/library/sync")
        await _noop_sync_clear_flag(STEAM_ID)
        # Either 202 (new sync) or 200 (recently synced)
        assert response.status_code in (200, 202)

    async def test_sync_creates_user_if_not_exists(self, client: AsyncClient):
        from unittest.mock import patch

        with patch("api.library._sync_library_bg", new=_noop_sync_clear_flag):
            response = await client.post(f"/api/library/sync")
        await _noop_sync_clear_flag(DEFAULT_STEAM_ID)
        assert response.status_code in (200, 202)
        body = response.json()
        assert body["steam_id"] == DEFAULT_STEAM_ID

    async def test_recently_synced_user_returns_status(self, client: AsyncClient, db):
        from datetime import datetime, timezone
        user = make_user(db)
        steam_account(db, STEAM_ID).last_sync_at = datetime.now(timezone.utc)
        db.commit()

        with (
            patch("api.library.datetime") as mock_dt,
            patch("api.library._sync_library_bg", new=_noop_sync_clear_flag),
        ):
            mock_dt.now.return_value = datetime.now(timezone.utc)
            mock_dt.timezone = timezone
            response = await client.post(f"/api/library/sync")
        await _noop_sync_clear_flag(STEAM_ID)
        assert response.status_code in (200, 202)
        assert response.json()["status"] == "recently_synced"

    async def test_force_bypasses_recent_sync_throttle(self, client: AsyncClient, db):
        from datetime import datetime, timedelta, timezone
        from unittest.mock import patch

        user = make_user(db)
        steam_account(db, STEAM_ID).last_sync_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
        with patch("api.library._sync_library_bg", new=_noop_sync_clear_flag):
            response = await client.post(f"/api/library/sync?force=true")
        await _noop_sync_clear_flag(STEAM_ID)
        assert response.status_code == 202
        assert response.json()["status"] == "syncing"

    async def test_recent_naive_last_sync_does_not_500(self, client: AsyncClient, db):
        """PostgreSQL returns naive last_sync_at; mixing with aware UTC must not 500."""
        from datetime import datetime, timedelta, timezone

        user = make_user(db)
        aware = datetime.now(timezone.utc) - timedelta(minutes=1)
        steam_account(db, STEAM_ID).last_sync_at = aware.replace(tzinfo=None)
        db.commit()

        with patch("api.library._sync_library_bg", new=_noop_sync_clear_flag):
            response = await client.post(f"/api/library/sync")
        await _noop_sync_clear_flag(STEAM_ID)
        # Route uses status_code=202 for all successful POST bodies
        assert response.status_code == 202
        assert response.json()["status"] == "recently_synced"


@pytest.mark.asyncio
class TestSyncLibraryBackground:
    async def test_bg_sync_skipped_when_profile_not_found(self, db):
        """
        A signed session always resolves to an account.

        Identity comes from the session, so "unknown user" cannot happen the way it
        did when the caller put an arbitrary id in the URL: first contact creates
        the account.
        """
        from unittest.mock import AsyncMock, patch
        from api.library import _sync_library_bg
        from models import User

        with patch("api.steam.fetch_player_summary", new=AsyncMock(return_value=None)):
            await _sync_library_bg(UNKNOWN_STEAM_ID)

        # Verify no user was created when profile not found
        user = sync_state.get_by_identity(db, platforms.STEAM, UNKNOWN_STEAM_ID)
        assert user is None

    async def test_bg_sync_full_flow_with_mocked_steam(self, db):
        from unittest.mock import AsyncMock, patch
        from api.library import _sync_library_bg

        profile = {"personaname": "Gamer", "avatarfull": "", "profileurl": ""}
        games_raw = [
            {"appid": 570, "name": "Dota 2", "playtime_forever": 120},
            {"appid": 730, "name": "CS2", "playtime_forever": 0},
        ]
        achievements = {"total": 5, "unlocked": 3, "score": 60.0}

        with (
            patch("api.steam.fetch_player_summary", new=AsyncMock(return_value=profile)),
            patch("api.steam.fetch_owned_games", new=AsyncMock(return_value=games_raw)),
            patch("api.steam.fetch_achievements", new=AsyncMock(return_value=achievements)),
            patch("api.library._enrich_batch", new=AsyncMock()),
            patch("api.stats._invalidate"),
        ):
            await _sync_library_bg(STEAM_ID)

    async def test_bg_sync_invalidates_the_discover_cache(self, db):
        """A sync can add/remove owned games, which changes Discover/New
        Releases' owned-edition exclusion — without this, a newly-synced
        game could keep showing up in Discover for up to 30 minutes."""
        from unittest.mock import AsyncMock, patch
        from api.library import _sync_library_bg

        profile = {"personaname": "Gamer", "avatarfull": "", "profileurl": ""}
        games_raw = [{"appid": 570, "name": "Dota 2", "playtime_forever": 120}]
        achievements = {"total": 5, "unlocked": 3, "score": 60.0}

        with (
            patch("api.steam.fetch_player_summary", new=AsyncMock(return_value=profile)),
            patch("api.steam.fetch_owned_games", new=AsyncMock(return_value=games_raw)),
            patch("api.steam.fetch_achievements", new=AsyncMock(return_value=achievements)),
            patch("api.library._enrich_batch", new=AsyncMock()),
            patch("api.stats._invalidate"),
            patch("api.recommendations.invalidate_discover_batches") as mock_invalidate,
        ):
            await _sync_library_bg(STEAM_ID)

        mock_invalidate.assert_called_once()

    async def test_bg_sync_paces_steam_through_the_shared_budget_not_a_local_pause(self, db):
        """Pacing is the steam_web bucket's job (api/steam.py); the loop
        itself must not sleep between games."""
        from unittest.mock import AsyncMock, patch
        from api.library import _sync_library_bg

        profile = {"personaname": "Gamer", "avatarfull": "", "profileurl": ""}
        games_raw = [{"appid": 1000 + i, "name": f"Game {i}", "playtime_forever": 0} for i in range(25)]

        with (
            patch("api.steam.fetch_player_summary", new=AsyncMock(return_value=profile)),
            patch("api.steam.fetch_owned_games", new=AsyncMock(return_value=games_raw)),
            patch("api.steam.fetch_achievements", new=AsyncMock(return_value=None)) as fetch,
            patch("api.library._enrich_batch", new=AsyncMock()),
            patch("api.stats._invalidate"),
            patch("asyncio.sleep", new=AsyncMock()) as local_sleep,
        ):
            await _sync_library_bg(STEAM_ID)

        assert fetch.await_count == 25
        local_sleep.assert_not_awaited()

    async def test_bg_sync_shares_one_call_stats_and_logs_a_summary(self, db, caplog):
        import logging
        from unittest.mock import AsyncMock, patch
        from api.library import _sync_library_bg
        from api.steam import SteamCallStats

        profile = {"personaname": "Gamer", "avatarfull": "", "profileurl": ""}
        games_raw = [
            {"appid": 570, "name": "Dota 2", "playtime_forever": 120},
            {"appid": 730, "name": "CS2", "playtime_forever": 0},
            {"appid": 440, "name": "TF2", "playtime_forever": 0},
        ]

        async def fake_fetch(steam_id, appid, client=None, stats=None):
            stats.requests += 1
            if appid == 440:
                stats.rate_limited += 1
                return None
            return {"total": 5, "unlocked": 3, "score": 60.0}

        with (
            caplog.at_level(logging.INFO, logger="api.steam"),
            patch("api.steam.fetch_player_summary", new=AsyncMock(return_value=profile)),
            patch("api.steam.fetch_owned_games", new=AsyncMock(return_value=games_raw)),
            patch("api.steam.fetch_achievements", new=AsyncMock(side_effect=fake_fetch)) as fetch,
            patch("api.library._enrich_batch", new=AsyncMock()),
            patch("api.stats._invalidate"),
        ):
            await _sync_library_bg(STEAM_ID)

        shared = {id(c.kwargs["stats"]) for c in fetch.await_args_list}
        assert len(shared) == 1
        assert isinstance(fetch.await_args_list[0].kwargs["stats"], SteamCallStats)
        summary = [r.getMessage() for r in caplog.records if "Steam sync summary" in r.getMessage()]
        assert len(summary) == 1
        assert "games=3" in summary[0]
        assert "achievements_fetched=2" in summary[0]
        assert "achievements_skipped=1" in summary[0]
        assert "requests=3" in summary[0]
        assert "rate_limited=1" in summary[0]
        assert "budget_timeouts=0" in summary[0]

    async def test_bg_sync_that_hit_a_call_cap_keeps_playtime_and_says_so(self, db):
        from unittest.mock import AsyncMock, patch
        from api.library import _sync_library_bg
        from services import sync_messages

        profile = {"personaname": "Gamer", "avatarfull": "", "profileurl": ""}
        games_raw = [
            {"appid": 570, "name": "Dota 2", "playtime_forever": 120},
            {"appid": 730, "name": "CS2", "playtime_forever": 30},
        ]

        async def fake_fetch(steam_id, appid, client=None, stats=None):
            if appid == 730:
                stats.stopped = "daily_cap"
                return None
            return {"total": 5, "unlocked": 3, "score": 60.0}

        with (
            patch("api.steam.fetch_player_summary", new=AsyncMock(return_value=profile)),
            patch("api.steam.fetch_owned_games", new=AsyncMock(return_value=games_raw)),
            patch("api.steam.fetch_achievements", new=AsyncMock(side_effect=fake_fetch)),
            patch("api.library._enrich_batch", new=AsyncMock()),
            patch("api.stats._invalidate"),
        ):
            await _sync_library_bg(STEAM_ID)

        account = sync_state.steam_account(db, STEAM_ID)
        assert account.sync_last_error == sync_messages.STEAM_LIMIT_REACHED
        assert account.last_sync_at is not None

    @pytest.mark.parametrize("error,message_name", [
        ("blocked", "STEAM_LIMIT_REACHED"),
        ("failed", "STEAM_UNAVAILABLE"),
    ])
    async def test_bg_sync_stopped_on_the_first_calls_does_not_blame_the_key(self, db, error, message_name):
        from unittest.mock import AsyncMock, patch
        from api.library import _sync_library_bg
        from services import call_guard, call_policy, sync_messages
        from tests.conftest import make_user

        user = make_user(db)
        sync_state.ensure_account(db, user, "steam", STEAM_ID)
        db.commit()
        raised = call_policy.CallBlocked("steam_web", "daily_cap") if error == "blocked" \
            else call_guard.CallFailed("steam_web", "server_error", 503)

        with (
            patch("api.steam.fetch_player_summary", new=AsyncMock(side_effect=raised)),
            patch("api.stats._invalidate"),
        ):
            await _sync_library_bg(STEAM_ID)

        db.expire_all()
        account = sync_state.steam_account(db, STEAM_ID)
        assert account.sync_last_error == getattr(sync_messages, message_name)
        assert "STEAM_API_KEY" not in account.sync_last_error

    async def test_bg_sync_commits_in_batches_not_once_per_game(self, db):
        """Regression guard: upsert_game/upsert_user_game used to each
        commit per call — ~2 round-trip commits per owned game. A 60-game
        sync should commit once per 10-game batch (which also refreshes the
        sync claim), not roughly 2x the game count."""
        from unittest.mock import AsyncMock, patch
        from sqlalchemy.orm import Session
        from api.library import _sync_library_bg

        profile = {"personaname": "Gamer", "avatarfull": "", "profileurl": ""}
        games_raw = [
            {"appid": 1000 + i, "name": f"Game {i}", "playtime_forever": 30}
            for i in range(60)
        ]
        achievements = {"total": 5, "unlocked": 3, "score": 60.0}

        real_commit = Session.commit
        commit_count = 0

        def _counting_commit(self, *a, **k):
            nonlocal commit_count
            commit_count += 1
            return real_commit(self, *a, **k)

        with (
            patch("api.steam.fetch_player_summary", new=AsyncMock(return_value=profile)),
            patch("api.steam.fetch_owned_games", new=AsyncMock(return_value=games_raw)),
            patch("api.steam.fetch_achievements", new=AsyncMock(return_value=achievements)),
            patch("api.library._enrich_batch", new=AsyncMock()),
            patch("api.stats._invalidate"),
            patch.object(Session, "commit", _counting_commit),
        ):
            await _sync_library_bg(STEAM_ID)

        # Previously: ~2 commits/game (120) + a couple more = well over 100.
        # Now: one per 10-game batch (6), one for the account row, plus a
        # few incidental commits elsewhere in the sync (user upsert,
        # sync-state bookkeeping) — about a dozen, not triple digits.
        assert commit_count <= 14, f"expected batched commits, got {commit_count}"

        from models import UserGame
        assert db.query(UserGame).count() == 60


@pytest.mark.asyncio
class TestEnrichBatch:
    async def test_enrich_batch_with_no_pending_games(self, db):
        from api.library import _enrich_batch
        await _enrich_batch(db)

    async def test_enrich_batch_with_pending_games(self, db):
        from api.library import _enrich_batch
        from unittest.mock import AsyncMock, patch

        make_game(db, steam_appid=9999, name="Unenriched Game")
        from models import Game
        game = db.query(Game).filter(Game.steam_appid == 9999).first()
        game.igdb_enriched_at = None
        game.hltb_enriched_at = None
        db.commit()

        with (
            patch("api.igdb.enrich_game", new=AsyncMock()),
            patch("api.hltb.enrich_game_hltb", new=AsyncMock()),
        ):
            await _enrich_batch(db)


@pytest.mark.asyncio
class TestInAppSyncCacheClearing:
    async def test_a_sync_that_fails_part_way_still_clears_the_caches(self, db):
        """The in-app sync commits every ten games, so a failure after some
        commits has already changed the library the caches were built from."""
        from unittest.mock import AsyncMock, patch
        from api.library import _sync_library_bg

        profile = {"personaname": "Gamer", "avatarfull": "", "profileurl": ""}
        games_raw = [{"appid": 1000 + i, "name": f"Game {i}", "playtime_forever": 5} for i in range(12)]
        calls = {"n": 0}

        async def flaky_achievements(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 11:
                raise RuntimeError("steam went away")
            return None

        with (
            patch("api.steam.fetch_player_summary", new=AsyncMock(return_value=profile)),
            patch("api.steam.fetch_owned_games", new=AsyncMock(return_value=games_raw)),
            patch("api.steam.fetch_achievements", new=flaky_achievements),
            patch("api.library._enrich_batch", new=AsyncMock()),
            patch("services.library_cache.library_changed") as changed,
        ):
            await _sync_library_bg(STEAM_ID)

        changed.assert_called_once()


@pytest.mark.asyncio
class TestLibraryListCost:
    """The list endpoint is the heaviest call on the Library page; what it reads
    must not grow with columns the response never shows."""

    @staticmethod
    async def _statements(client: AsyncClient, path: str) -> list[str]:
        from sqlalchemy import event
        from tests.conftest import test_engine

        seen: list[str] = []

        def _record(_conn, _cursor, statement, *_rest):
            seen.append(statement)

        event.listen(test_engine, "before_cursor_execute", _record)
        try:
            response = await client.get(path)
        finally:
            event.remove(test_engine, "before_cursor_execute", _record)
        assert response.status_code == 200
        return seen

    async def test_list_does_not_read_columns_the_response_never_shows(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=1, name="Alpha")
        make_user_game(db, user, game)

        statements = await self._statements(client, "/api/library")

        library_reads = [s for s in statements if "FROM user_games" in s]
        assert library_reads, "expected the list to read user_games"
        # Whole-word match: metadata_embedding_version is a small column the
        # response may still read.
        for statement in library_reads:
            assert not re.search(r"\bmetadata_embedding\b", statement)
            assert not re.search(r"\bigdb_artwork_candidates\b", statement)
