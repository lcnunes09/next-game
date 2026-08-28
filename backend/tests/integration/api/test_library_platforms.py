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
import subscriptions
from models import SubscriptionCatalogEntry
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


@pytest.mark.asyncio
class TestSubscriptionSourcesOnLibraryEntries:
    async def test_an_owned_game_on_the_global_gamepass_catalog_reports_it(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, name="Starfield")
        _with_sources(db, user, game, platforms.XBOX)
        db.add(SubscriptionCatalogEntry(game_id=game.id, source=subscriptions.GAMEPASS_CONSOLE, user_id=None))
        db.commit()

        row = (await client.get("/api/library")).json()[0]

        assert row["subscription_sources"] == [subscriptions.GAMEPASS_CONSOLE]

    async def test_an_owned_game_not_in_any_subscription_catalog_reports_null(self, client: AsyncClient, db):
        user = make_user(db)
        _with_sources(db, user, make_game(db, name="Hades"), platforms.STEAM)

        row = (await client.get("/api/library")).json()[0]

        assert row["subscription_sources"] is None

    async def test_another_users_ps_plus_entry_does_not_leak_in(self, client: AsyncClient, db):
        user = make_user(db)
        other_user = make_user(db, steam_id="76561198099999999")
        game = make_game(db, name="Returnal")
        _with_sources(db, user, game, platforms.PS5)
        db.add(SubscriptionCatalogEntry(game_id=game.id, source=subscriptions.PS_PLUS, user_id=other_user.id))
        db.commit()

        row = (await client.get("/api/library")).json()[0]

        assert row["subscription_sources"] is None

    async def test_this_users_own_ps_plus_entry_is_included(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, name="Returnal")
        _with_sources(db, user, game, platforms.PS5)
        db.add(SubscriptionCatalogEntry(game_id=game.id, source=subscriptions.PS_PLUS, user_id=user.id))
        db.commit()

        row = (await client.get("/api/library")).json()[0]

        assert row["subscription_sources"] == [subscriptions.PS_PLUS]
