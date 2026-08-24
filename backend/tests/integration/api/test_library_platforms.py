"""
Which platforms a library entry came from.

A game owned on both Steam and Xbox stays one entry with two sources, so the
card has to say which — otherwise the library shows 236 games with no way to
tell where any of them came from, and a cross-platform entry is
indistinguishable from a Steam-only one.
"""
import pytest
from httpx import AsyncClient

import platforms
from services import library_rollup
from tests.conftest import make_game, make_user, make_user_game


def _with_sources(db, user, game, *platform_names, playtime=120):
    entry = make_user_game(db, user, game)
    for name in platform_names:
        library_rollup.upsert_source(db, entry, name, playtime_minutes=playtime)
    db.commit()
    return entry


@pytest.mark.asyncio
class TestPlatformsOnLibraryEntries:
    async def test_a_steam_game_reports_steam(self, client: AsyncClient, db):
        user = make_user(db)
        _with_sources(db, user, make_game(db, name="Hades"), platforms.STEAM)

        row = (await client.get("/api/library")).json()[0]

        assert row["platforms"] == ["steam"]

    async def test_an_xbox_game_reports_xbox(self, client: AsyncClient, db):
        user = make_user(db)
        _with_sources(db, user, make_game(db, steam_appid=None, name="Avowed"), platforms.XBOX)

        row = (await client.get("/api/library")).json()[0]

        assert row["platforms"] == ["xbox"]

    async def test_a_game_owned_on_both_reports_both(self, client: AsyncClient, db):
        """One entry, two sources — the case the whole source table exists for."""
        user = make_user(db)
        _with_sources(db, user, make_game(db, name="Hades"), platforms.STEAM, platforms.XBOX)

        row = (await client.get("/api/library")).json()[0]

        assert row["platforms"] == ["steam", "xbox"]

    async def test_an_entry_with_no_sources_reports_nothing(self, client: AsyncClient, db):
        """Not a crash: rows predating the source table can still render."""
        user = make_user(db)
        make_user_game(db, user, make_game(db, name="Orphan"))

        row = (await client.get("/api/library")).json()[0]

        assert row["platforms"] == []

    async def test_the_order_is_stable(self, client: AsyncClient, db):
        """An unstable list reshuffles a card's badges on every poll."""
        user = make_user(db)
        _with_sources(db, user, make_game(db, name="Hades"), platforms.XBOX, platforms.STEAM)

        first = (await client.get("/api/library")).json()[0]["platforms"]
        second = (await client.get("/api/library")).json()[0]["platforms"]

        assert first == second == ["steam", "xbox"]


@pytest.mark.asyncio
class TestPlatformsOnOtherLibraryRoutes:
    async def test_the_single_game_route_carries_them(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, name="Hades")
        _with_sources(db, user, game, platforms.STEAM, platforms.XBOX)

        row = (await client.get(f"/api/library/game/{game.id}")).json()

        assert row["platforms"] == ["steam", "xbox"]

    async def test_hidden_games_carry_them(self, client: AsyncClient, db):
        user = make_user(db)
        entry = _with_sources(db, user, make_game(db, name="Hades"), platforms.STEAM)
        entry.hidden = True
        db.commit()

        row = (await client.get("/api/library/hidden")).json()[0]

        assert row["platforms"] == ["steam"]

    async def test_an_owned_catalog_row_carries_them(self, client: AsyncClient, db):
        user = make_user(db)
        _with_sources(db, user, make_game(db, name="Hades"), platforms.XBOX)

        row = (await client.get("/api/catalog", params={"search": "Hades"})).json()[0]

        assert row["in_library"] is True
        assert row["platforms"] == ["xbox"]

    async def test_an_unowned_catalog_row_reports_nothing(self, client: AsyncClient, db):
        make_user(db)
        make_game(db, name="Unowned Thing")

        row = (await client.get("/api/catalog", params={"search": "Unowned"})).json()[0]

        assert row["platforms"] == []
