"""
Unit tests for services/gamepass_sync.py.

Network layer (catalog.gamepass.com, displaycatalog.mp.microsoft.com) is
mocked via respx — nothing here makes a real call. See
scripts/subscriptions-spike/gamepass.py for the confirmed-live shape these
mocks are based on. Matching/upsert logic itself (find-or-create, dedup,
sweep) is shared with ps_plus_sync.py and covered in
test_subscription_matching.py — this file only covers what's specific to
Game Pass: the two-endpoint fetch and its own catalog shape.
"""
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx

import subscriptions
from models import Game, SubscriptionCatalogEntry
from services import gamepass_sync
from tests.conftest import make_game


# ── sync_source (end-to-end, network mocked) ────────────────────────────────

@pytest.mark.asyncio
class TestSyncSource:
    @respx.mock
    async def test_creates_entries_from_the_catalog(self, db):
        respx.get(url__regex=r"https://catalog\.gamepass\.com/sigls/v2.*").mock(
            return_value=httpx.Response(200, json=[
                {"siglId": "abc", "title": "All Console Games"},
                {"id": "9NPDN9R45JX4"},
                {"id": "9P8LR42PTRGJ"},
            ])
        )
        respx.get(url__regex=r"https://displaycatalog\.mp\.microsoft\.com/v7\.0/products.*").mock(
            return_value=httpx.Response(200, json={
                "Products": [
                    {"ProductId": "9NPDN9R45JX4", "LocalizedProperties": [{"ProductTitle": "1000xRESIST"}]},
                    {"ProductId": "9P8LR42PTRGJ", "LocalizedProperties": [{"ProductTitle": "33 Immortals"}]},
                ]
            })
        )

        result = await gamepass_sync.sync_source(db, subscriptions.GAMEPASS_CONSOLE)

        assert result["seen"] == 2
        names = {g.name for g in db.query(Game).all()}
        assert names == {"1000xRESIST", "33 Immortals"}
        assert db.query(SubscriptionCatalogEntry).count() == 2

    @respx.mock
    async def test_two_product_ids_resolving_to_the_same_title_do_not_collide(self, db):
        """
        Confirmed against the real catalog: a bundle and its base game can
        share an identical display name under two different product ids.
        Upserting the same (game_id, source) twice in one run used to hit
        the unique constraint, since the first insert hadn't flushed yet
        when the second query checked whether an entry already existed.
        """
        respx.get(url__regex=r"https://catalog\.gamepass\.com/sigls/v2.*").mock(
            return_value=httpx.Response(200, json=[
                {"siglId": "abc", "title": "All Console Games"},
                {"id": "AAAA"},
                {"id": "BBBB"},
            ])
        )
        respx.get(url__regex=r"https://displaycatalog\.mp\.microsoft\.com/v7\.0/products.*").mock(
            return_value=httpx.Response(200, json={
                "Products": [
                    {"ProductId": "AAAA", "LocalizedProperties": [{"ProductTitle": "Same Name"}]},
                    {"ProductId": "BBBB", "LocalizedProperties": [{"ProductTitle": "Same Name"}]},
                ]
            })
        )

        result = await gamepass_sync.sync_source(db, subscriptions.GAMEPASS_CONSOLE)

        assert result["seen"] == 2
        assert db.query(Game).filter_by(name="Same Name").count() == 1
        assert db.query(SubscriptionCatalogEntry).count() == 1

    @respx.mock
    async def test_links_to_an_owned_game_despite_the_catalogs_own_edition_suffix(self, db):
        """The real reported bug: Microsoft's own catalog title carries an
        edition suffix ("Avowed Standard Edition") the user's actual owned
        Xbox library entry ("Avowed") never has — the sync must link to that
        existing row, not silently create a second, never-owned one."""
        owned = make_game(db, steam_appid=None, name="Avowed")

        respx.get(url__regex=r"https://catalog\.gamepass\.com/sigls/v2.*").mock(
            return_value=httpx.Response(200, json=[
                {"siglId": "abc", "title": "All Console Games"},
                {"id": "9NPDN9R45JX4"},
            ])
        )
        respx.get(url__regex=r"https://displaycatalog\.mp\.microsoft\.com/v7\.0/products.*").mock(
            return_value=httpx.Response(200, json={
                "Products": [
                    {"ProductId": "9NPDN9R45JX4", "LocalizedProperties": [{"ProductTitle": "Avowed Standard Edition"}]},
                ]
            })
        )

        await gamepass_sync.sync_source(db, subscriptions.GAMEPASS_CONSOLE)

        assert db.query(Game).filter(Game.name == "Avowed Standard Edition").count() == 0
        entry = db.query(SubscriptionCatalogEntry).filter_by(game_id=owned.id).one()
        assert entry.source == subscriptions.GAMEPASS_CONSOLE

    @respx.mock
    async def test_removes_entries_no_longer_in_the_catalog(self, db):
        stale_game = make_game(db, steam_appid=1, name="Left The Catalog")
        db.add(SubscriptionCatalogEntry(
            game_id=stale_game.id,
            source=subscriptions.GAMEPASS_CONSOLE,
            last_seen_at=datetime.now(timezone.utc) - timedelta(days=30),
        ))
        db.commit()

        respx.get(url__regex=r"https://catalog\.gamepass\.com/sigls/v2.*").mock(
            return_value=httpx.Response(200, json=[
                {"siglId": "abc", "title": "All Console Games"},
                {"id": "9NPDN9R45JX4"},
            ])
        )
        respx.get(url__regex=r"https://displaycatalog\.mp\.microsoft\.com/v7\.0/products.*").mock(
            return_value=httpx.Response(200, json={
                "Products": [
                    {"ProductId": "9NPDN9R45JX4", "LocalizedProperties": [{"ProductTitle": "Still Here"}]},
                ]
            })
        )

        result = await gamepass_sync.sync_source(db, subscriptions.GAMEPASS_CONSOLE)

        assert result["removed"] == 1
        assert db.query(SubscriptionCatalogEntry).filter_by(game_id=stale_game.id).count() == 0
