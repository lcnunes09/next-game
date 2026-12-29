"""
Integration tests for /api/platforms/* — previously untested at this level.

sync/sync-status/unlink were generalised from Xbox-only `/xbox/...` routes to
`/{platform}/...`, shared with PlayStation. The plan's own stated proof for
that move is that Xbox keeps working unchanged, so every Xbox behaviour here
is checked against the same expectations it had before the move, and every
PSN one is checked through the identical generalised path.

Everything that would touch a real PSN or Xbox server is mocked — nothing
here makes a network call.
"""
import hashlib
import hmac
from unittest.mock import patch

import pytest
from httpx import AsyncClient

import platforms
from api import platforms as api_platforms
from services import sync_state
from tests.conftest import make_user


@pytest.mark.asyncio
class TestListPlatforms:
    async def test_playstation_needs_no_app_level_config_to_be_available(self, client: AsyncClient, db):
        """Unlike Xbox, there is no client id/secret to register — availability
        depends only on a provider existing, not on .env being set up."""
        make_user(db)

        rows = (await client.get("/api/platforms")).json()

        psn = next(r for r in rows if r["platform"] == "playstation")
        assert psn["available"] is True
        assert psn["unavailable_reason"] is None

    async def test_a_linked_account_reports_how_its_last_sync_ended(self, client: AsyncClient, db):
        from services import sync_state

        user = make_user(db)
        account = sync_state.ensure_account(db, user, platforms.XBOX, "x-1")
        sync_state.record_result(account, sync_state.THROTTLED, "Xbox asked the app to slow down.")
        db.commit()

        rows = (await client.get("/api/platforms")).json()

        xbox = next(r for r in rows if r["platform"] == "xbox")
        assert xbox["sync_outcome"] == "throttled"
        assert next(r for r in rows if r["platform"] == "playstation")["sync_outcome"] is None

    async def test_an_unlinked_platform_reports_correctly(self, client: AsyncClient, db):
        make_user(db)

        rows = (await client.get("/api/platforms")).json()

        psn = next(r for r in rows if r["platform"] == "playstation")
        assert psn["linked"] is False
        assert psn["display_name"] is None

    async def test_a_linked_platform_reports_its_display_name(self, client: AsyncClient, db):
        user = make_user(db)
        sync_state.ensure_account(db, user, platforms.PLAYSTATION, "abc123", display_name="Sonctka-US")
        db.commit()

        rows = (await client.get("/api/platforms")).json()

        psn = next(r for r in rows if r["platform"] == "playstation")
        assert psn["linked"] is True
        assert psn["display_name"] == "Sonctka-US"

    async def test_a_malformed_xbox_client_id_makes_xbox_unavailable_and_says_why(self, client: AsyncClient, db):
        make_user(db)
        with patch.object(api_platforms.settings, "xbox_client_id", "not-a-guid"), \
             patch.object(api_platforms.settings, "xbox_client_secret", "s~ecret"):
            rows = (await client.get("/api/platforms")).json()

        xbox = next(r for r in rows if r["platform"] == "xbox")
        assert xbox["available"] is False
        assert xbox["unavailable_reason"] == "not_configured"
        assert "XBOX_CLIENT_ID" in xbox["unavailable_detail"]
        assert "not-a-guid" not in str(rows)

    async def test_a_linked_xbox_account_still_gets_the_reason_when_config_is_bad(self, client: AsyncClient, db):
        user = make_user(db)
        sync_state.ensure_account(db, user, platforms.XBOX, "xuid1", display_name="Gamer")
        db.commit()
        with patch.object(api_platforms.settings, "xbox_client_id", "op://NextGame/env/XBOX_CLIENT_ID"), \
             patch.object(api_platforms.settings, "xbox_client_secret", "s~ecret"):
            rows = (await client.get("/api/platforms")).json()

        xbox = next(r for r in rows if r["platform"] == "xbox")
        assert xbox["linked"] is True
        assert "1Password" in xbox["unavailable_detail"]

    async def test_a_working_xbox_config_has_no_detail(self, client: AsyncClient, db):
        make_user(db)
        with patch.object(api_platforms.settings, "xbox_client_id", "12345678-1234-1234-1234-123456789abc"), \
             patch.object(api_platforms.settings, "xbox_client_secret", "s~ecret"):
            rows = (await client.get("/api/platforms")).json()

        xbox = next(r for r in rows if r["platform"] == "xbox")
        assert xbox["available"] is True
        assert xbox["unavailable_detail"] is None


@pytest.mark.asyncio
class TestLinkPlaystation:
    async def test_a_working_npsso_links_the_account(self, client: AsyncClient, db):
        with patch(
            "api.platforms.psn.exchange_npsso",
            return_value={"online_id": "Sonctka-US", "account_id": "abc123", "expires_at": None},
        ):
            response = await client.post("/api/platforms/playstation/link", json={"npsso": "fake-value"})

        assert response.status_code == 200
        assert response.json()["display_name"] == "Sonctka-US"

    async def test_it_actually_creates_the_platform_account(self, client: AsyncClient, db):
        from models import PlatformAccount

        with patch(
            "api.platforms.psn.exchange_npsso",
            return_value={"online_id": "Sonctka-US", "account_id": "abc123", "expires_at": None},
        ):
            await client.post("/api/platforms/playstation/link", json={"npsso": "fake-value"})

        account = db.query(PlatformAccount).filter_by(platform=platforms.PLAYSTATION).one()
        assert account.oauth_token == "fake-value"
        assert account.platform_user_id == "abc123"

    async def test_a_bad_npsso_is_refused_with_a_clear_message(self, client: AsyncClient, db):
        from services.psn import PSNAuthenticationError

        with patch(
            "api.platforms.psn.exchange_npsso",
            side_effect=PSNAuthenticationError("That PlayStation code didn't work."),
        ):
            response = await client.post("/api/platforms/playstation/link", json={"npsso": "bad-value"})

        assert response.status_code == 400
        assert "didn't work" in response.json()["detail"]

    async def test_a_budget_stop_is_a_temporary_failure_not_a_rejected_code(self, client: AsyncClient, db):
        from models import PlatformAccount
        from services.psn import PSNBudgetStopped

        with patch("api.platforms.psn.exchange_npsso", side_effect=PSNBudgetStopped("Paused for safety.")):
            response = await client.post("/api/platforms/playstation/link", json={"npsso": "fresh-value"})

        assert response.status_code == 503
        assert response.json()["detail"] == "Paused for safety."
        assert db.query(PlatformAccount).filter_by(platform=platforms.PLAYSTATION).count() == 0

    async def test_a_bad_npsso_does_not_create_an_account(self, client: AsyncClient, db):
        from models import PlatformAccount
        from services.psn import PSNAuthenticationError

        with patch("api.platforms.psn.exchange_npsso", side_effect=PSNAuthenticationError("nope")):
            await client.post("/api/platforms/playstation/link", json={"npsso": "bad-value"})

        assert db.query(PlatformAccount).filter_by(platform=platforms.PLAYSTATION).count() == 0

    async def test_the_npsso_never_reaches_a_response_body(self, client: AsyncClient, db):
        """The credential goes in once and is never echoed back — a leaked
        response log must not also leak the npsso."""
        with patch(
            "api.platforms.psn.exchange_npsso",
            return_value={"online_id": "X", "account_id": "1", "expires_at": None},
        ):
            response = await client.post("/api/platforms/playstation/link", json={"npsso": "super-secret-value"})

        assert "super-secret-value" not in response.text


@pytest.mark.asyncio
class TestLinkNintendo:
    """
    Unlike PlayStation's single paste step, Nintendo is a genuine hybrid:
    GET builds a real authorization URL server-side (like Xbox), and POST
    takes a pasted-back redirect instead of a callback (like PlayStation) —
    see api/platforms.py's own module docstring and
    specs/nintendo-switch-sync.md.
    """

    async def test_start_link_returns_a_real_authorization_url(self, client: AsyncClient, db):
        make_user(db)

        response = await client.get("/api/platforms/nintendo/link")

        assert response.status_code == 200
        url = response.json()["authorization_url"]
        assert url.startswith("https://accounts.nintendo.com/connect/1.0.0/authorize?")
        assert "response_type=session_token_code" in url
        assert "state=" in url

    async def _redirect_url_from(self, client: AsyncClient, *, code: str = "fake-code") -> str:
        """Round-trips through the real GET endpoint, exactly as a browser
        would, so the embedded `state` is one this session's secret key
        actually signed — not hand-constructed to match it."""
        from urllib.parse import parse_qs, urlparse

        start = await client.get("/api/platforms/nintendo/link")
        query = parse_qs(urlparse(start.json()["authorization_url"]).query)
        state = query["state"][0]
        return f"npf54789befb391a838://auth?session_token_code={code}&state={state}"

    async def test_a_working_redirect_links_the_account(self, client: AsyncClient, db):
        make_user(db)
        redirect_url = await self._redirect_url_from(client)

        with patch(
            "api.platforms.nintendo.link_account",
            return_value={"session_token": "real-token", "expires_at": None, "na_id": "na-123", "nickname": "Player One"},
        ):
            response = await client.post("/api/platforms/nintendo/link", json={"redirect_url": redirect_url})

        assert response.status_code == 200
        assert response.json()["display_name"] == "Player One"

    async def test_it_actually_creates_the_platform_account(self, client: AsyncClient, db):
        from models import PlatformAccount

        make_user(db)
        redirect_url = await self._redirect_url_from(client)

        with patch(
            "api.platforms.nintendo.link_account",
            return_value={"session_token": "real-token", "expires_at": None, "na_id": "na-123", "nickname": "Player One"},
        ):
            await client.post("/api/platforms/nintendo/link", json={"redirect_url": redirect_url})

        account = db.query(PlatformAccount).filter_by(platform=platforms.SWITCH).one()
        assert account.oauth_token == "real-token"
        assert account.platform_user_id == "na-123"

    async def test_a_url_that_is_not_the_pasted_redirect_is_rejected(self, client: AsyncClient, db):
        make_user(db)

        response = await client.post(
            "/api/platforms/nintendo/link", json={"redirect_url": "https://example.com/not-it"}
        )

        assert response.status_code == 400

    async def test_the_fragment_form_nintendo_really_produces_links_the_account(self, client: AsyncClient, db):
        from urllib.parse import parse_qs, urlparse

        make_user(db)
        start = await client.get("/api/platforms/nintendo/link")
        state = parse_qs(urlparse(start.json()["authorization_url"]).query)["state"][0]
        redirect_url = f"npf54789befb391a838://auth#session_state=s1&session_token_code=eyJ.a.b&state={state}"

        with patch(
            "api.platforms.nintendo.link_account",
            return_value={"session_token": "real-token", "expires_at": None, "na_id": "na-123", "nickname": "Player One"},
        ) as link_account:
            response = await client.post("/api/platforms/nintendo/link", json={"redirect_url": redirect_url})

        assert response.status_code == 200
        assert link_account.call_args.args[0] == "eyJ.a.b"

    async def test_pasting_the_sign_in_page_address_says_so(self, client: AsyncClient, db):
        make_user(db)
        start = await client.get("/api/platforms/nintendo/link")

        response = await client.post(
            "/api/platforms/nintendo/link",
            json={"redirect_url": start.json()["authorization_url"]},
        )

        assert response.status_code == 400
        assert "sign-in page" in response.json()["detail"]

    async def test_a_state_older_than_fifteen_minutes_says_the_link_expired(self, client: AsyncClient, db):
        """The start-to-paste window is `STATE_TTL`; also what a garbled
        state shows, since both mean 'start the link again'."""
        from datetime import timedelta
        from unittest.mock import patch as _patch

        import api.platforms as platforms_api

        make_user(db)
        with _patch.object(platforms_api, "STATE_TTL", timedelta(minutes=-1)):
            redirect_url = await self._redirect_url_from(client)

        response = await client.post("/api/platforms/nintendo/link", json={"redirect_url": redirect_url})

        assert response.status_code == 400
        assert response.json()["detail"] == platforms_api.sync_messages.SWITCH_LINK_EXPIRED

    async def test_a_tampered_state_is_rejected(self, client: AsyncClient, db):
        make_user(db)
        redirect_url = await self._redirect_url_from(client)
        tampered = redirect_url[:-1] + ("0" if redirect_url[-1] != "0" else "1")

        response = await client.post("/api/platforms/nintendo/link", json={"redirect_url": tampered})

        assert response.status_code == 400

    async def test_a_state_signed_for_a_different_user_is_rejected(self, client: AsyncClient, db):
        from api.platforms import _sign_nintendo_state
        from services.nintendo import generate_pkce

        make_user(db)
        _, verifier = generate_pkce()
        foreign_state = _sign_nintendo_state(999999, verifier)
        redirect_url = f"npf54789befb391a838://auth?session_token_code=fake-code&state={foreign_state}"

        response = await client.post("/api/platforms/nintendo/link", json={"redirect_url": redirect_url})

        assert response.status_code == 400
        assert "different session" in response.json()["detail"]

    async def test_a_link_account_failure_is_surfaced_not_a_500(self, client: AsyncClient, db):
        from services.nintendo import NintendoAuthenticationError

        make_user(db)
        redirect_url = await self._redirect_url_from(client)

        with patch(
            "api.platforms.nintendo.link_account",
            side_effect=NintendoAuthenticationError("That Nintendo link didn't work."),
        ):
            response = await client.post("/api/platforms/nintendo/link", json={"redirect_url": redirect_url})

        assert response.status_code == 400
        assert "didn't work" in response.json()["detail"]

    async def test_an_unexpected_failure_while_linking_says_which_step_failed(self, client: AsyncClient, db):
        make_user(db)
        redirect_url = await self._redirect_url_from(client)

        with patch("api.platforms.nintendo.link_account", side_effect=RuntimeError("redis is down")):
            response = await client.post("/api/platforms/nintendo/link", json={"redirect_url": redirect_url})

        assert response.status_code == 502
        detail = response.json()["detail"]
        assert "our side" in detail and "start the link again" in detail.lower()
        assert "redis is down" not in response.text

    async def test_a_busy_nintendo_queue_is_reported_as_busy(self, client: AsyncClient, db):
        from services.rate_limiter import RateLimitTimeout

        make_user(db)
        redirect_url = await self._redirect_url_from(client)

        with patch("api.platforms.nintendo.link_account", side_effect=RateLimitTimeout("bucket")):
            response = await client.post("/api/platforms/nintendo/link", json={"redirect_url": redirect_url})

        assert response.status_code == 503
        assert "busy" in response.json()["detail"].lower()

    async def test_a_failure_while_saving_the_account_says_it_was_the_save(self, client: AsyncClient, db, caplog):
        make_user(db)
        redirect_url = await self._redirect_url_from(client)

        with patch(
            "api.platforms.nintendo.link_account",
            return_value={"session_token": "tok", "expires_at": None, "na_id": "na-1", "nickname": "P"},
        ), patch("api.platforms.sync_state.ensure_account", side_effect=RuntimeError("SECRETCODE")):
            with caplog.at_level("ERROR"):
                response = await client.post("/api/platforms/nintendo/link", json={"redirect_url": redirect_url})

        assert response.status_code == 502
        assert "saving" in response.json()["detail"].lower()
        assert "step=save" in caplog.text and "RuntimeError" in caplog.text
        assert "SECRETCODE" not in caplog.text + response.text

    async def test_a_step_error_from_the_service_is_a_502_naming_the_step_in_the_log(self, client: AsyncClient, db, caplog):
        from services.nintendo import NintendoUnexpectedError

        make_user(db)
        redirect_url = await self._redirect_url_from(client)

        with patch("api.platforms.nintendo.link_account", side_effect=NintendoUnexpectedError("mint")):
            response = await client.post("/api/platforms/nintendo/link", json={"redirect_url": redirect_url})

        assert response.status_code == 502
        assert "next-game logs backend" in response.json()["detail"]

    async def test_the_session_token_never_reaches_a_response_body(self, client: AsyncClient, db):
        make_user(db)
        redirect_url = await self._redirect_url_from(client)

        with patch(
            "api.platforms.nintendo.link_account",
            return_value={"session_token": "super-secret-session-token", "expires_at": None, "na_id": "na-123", "nickname": "X"},
        ):
            response = await client.post("/api/platforms/nintendo/link", json={"redirect_url": redirect_url})

        assert "super-secret-session-token" not in response.text


@pytest.mark.asyncio
class TestSyncPsPlusCatalog:
    """
    A deliberately separate endpoint from the generalised /{platform}/sync
    above — see api/platforms.py's docstring on why PS Plus catalog sync
    stays manual-only and synchronous rather than a scheduled Celery task.
    """

    async def test_syncing_without_a_linked_account_404s(self, client: AsyncClient, db):
        make_user(db)

        response = await client.post("/api/platforms/playstation/sync-catalog")

        assert response.status_code == 404

    async def test_syncing_a_linked_account_with_no_token_is_rejected(self, client: AsyncClient, db):
        user = make_user(db)
        sync_state.ensure_account(db, user, platforms.PLAYSTATION, "id-1")  # oauth_token stays None
        db.commit()

        response = await client.post("/api/platforms/playstation/sync-catalog")

        assert response.status_code == 400

    async def test_a_working_sync_returns_the_result(self, client: AsyncClient, db):
        user = make_user(db)
        account = sync_state.ensure_account(db, user, platforms.PLAYSTATION, "id-1")
        account.oauth_token = "fake-npsso"
        db.commit()

        with patch("api.platforms.ps_plus_sync.sync_catalog", return_value={"seen": 210, "removed": 0}):
            response = await client.post("/api/platforms/playstation/sync-catalog")

        assert response.status_code == 200
        assert response.json() == {"status": "synced", "seen": 210, "removed": 0}

    async def test_an_expired_npsso_is_reported_clearly(self, client: AsyncClient, db):
        from services.psn import PSNAuthenticationError

        user = make_user(db)
        account = sync_state.ensure_account(db, user, platforms.PLAYSTATION, "id-1")
        account.oauth_token = "dead-npsso"
        db.commit()

        with patch("api.platforms.ps_plus_sync.sync_catalog", side_effect=PSNAuthenticationError("expired")):
            response = await client.post("/api/platforms/playstation/sync-catalog")

        assert response.status_code == 400
        assert "expired" in response.json()["detail"]


@pytest.mark.asyncio
class TestPsPlusCatalogStatus:
    async def test_no_entries_yet(self, client: AsyncClient, db):
        make_user(db)

        response = await client.get("/api/platforms/playstation/catalog-status")

        assert response.json() == {"game_count": 0, "last_synced_at": None}

    async def test_reports_count_and_latest_timestamp(self, client: AsyncClient, db):
        from datetime import datetime, timedelta, timezone
        from models import SubscriptionCatalogEntry
        from tests.conftest import make_game

        user = make_user(db)
        game1 = make_game(db, steam_appid=1)
        game2 = make_game(db, steam_appid=2)
        older = datetime.now(timezone.utc) - timedelta(days=1)
        newer = datetime.now(timezone.utc)
        db.add(SubscriptionCatalogEntry(game_id=game1.id, source="ps_plus", user_id=user.id, last_seen_at=older))
        db.add(SubscriptionCatalogEntry(game_id=game2.id, source="ps_plus", user_id=user.id, last_seen_at=newer))
        db.commit()

        response = await client.get("/api/platforms/playstation/catalog-status")

        data = response.json()
        assert data["game_count"] == 2
        assert data["last_synced_at"] is not None

    async def test_does_not_count_another_users_entries(self, client: AsyncClient, db):
        from datetime import datetime, timezone
        from models import SubscriptionCatalogEntry
        from tests.conftest import make_game

        make_user(db)  # the requesting user — no entries of their own
        other_user = make_user(db, steam_id="99999999", name="Someone Else")
        game = make_game(db, steam_appid=1)
        db.add(SubscriptionCatalogEntry(
            game_id=game.id, source="ps_plus", user_id=other_user.id,
            last_seen_at=datetime.now(timezone.utc),
        ))
        db.commit()

        response = await client.get("/api/platforms/playstation/catalog-status")

        assert response.json()["game_count"] == 0


@pytest.mark.asyncio
class TestGeneralisedRoutesRejectUntokenPlatforms:
    async def test_steam_has_no_sync_route_here(self, client: AsyncClient, db):
        """Steam's sync lives in api/library.py, not here — it has no
        PlatformAccount-based OAuth token to generalise over."""
        make_user(db)

        response = await client.post("/api/platforms/steam/sync")

        assert response.status_code == 404

    async def test_an_unknown_platform_is_rejected(self, client: AsyncClient, db):
        make_user(db)

        response = await client.get("/api/platforms/nintendo/sync-status")

        assert response.status_code == 404


@pytest.mark.asyncio
class TestGeneralisedSyncStatus:
    """Same assertions run against both platforms through the identical route
    — the whole point of generalising it."""

    @pytest.mark.parametrize("platform,label", [
        (platforms.XBOX, "Xbox"), (platforms.PLAYSTATION, "PlayStation"), (platforms.SWITCH, "Nintendo Switch"),
    ])
    async def test_no_linked_account_reports_not_linked(self, client: AsyncClient, db, platform, label):
        make_user(db)

        response = await client.get(f"/api/platforms/{platform}/sync-status")

        assert response.json() == {"status": "not_linked"}

    @pytest.mark.parametrize("platform", [platforms.XBOX, platforms.PLAYSTATION, platforms.SWITCH])
    async def test_a_linked_never_synced_account_reports_correctly(self, client: AsyncClient, db, platform):
        user = make_user(db)
        sync_state.ensure_account(db, user, platform, "id-1")
        db.commit()

        response = await client.get(f"/api/platforms/{platform}/sync-status")

        assert response.json()["status"] == "never_synced"

    @pytest.mark.parametrize("platform", [platforms.XBOX, platforms.PLAYSTATION, platforms.SWITCH])
    async def test_a_stale_in_progress_flag_is_cleared_on_read(self, client: AsyncClient, db, platform):
        from datetime import datetime, timedelta, timezone

        user = make_user(db)
        account = sync_state.ensure_account(db, user, platform, "id-1")
        account.sync_started_at = datetime.now(timezone.utc) - timedelta(hours=3)
        db.commit()

        response = await client.get(f"/api/platforms/{platform}/sync-status")

        assert response.json()["status"] != "syncing"

    async def test_playstation_game_count_includes_console_specific_sources(self, client: AsyncClient, db):
        """
        Regression test: PSN sync now writes a specific console (ps4/ps5/...)
        per title, not the generic PLAYSTATION bucket this route is called
        with — an exact-match filter would undercount every PlayStation
        library the moment its games sync with real console data.
        """
        from tests.conftest import make_game, make_user_game, make_user_game_source

        user = make_user(db)
        sync_state.ensure_account(db, user, platforms.PLAYSTATION, "id-1")
        ps5_game = make_user_game(db, user, make_game(db, steam_appid=None, name="A PS5 Game"))
        make_user_game_source(db, ps5_game, platforms.PS5)
        ps4_game = make_user_game(db, user, make_game(db, steam_appid=None, name="A PS4 Game"))
        make_user_game_source(db, ps4_game, platforms.PS4)
        generic_game = make_user_game(db, user, make_game(db, steam_appid=None, name="Not Yet Resynced"))
        make_user_game_source(db, generic_game, platforms.PLAYSTATION)
        db.commit()

        response = await client.get(f"/api/platforms/{platforms.PLAYSTATION}/sync-status")

        assert response.json()["game_count"] == 3

    async def test_xbox_game_count_is_unaffected_by_the_playstation_console_family(self, client: AsyncClient, db):
        """The console-family widening is PlayStation-specific — Xbox has no
        equivalent split and must keep counting by exact platform match."""
        from tests.conftest import make_game, make_user_game, make_user_game_source

        user = make_user(db)
        sync_state.ensure_account(db, user, platforms.XBOX, "id-1")
        xbox_game = make_user_game(db, user, make_game(db, steam_appid=None, name="An Xbox Game"))
        make_user_game_source(db, xbox_game, platforms.XBOX)
        db.commit()

        response = await client.get(f"/api/platforms/{platforms.XBOX}/sync-status")

        assert response.json()["game_count"] == 1


@pytest.mark.asyncio
class TestGeneralisedSyncTrigger:
    async def test_syncing_an_unlinked_platform_is_rejected(self, client: AsyncClient, db):
        make_user(db)

        response = await client.post(f"/api/platforms/{platforms.PLAYSTATION}/sync")

        assert response.status_code == 404

    async def test_syncing_a_linked_account_with_no_token_is_rejected(self, client: AsyncClient, db):
        user = make_user(db)
        sync_state.ensure_account(db, user, platforms.PLAYSTATION, "id-1")  # oauth_token stays None
        db.commit()

        response = await client.post(f"/api/platforms/{platforms.PLAYSTATION}/sync")

        assert response.status_code == 400

    async def test_syncing_a_working_psn_account_queues_the_psn_task_not_xbox(self, client: AsyncClient, db):
        """
        Every @celery_app.task-decorated function collapses into the exact
        same MagicMock under this test harness's celery stub — conftest.py
        stubs `celery` globally, and `celery_app.task(...)` memoizes its
        return value regardless of arguments, so sync_psn_library_task and
        sync_xbox_library_task are literally the same object in tests
        (confirmed: same `id()`). Patching `.delay` on "the Xbox task" and
        "the PSN task" separately patches the same attribute twice — the
        second call silently shadows the first. Patching api.platforms's own
        dispatch function sidesteps that entirely and is arguably the more
        honest target anyway: it's the actual collaborator this endpoint calls.
        """
        from unittest.mock import MagicMock

        user = make_user(db)
        account = sync_state.ensure_account(db, user, platforms.PLAYSTATION, "id-1")
        account.oauth_token = "fake-npsso"
        db.commit()

        fake_task = MagicMock()
        with patch("api.platforms._sync_task_for", return_value=fake_task) as task_for:
            response = await client.post(f"/api/platforms/{platforms.PLAYSTATION}/sync")

        assert response.status_code == 202
        task_for.assert_called_once_with(platforms.PLAYSTATION)
        fake_task.delay.assert_called_once_with(user.id)

    async def test_syncing_a_working_xbox_account_still_queues_the_xbox_task(self, client: AsyncClient, db):
        """The regression check the route move needs to pass."""
        from unittest.mock import MagicMock

        user = make_user(db)
        account = sync_state.ensure_account(db, user, platforms.XBOX, "id-1")
        account.oauth_token = "fake-oauth-token"
        db.commit()

        fake_task = MagicMock()
        with patch("api.platforms._sync_task_for", return_value=fake_task) as task_for:
            response = await client.post(f"/api/platforms/{platforms.XBOX}/sync")

        assert response.status_code == 202
        task_for.assert_called_once_with(platforms.XBOX)
        fake_task.delay.assert_called_once_with(user.id)


@pytest.mark.asyncio
class TestGeneralisedUnlink:
    @pytest.mark.parametrize("platform", [platforms.XBOX, platforms.PLAYSTATION, platforms.SWITCH])
    async def test_unlinking_removes_the_account(self, client: AsyncClient, db, platform):
        from models import PlatformAccount

        user = make_user(db)
        sync_state.ensure_account(db, user, platform, "id-1")
        db.commit()

        response = await client.delete(f"/api/platforms/{platform}")

        assert response.status_code == 204
        assert db.query(PlatformAccount).filter_by(platform=platform).count() == 0

    @pytest.mark.parametrize("platform", [platforms.XBOX, platforms.PLAYSTATION, platforms.SWITCH])
    async def test_unlinking_keeps_the_imported_games(self, client: AsyncClient, db, platform):
        from models import Game, UserGame

        user = make_user(db)
        game = Game(name="A Game Kept After Unlinking")
        db.add(game)
        db.flush()
        db.add(UserGame(user_id=user.id, game_id=game.id))
        sync_state.ensure_account(db, user, platform, "id-1")
        db.commit()

        await client.delete(f"/api/platforms/{platform}")

        assert db.query(UserGame).count() == 1

    async def test_unlinking_drops_that_platforms_play_baselines_only(self, client: AsyncClient, db):
        from datetime import datetime
        from models import Game, PlayBaseline

        user = make_user(db)
        game = Game(name="Baseline Game")
        db.add(game)
        db.flush()
        db.add_all([PlayBaseline(user_id=user.id, game_id=game.id, platform=p, minutes=60, checked_at=datetime(2026, 3, 4))
                    for p in (platforms.XBOX, platforms.STEAM)])
        sync_state.ensure_account(db, user, platforms.XBOX, "id-1")
        db.commit()

        await client.delete(f"/api/platforms/{platforms.XBOX}")

        assert [b.platform for b in db.query(PlayBaseline).all()] == [platforms.STEAM]

    async def test_unlinking_an_account_that_is_not_linked_404s(self, client: AsyncClient, db):
        make_user(db)

        response = await client.delete(f"/api/platforms/{platforms.PLAYSTATION}")

        assert response.status_code == 404


@pytest.mark.asyncio
class TestPressingSyncIsVisibleAtOnce:
    """
    A press of Sync only queues a task; a worker may pick it up seconds later,
    or never. The press must show as "syncing" at once (Settings row and the
    Library sources chip both read it), and must stop showing as syncing if no
    worker ever starts it.
    """

    def _linked(self, db, platform, **fields):
        user = make_user(db)
        account = sync_state.ensure_account(db, user, platform, "id-1")
        account.oauth_token = "tok"
        for key, value in fields.items():
            setattr(account, key, value)
        db.commit()
        return user, account

    @pytest.mark.parametrize("platform", [platforms.XBOX, platforms.PLAYSTATION, platforms.SWITCH])
    async def test_the_press_reads_as_queued_before_a_worker_starts(self, client: AsyncClient, db, platform):
        user, _ = self._linked(db, platform)

        with patch("api.platforms._sync_task_for") as task_for:
            response = await client.post(f"/api/platforms/{platform}/sync")

        assert response.status_code == 202
        task_for.return_value.delay.assert_called_once_with(user.id)
        status = (await client.get(f"/api/platforms/{platform}/sync-status")).json()
        assert status["status"] == "syncing"
        assert status["queued"] is True

    async def test_a_press_no_worker_ever_starts_stops_looking_like_a_sync(self, client: AsyncClient, db):
        from datetime import datetime, timedelta, timezone

        long_ago = datetime.now(timezone.utc) - sync_state.QUEUE_GRACE - timedelta(seconds=5)
        self._linked(db, platforms.XBOX, sync_queued_at=long_ago.replace(tzinfo=None))

        status = (await client.get("/api/platforms/xbox/sync-status")).json()
        sources = (await client.get("/api/library/sync-status")).json()["sources"]

        assert status["status"] != "syncing"
        assert status["queued"] is False
        assert next(s for s in sources if s["platform"] == platforms.XBOX)["status"] != "syncing"

    async def test_a_press_after_an_expired_one_queues_again(self, client: AsyncClient, db):
        from datetime import datetime, timedelta, timezone

        long_ago = datetime.now(timezone.utc) - sync_state.QUEUE_GRACE - timedelta(seconds=5)
        self._linked(db, platforms.XBOX, sync_queued_at=long_ago.replace(tzinfo=None))

        with patch("api.platforms._sync_task_for") as task_for:
            await client.post("/api/platforms/xbox/sync")

        assert task_for.return_value.delay.call_count == 1

    async def test_a_second_press_while_queued_does_not_queue_another(self, client: AsyncClient, db):
        self._linked(db, platforms.XBOX)

        with patch("api.platforms._sync_task_for") as task_for:
            await client.post("/api/platforms/xbox/sync")
            second = await client.post("/api/platforms/xbox/sync")

        assert second.status_code == 202
        assert second.json()["status"] == "syncing"
        assert task_for.return_value.delay.call_count == 1

    async def test_a_queue_that_cannot_be_reached_releases_the_mark_and_keeps_the_old_error(
        self, client: AsyncClient, db
    ):
        self._linked(db, platforms.XBOX, sync_last_error="Xbox authorisation expired")

        with patch("api.platforms._sync_task_for") as task_for:
            task_for.return_value.delay.side_effect = ConnectionError("broker down")
            response = await client.post("/api/platforms/xbox/sync")

        assert response.status_code == 503
        status = (await client.get("/api/platforms/xbox/sync-status")).json()
        assert status["status"] == "error"
        assert status["error"] == "Xbox authorisation expired"

    async def test_the_library_sources_chip_shows_the_press_as_syncing(self, client: AsyncClient, db):
        """The header chip on the Library page reads a different route; it must agree."""
        self._linked(db, platforms.XBOX)

        with patch("api.platforms._sync_task_for"):
            await client.post("/api/platforms/xbox/sync")

        sources = (await client.get("/api/library/sync-status")).json()["sources"]
        assert next(s for s in sources if s["platform"] == platforms.XBOX)["status"] == "syncing"

    async def test_a_worker_starting_clears_the_queued_mark(self, db):
        from datetime import datetime, timezone

        from tasks.sync_tasks import run_psn_sync

        user, account = self._linked(db, platforms.PLAYSTATION, sync_queued_at=datetime.now(timezone.utc).replace(tzinfo=None))

        with patch("services.psn.fetch_library", return_value={"titles": []}), patch(
            "services.psn_sync.import_library", return_value={"imported": 0}
        ):
            run_psn_sync(db, account)

        assert account.sync_queued_at is None


LAN_URL = "http://192.168.1.50:3000"


@pytest.fixture
def lan_app_url():
    """What `next-game lan on 192.168.1.50` hands the backend."""
    with patch.object(api_platforms.settings, "ng_public_url", LAN_URL):
        yield LAN_URL


@pytest.mark.asyncio
class TestXboxCallbackReturnsToTheAppTheUserCameFrom:
    """
    The session cookie belongs to the address the user typed. If the callback
    sent them to a different address (localhost vs a LAN address), the app saw
    no session and showed the login page instead of Settings. Only addresses
    the app is known to be served on may be returned to, or the callback would
    be an open redirect.
    """

    @staticmethod
    def _signed_state(user_id: int, return_to: str | None) -> str:
        return api_platforms._sign_state(user_id, return_to)

    @staticmethod
    async def _finish_link(client, state):
        with patch.object(api_platforms.token_crypto, "ensure_key"), \
             patch.object(api_platforms.xbox, "exchange_code", return_value=("tok", None)), \
             patch.object(api_platforms.xbox, "fetch_profile", return_value=({"xuid": "x1", "gamertag": "G"}, "tok", None)):
            return await client.get(
                "/api/platforms/xbox/callback", params={"code": "c", "state": state}, follow_redirects=False
            )

    async def test_link_start_remembers_where_the_user_is_so_the_callback_can_return_there(
        self, client: AsyncClient, db, lan_app_url
    ):
        user = make_user(db)
        with patch.object(api_platforms.xbox, "authorization_url", return_value="https://login.example/auth?x=1"):
            res = await client.get("/api/platforms/xbox/link", params={"return_to": LAN_URL})

        state = res.json()["authorization_url"].split("&state=")[1]
        assert api_platforms._verify_state(state) == (user.id, LAN_URL)

    async def test_link_start_does_not_sign_an_address_the_app_is_not_served_on(self, client: AsyncClient, db):
        user = make_user(db)
        with patch.object(api_platforms.xbox, "authorization_url", return_value="https://login.example/auth?x=1"):
            res = await client.get("/api/platforms/xbox/link", params={"return_to": "https://evil.test"})

        state = res.json()["authorization_url"].split("&state=")[1]
        assert api_platforms._verify_state(state) == (user.id, None)

    @pytest.mark.parametrize("address", ["http://127.0.0.1:3000", "http://localhost:3000", "http://[::1]:3000", LAN_URL])
    async def test_the_callback_returns_to_an_allowed_address(self, client: AsyncClient, db, lan_app_url, address):
        user = make_user(db)

        res = await self._finish_link(client, self._signed_state(user.id, address))

        assert res.status_code == 302
        assert res.headers["location"].startswith(f"{address}/settings?tab=platforms")
        assert "xbox=linked" in res.headers["location"]

    async def test_an_upper_case_host_is_matched_after_normalising(self, client: AsyncClient, db, lan_app_url):
        user = make_user(db)

        res = await self._finish_link(client, self._signed_state(user.id, "HTTP://LOCALHOST:3000"))

        assert res.headers["location"].startswith("http://localhost:3000/settings")

    async def test_a_second_link_reports_reconnected_not_linked(self, client: AsyncClient, db):
        user = make_user(db)
        sync_state.ensure_account(db, user, platforms.XBOX, "x1", display_name="G")
        db.commit()

        res = await self._finish_link(client, self._signed_state(user.id, None))

        assert "xbox=reconnected" in res.headers["location"]

    HOSTILE = [
        "javascript:alert(1)",
        "http://user:pw@evil.test",
        "http://evil.test/path",
        "ftp://x.test",
        "//evil.test",
        "not a url",
        "https://evil.test",
        "http://localhost.evil.com",
        "http://localhost:30001",
        "http://localhost:3000@evil.test",
        "http://localhost:3000\\@evil.test",
        "http://evil.test\\.x",
        "http://local host:3000",
        "http://localhost:",
        "",
    ]

    @pytest.mark.parametrize("bad", HOSTILE)
    async def test_a_hostile_address_never_reaches_a_signed_state(self, db, bad):
        user = make_user(db)
        assert api_platforms._verify_state(self._signed_state(user.id, bad)) == (user.id, None)

    @pytest.mark.parametrize("bad", HOSTILE)
    async def test_a_completed_link_with_a_hostile_address_goes_to_the_default(self, client: AsyncClient, db, bad):
        user = make_user(db)
        state = self._signed_state(user.id, bad)

        res = await self._finish_link(client, state)

        assert res.headers["location"].startswith("http://localhost:3000/settings?tab=platforms")
        assert "evil" not in res.headers["location"]

    async def test_a_rejected_address_is_logged_by_host_only(self, db, caplog):
        user = make_user(db)
        with caplog.at_level("WARNING"):
            self._signed_state(user.id, "https://evil.test/secret?code=abc")

        assert "evil.test" in caplog.text
        assert "code=abc" not in caplog.text
        assert "next-game lan on" in caplog.text

    async def test_an_address_removed_from_the_allowed_list_mid_flow_falls_back(self, client: AsyncClient, db):
        user = make_user(db)
        with patch.object(api_platforms.settings, "ng_public_url", LAN_URL):
            state = self._signed_state(user.id, LAN_URL)
        # LAN access was turned off between starting and finishing the link.
        res = await self._finish_link(client, state)

        assert res.headers["location"].startswith("http://localhost:3000/settings")

    async def test_the_callback_rechecks_an_address_even_if_a_valid_state_carries_it(
        self, client: AsyncClient, db
    ):
        """A state signed before the list changed must not be trusted just for being signed."""
        user = make_user(db)
        with patch.object(api_platforms, "safe_return_origin", side_effect=lambda c: c or None):
            state = self._signed_state(user.id, "https://evil.test")

        res = await self._finish_link(client, state)

        assert res.headers["location"].startswith("http://localhost:3000/settings")

    async def test_a_declined_sign_in_still_returns_to_the_users_address(self, client: AsyncClient, db, lan_app_url):
        user = make_user(db)
        state = self._signed_state(user.id, "http://127.0.0.1:3000")
        res = await client.get(
            "/api/platforms/xbox/callback", params={"error": "access_denied", "state": state}, follow_redirects=False
        )

        assert res.headers["location"].startswith("http://127.0.0.1:3000/settings")
        assert "xbox=denied" in res.headers["location"]

    async def test_a_state_without_an_address_still_verifies(self, db):
        user = make_user(db)
        assert api_platforms._verify_state(self._signed_state(user.id, None)) == (user.id, None)

    async def test_a_tampered_return_address_is_rejected(self, db, lan_app_url):
        user = make_user(db)
        state = self._signed_state(user.id, LAN_URL)
        *head, sig = state.split(".")
        head[-1] = api_platforms._encode_origin("http://evil.test")
        assert api_platforms._verify_state(".".join([*head, sig])) is None


class TestStatesAreOnlyValidForTheirOwnPurpose:
    def test_an_xbox_state_is_not_accepted_as_a_nintendo_state(self):
        assert api_platforms._verify_nintendo_state(api_platforms._sign_state(1, None)) is None

    def test_an_xbox_state_with_an_address_is_rejected_cleanly_by_the_nintendo_check(self, lan_app_url):
        assert api_platforms._verify_nintendo_state(api_platforms._sign_state(1, LAN_URL)) is None

    def test_a_nintendo_state_is_not_accepted_as_an_xbox_state(self):
        assert api_platforms._verify_state(api_platforms._sign_nintendo_state(1, "verifier")) is None

    def test_a_nintendo_state_still_round_trips(self):
        assert api_platforms._verify_nintendo_state(api_platforms._sign_nintendo_state(7, "verifier")) == (7, "verifier")

    def test_a_signed_but_non_numeric_nintendo_state_is_rejected_not_a_500(self):
        payload = "nintendo.abc.verifier.notanumber"
        sig = hmac.new(api_platforms.settings.api_secret_key.encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]
        assert api_platforms._verify_nintendo_state(f"{payload}.{sig}") is None


@pytest.mark.asyncio
async def test_resolving_a_known_caller_costs_one_lookup(client: AsyncClient, db):
    """Every route resolves the caller first; for someone already known that is
    one joined read, not a read, a write transaction and a refresh."""
    from sqlalchemy import event
    from tests.conftest import test_engine

    make_user(db)
    seen: list[str] = []

    def _record(_conn, _cursor, statement, *_rest):
        seen.append(statement)

    event.listen(test_engine, "before_cursor_execute", _record)
    try:
        response = await client.get("/api/platforms")
    finally:
        event.remove(test_engine, "before_cursor_execute", _record)

    assert response.status_code == 200
    identity_reads = [s for s in seen if "FROM platform_accounts" in s and "users" in s]
    assert len(identity_reads) == 1
