"""
Stored platform tokens are encrypted, never exposed, and a lost key degrades to
"reconnect needed" without breaking the rest of the app
(specs/token-encryption.md, Phase 1). Nothing here contacts a real service.
"""
import logging
from unittest.mock import patch

import pytest
from cryptography.fernet import Fernet
from httpx import AsyncClient
from sqlalchemy import text

import platforms
import schemas
from tests.conftest import reload_token_settings
from models import PlatformAccount
from services import sync_messages, sync_state, token_crypto
from tests.conftest import TEST_TOKEN_KEY, make_user

TOKEN = "made-up-npsso-for-the-encryption-test"


@pytest.fixture(autouse=True)
def _restore_settings(monkeypatch):
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", TEST_TOKEN_KEY)
    reload_token_settings()
    yield
    reload_token_settings()


def _use_other_key(monkeypatch):
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    reload_token_settings()


def _raw(db):
    return [r[0] for r in db.execute(text("SELECT oauth_token FROM platform_accounts WHERE oauth_token IS NOT NULL"))]


async def _link_psn(client):
    with patch(
        "api.platforms.psn.exchange_npsso",
        return_value={"online_id": "Player-One", "account_id": "abc123", "expires_at": None},
    ):
        return await client.post("/api/platforms/playstation/link", json={"npsso": TOKEN})


@pytest.mark.asyncio
class TestLinking:
    async def test_linking_stores_ciphertext_and_the_response_has_no_token(self, client: AsyncClient, db, caplog):
        caplog.set_level(logging.DEBUG)
        response = await _link_psn(client)

        assert response.status_code == 200
        assert TOKEN not in response.text
        stored = _raw(db)
        assert len(stored) == 1 and stored[0].startswith("ng1:") and TOKEN not in stored[0]
        assert TOKEN not in caplog.text

    async def test_the_platform_list_and_sync_status_never_contain_the_token(self, client: AsyncClient, db):
        await _link_psn(client)
        for path in ("/api/platforms", "/api/platforms/playstation/sync-status", "/api/library/sync-status"):
            assert TOKEN not in (await client.get(path)).text

    async def test_with_no_key_linking_is_refused_clearly_and_stores_nothing(self, client: AsyncClient, db, monkeypatch):
        monkeypatch.delenv("TOKEN_ENCRYPTION_KEY")
        reload_token_settings()

        response = await _link_psn(client)

        assert response.status_code == 503
        assert "encryption key" in response.json()["detail"].lower()
        assert TOKEN not in response.text
        assert _raw(db) == []


def test_no_response_schema_has_a_token_field():
    for name in dir(schemas):
        fields = getattr(getattr(schemas, name), "model_fields", None)
        if fields:
            assert not [f for f in fields if "token" in f.lower()], name


def test_a_background_sync_skips_an_unreadable_account_and_notes_why(db, monkeypatch):
    user = make_user(db)
    account = sync_state.ensure_account(db, user, platforms.PLAYSTATION, "abc123")
    account.oauth_token = TOKEN
    db.commit()
    _use_other_key(monkeypatch)
    db.expire_all()
    account = db.query(PlatformAccount).filter_by(platform=platforms.PLAYSTATION).one()
    assert account.oauth_token is token_crypto.UNREADABLE

    from tasks import sync_tasks

    assert sync_tasks.run_psn_sync(db, account) == {"skipped": "token_unreadable"}
    assert account.sync_last_error == sync_messages.TOKEN_UNREADABLE
    assert account.sync_outcome == "sign_in_failed"


@pytest.mark.asyncio
class TestLostKey:
    async def _linked_with_a_lost_key(self, client, db, monkeypatch):
        await _link_psn(client)
        _use_other_key(monkeypatch)

    async def test_platform_list_marks_the_account_as_needing_reconnect(self, client: AsyncClient, db, monkeypatch):
        await self._linked_with_a_lost_key(client, db, monkeypatch)

        psn = next(r for r in (await client.get("/api/platforms")).json() if r["platform"] == "playstation")

        assert psn["linked"] is True and psn["needs_reconnect"] is True
        assert psn["sync_last_error"] == sync_messages.TOKEN_UNREADABLE

    async def test_an_unreadable_sign_in_reads_as_failed_before_any_sync_runs(self, client: AsyncClient, db, monkeypatch):
        await self._linked_with_a_lost_key(client, db, monkeypatch)

        psn = next(r for r in (await client.get("/api/platforms")).json() if r["platform"] == "playstation")

        assert psn["sync_outcome"] == "sign_in_failed"

    async def test_library_sources_show_reconnect_and_the_rest_of_the_app_works(self, client: AsyncClient, db, monkeypatch):
        await self._linked_with_a_lost_key(client, db, monkeypatch)

        response = await client.get("/api/library/sync-status")

        assert response.status_code == 200
        sources = {s["platform"]: s for s in response.json()["sources"]}
        assert sources["playstation"]["status"] == "needs_attention"
        assert sources["playstation"]["error_code"] == "token_expired"
        assert sources["playstation"]["action"] == "reconnect"
        assert sources["steam"]["status"] != "needs_attention"
        assert (await client.get("/api/library")).status_code < 400

    async def test_starting_a_sync_asks_to_link_again_instead_of_failing(self, client: AsyncClient, db, monkeypatch):
        await self._linked_with_a_lost_key(client, db, monkeypatch)

        response = await client.post("/api/platforms/playstation/sync")

        assert response.status_code == 400
        assert "Link the account again" in response.json()["detail"]

    async def test_linking_again_replaces_the_unreadable_value(self, client: AsyncClient, db, monkeypatch):
        await self._linked_with_a_lost_key(client, db, monkeypatch)

        assert (await _link_psn(client)).status_code == 200

        db.expire_all()
        account = db.query(PlatformAccount).filter_by(platform=platforms.PLAYSTATION).one()
        assert account.oauth_token == TOKEN


@pytest.mark.asyncio
class TestHealthReportsTokenState:
    async def test_health_carries_counts_only(self, client: AsyncClient, db):
        import main

        user = make_user(db)
        account = sync_state.ensure_account(db, user, platforms.PLAYSTATION, "abc123")
        account.oauth_token = TOKEN
        db.commit()

        main.run_token_check(db)
        body = (await client.get("/health")).json()

        assert body["status"] == "ok"
        assert body["tokens"] == {"encrypted": 1, "plain": 0, "unreadable": 0, "key": "ok"}
        assert TOKEN not in str(body) and TEST_TOKEN_KEY not in str(body)

    async def test_the_startup_check_never_stops_the_app(self, client: AsyncClient, db, monkeypatch):
        import main

        monkeypatch.setattr(token_crypto, "count_token_states", lambda _db: (_ for _ in ()).throw(RuntimeError("boom")))
        main.run_token_check(db)
        assert (await client.get("/health")).status_code == 200
