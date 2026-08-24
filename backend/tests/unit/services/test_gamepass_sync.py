"""
Unit tests for services/gamepass_sync.py.

Network layer (catalog.gamepass.com, displaycatalog.mp.microsoft.com) is
mocked via respx — nothing here makes a real call. See
scripts/subscriptions-spike/gamepass.py for the confirmed-live shape these
mocks are based on.
"""
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx

import subscriptions
from models import Game, SubscriptionCatalogEntry
from services import gamepass_sync
from tests.conftest import make_game


# ── _find_or_create_game ───────────────────────────────────────────────────

class TestFindOrCreateGame:
    def test_creates_a_new_game_when_no_match_exists(self, db):
        game = gamepass_sync._find_or_create_game(db, "A Brand New Title")
        db.commit()
        assert game.id is not None
        assert game.name == "A Brand New Title"
        assert db.query(Game).filter_by(name="A Brand New Title").count() == 1

    def test_matches_an_existing_game_case_insensitively(self, db):
        existing = make_game(db, steam_appid=999, name="Baldur's Gate 3")
        found = gamepass_sync._find_or_create_game(db, "baldur's gate 3")
        assert found.id == existing.id
        assert db.query(Game).filter(Game.name.ilike("baldur's gate 3")).count() == 1


# ── _upsert_entry ───────────────────────────────────────────────────────────

class TestUpsertEntry:
    def test_creates_a_new_entry(self, db):
        game = make_game(db, steam_appid=1)
        now = datetime.now(timezone.utc)
        gamepass_sync._upsert_entry(db, game, subscriptions.GAMEPASS_CONSOLE, now)
        db.commit()

        entry = db.query(SubscriptionCatalogEntry).one()
        assert entry.game_id == game.id
        assert entry.source == subscriptions.GAMEPASS_CONSOLE
        assert entry.last_seen_at.replace(tzinfo=timezone.utc) == now

    def test_re_upserting_bumps_last_seen_instead_of_duplicating(self, db):
        game = make_game(db, steam_appid=1)
        first_run = datetime.now(timezone.utc) - timedelta(days=7)
        gamepass_sync._upsert_entry(db, game, subscriptions.GAMEPASS_CONSOLE, first_run)
        db.commit()

        second_run = datetime.now(timezone.utc)
        gamepass_sync._upsert_entry(db, game, subscriptions.GAMEPASS_CONSOLE, second_run)
        db.commit()

        entries = db.query(SubscriptionCatalogEntry).all()
        assert len(entries) == 1
        assert entries[0].last_seen_at.replace(tzinfo=timezone.utc) == second_run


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
