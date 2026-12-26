"""
Unit tests for services/ps_plus_sync.py.

PSNAWP itself is faked by patching `_make_client` — same discipline as
test_psn.py, nothing here reaches psnawp's internals or a real server. The
raw GraphQL calls (getPurchasedGameList — not a psnawp-native method, hand-
rolled the same way scripts/subscriptions-spike/psplus.py does) are
mocked via respx. Matching/upsert logic itself is shared with
gamepass_sync.py and covered in test_subscription_matching.py — this file
covers what's specific to PS Plus: the GraphQL pagination, the GamePlatformRef
short-circuit, and per-account scoping.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
import respx

import platforms
import subscriptions
from models import Game, GamePlatformRef, SubscriptionCatalogEntry
from services import ps_plus_sync
from tests.conftest import make_game, make_user


@pytest.fixture(autouse=True)
def no_real_rate_limit(monkeypatch):
    """The request-budget math itself is test_psn_rate_limit.py's concern —
    here it just needs to not require a reachable Redis."""
    monkeypatch.setattr(ps_plus_sync.psn_rate_limit, "before_request", lambda *a, **k: None)
    monkeypatch.setattr(ps_plus_sync.psn_rate_limit, "record", lambda *a, **k: None)
    monkeypatch.setattr(ps_plus_sync.call_guard, "end_call", lambda *a, **k: None)


def _account(user):
    return SimpleNamespace(user_id=user.id, oauth_token="fake-npsso")


def _fake_client():
    """A minimal stand-in for PSNAWP(npsso).me() plus its .authenticator,
    enough for _access_token's lazy-exchange dance."""
    me = MagicMock()
    me.trophy_summary.return_value = SimpleNamespace(trophy_level=100)
    psnawp = MagicMock()
    psnawp.me.return_value = me
    psnawp.authenticator = SimpleNamespace(
        token_response={"access_token": "fake-access-token"}
    )
    return psnawp


def _page_response(games, is_last=True):
    return httpx.Response(200, json={
        "data": {
            "purchasedTitlesRetrieve": {
                "games": games,
                "pageInfo": {"isLast": is_last},
            }
        }
    })


GRAPHQL_URL_RE = r"https://web\.np\.playstation\.com/api/graphql/v1/op.*"


class TestFetchFullCatalog:
    @respx.mock
    def test_paginates_until_the_last_page(self, monkeypatch):
        monkeypatch.setattr(ps_plus_sync, "_make_client", lambda npsso: _fake_client())

        route = respx.get(url__regex=GRAPHQL_URL_RE)
        route.side_effect = [
            _page_response([{"name": "Game A", "titleId": "AAA"}], is_last=False),
            _page_response([{"name": "Game B", "titleId": "BBB"}], is_last=True),
        ]

        games = ps_plus_sync.fetch_full_catalog("fake-npsso")

        assert [g["name"] for g in games] == ["Game A", "Game B"]
        assert route.call_count == 2

    @respx.mock
    def test_every_page_fetch_is_counted_against_the_psn_rate_limit(self, monkeypatch):
        """
        These GraphQL calls are hand-rolled, not psnawp-native — the shared
        rate-limit hook (installed by _make_client) only sees calls that go
        through psnawp's own client methods, so it would silently miss these
        entirely without explicit before_request/record calls per page.
        """
        monkeypatch.setattr(ps_plus_sync, "_make_client", lambda npsso: _fake_client())
        enforce_calls, record_calls = [], []
        monkeypatch.setattr(ps_plus_sync.psn_rate_limit, "before_request", lambda *a, **k: enforce_calls.append(1))
        monkeypatch.setattr(ps_plus_sync.psn_rate_limit, "record", lambda *a, **k: record_calls.append(1))

        respx.get(url__regex=GRAPHQL_URL_RE).mock(
            return_value=_page_response([{"name": "Game A", "titleId": "AAA"}], is_last=True)
        )

        ps_plus_sync.fetch_full_catalog("fake-npsso")

        assert len(enforce_calls) == 1
        assert len(record_calls) == 1

    def test_a_dead_npsso_raises_a_clear_error_not_a_raw_library_exception(self, monkeypatch):
        broken = MagicMock()
        broken.me.return_value.trophy_summary.side_effect = RuntimeError("expired")
        monkeypatch.setattr(ps_plus_sync, "_make_client", lambda npsso: broken)

        with pytest.raises(ps_plus_sync.PSNAuthenticationError, match="expired"):
            ps_plus_sync.fetch_full_catalog("dead-npsso")


class TestSyncCatalog:
    @respx.mock
    def test_uses_an_existing_psn_identity_when_one_exists(self, db, monkeypatch):
        """
        The common case: a subscription title the account has already
        played, so PSN library sync already recorded a GamePlatformRef.

        The existing game's name deliberately differs from what the catalog
        reports for the same titleId (PSN's own display name vs whatever
        name the game was originally stored under) — if the id-based
        short-circuit weren't actually wired up, name-based fallback
        matching would miss this and create a wrong second row instead.
        """
        monkeypatch.setattr(ps_plus_sync, "_make_client", lambda npsso: _fake_client())
        user = make_user(db)
        existing_game = make_game(db, steam_appid=None, name="Existing DB Name")
        db.add(GamePlatformRef(game_id=existing_game.id, platform=platforms.PLAYSTATION, platform_game_id="TITLE001"))
        db.commit()

        respx.get(url__regex=GRAPHQL_URL_RE).mock(
            return_value=_page_response([{"name": "PSN's Catalog Display Name", "titleId": "TITLE001"}])
        )

        result = ps_plus_sync.sync_catalog(db, _account(user))

        assert result["seen"] == 1
        entry = db.query(SubscriptionCatalogEntry).one()
        assert entry.game_id == existing_game.id
        assert entry.user_id == user.id
        # No second Game row was created under the catalog's own name.
        assert db.query(Game).count() == 1

    @respx.mock
    def test_creates_a_bare_game_for_a_never_played_title(self, db, monkeypatch):
        monkeypatch.setattr(ps_plus_sync, "_make_client", lambda npsso: _fake_client())
        user = make_user(db)

        respx.get(url__regex=GRAPHQL_URL_RE).mock(
            return_value=_page_response([{"name": "Never Played This", "titleId": "TITLE999"}])
        )

        result = ps_plus_sync.sync_catalog(db, _account(user))

        assert result["seen"] == 1
        game = db.query(Game).filter_by(name="Never Played This").one()
        entry = db.query(SubscriptionCatalogEntry).filter_by(game_id=game.id).one()
        assert entry.user_id == user.id

    @respx.mock
    def test_entries_are_scoped_to_the_syncing_account(self, db, monkeypatch):
        """Two different users, two different (potentially overlapping)
        catalogs — one account's sync must not touch another's entries."""
        monkeypatch.setattr(ps_plus_sync, "_make_client", lambda npsso: _fake_client())
        user_a = make_user(db, steam_id="1111", name="A")
        user_b = make_user(db, steam_id="2222", name="B")

        respx.get(url__regex=GRAPHQL_URL_RE).mock(
            return_value=_page_response([{"name": "Shared Catalog Game", "titleId": "TITLE001"}])
        )
        ps_plus_sync.sync_catalog(db, _account(user_a))

        respx.get(url__regex=GRAPHQL_URL_RE).mock(
            return_value=_page_response([{"name": "Shared Catalog Game", "titleId": "TITLE001"}])
        )
        ps_plus_sync.sync_catalog(db, _account(user_b))

        entries = db.query(SubscriptionCatalogEntry).filter_by(source=subscriptions.PS_PLUS).all()
        assert len(entries) == 2
        assert {e.user_id for e in entries} == {user_a.id, user_b.id}

    @respx.mock
    def test_removes_entries_no_longer_in_this_accounts_catalog(self, db, monkeypatch):
        monkeypatch.setattr(ps_plus_sync, "_make_client", lambda npsso: _fake_client())
        user = make_user(db)
        stale_game = make_game(db, steam_appid=None, name="Left The Catalog")
        from datetime import datetime, timedelta, timezone
        db.add(SubscriptionCatalogEntry(
            game_id=stale_game.id, source=subscriptions.PS_PLUS, user_id=user.id,
            last_seen_at=datetime.now(timezone.utc) - timedelta(days=30),
        ))
        db.commit()

        respx.get(url__regex=GRAPHQL_URL_RE).mock(
            return_value=_page_response([{"name": "Still In Catalog", "titleId": "TITLE001"}])
        )

        result = ps_plus_sync.sync_catalog(db, _account(user))

        assert result["removed"] == 1
        assert db.query(SubscriptionCatalogEntry).filter_by(game_id=stale_game.id).count() == 0


class TestAccessTokenFailureReasons:
    def _fail_with(self, monkeypatch, error):
        client = _fake_client()
        client.me.return_value.trophy_summary.side_effect = error
        monkeypatch.setattr(ps_plus_sync, "_make_client", lambda npsso: client)
        return ps_plus_sync._access_token("fake-npsso")

    def test_a_rejected_session_still_says_it_expired(self, monkeypatch):
        from psnawp_api.core import psnawp_exceptions as px
        from services import psn, sync_messages

        with pytest.raises(psn.PSNAuthenticationError) as caught:
            self._fail_with(monkeypatch, px.PSNAWPUnauthorizedError("{}"))
        assert str(caught.value) == sync_messages.PSN_SESSION_EXPIRED

    def test_a_budget_stop_is_not_called_an_expired_session(self, monkeypatch):
        from services import psn, psn_rate_limit

        with pytest.raises(psn.PSNBudgetStopped):
            self._fail_with(monkeypatch, psn_rate_limit.PSNRateLimitExceeded("full"))
