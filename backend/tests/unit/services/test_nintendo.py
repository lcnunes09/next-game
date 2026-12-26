"""
services/nintendo.py — the Moon (Parental Controls) API client.

No test here goes near a real Nintendo server: every HTTP call is mocked via
respx, matching this codebase's own convention for external API clients
(see tests/integration/api/test_igdb.py). The one genuinely new piece of
computation this module has — summing per-title minutes across daily
summaries, devices, and device players — is exercised directly against
realistic response shapes, since that's the part no amount of reading the
upstream API docs would catch a mistake in.
"""
from datetime import date
import httpx
import pytest
from unittest.mock import patch
import respx

from services import nintendo


pytestmark = pytest.mark.usefixtures("open_nintendo_calls")


class TestGeneratePkce:
    def test_verifier_is_dot_free_and_rfc7636_length(self):
        verifier, challenge = nintendo.generate_pkce()
        assert "." not in verifier
        assert 43 <= len(verifier) <= 128
        assert challenge

    def test_two_calls_never_produce_the_same_verifier(self):
        v1, _ = nintendo.generate_pkce()
        v2, _ = nintendo.generate_pkce()
        assert v1 != v2


class TestAuthorizationUrl:
    def test_contains_every_required_param(self):
        url = nintendo.authorization_url("a-challenge", "a-state")
        assert url.startswith(f"{nintendo.NA_API_BASE}/authorize?")
        assert "client_id=" + nintendo.CLIENT_ID in url
        assert "state=a-state" in url
        assert "session_token_code_challenge=a-challenge" in url
        assert "session_token_code_challenge_method=S256" in url
        assert "response_type=session_token_code" in url
        assert "redirect_uri=" in url


class TestParseRedirect:
    def test_extracts_code_and_state_from_a_query_string(self):
        pasted = f"npf{nintendo.CLIENT_ID}://auth?session_token_code=abc123&state=xyz"
        code, state = nintendo.parse_redirect(pasted)
        assert code == "abc123"
        assert state == "xyz"

    def test_extracts_code_and_state_from_a_fragment(self):
        pasted = f"npf{nintendo.CLIENT_ID}://auth#session_token_code=abc123&state=xyz"
        code, state = nintendo.parse_redirect(pasted)
        assert code == "abc123"
        assert state == "xyz"

    def test_tolerates_surrounding_whitespace(self):
        pasted = f"  npf{nintendo.CLIENT_ID}://auth?session_token_code=abc&state=xyz  \n"
        code, state = nintendo.parse_redirect(pasted)
        assert code == "abc"
        assert state == "xyz"

    def test_a_fragment_with_extra_fields_still_works(self):
        # The shape Nintendo's page really produces: session_state first.
        pasted = f"npf{nintendo.CLIENT_ID}://auth#session_state=s1&session_token_code=eyJ.a.b&state=1.ver.2.sig"
        code, state = nintendo.parse_redirect(pasted)
        assert code == "eyJ.a.b"
        assert state == "1.ver.2.sig"

    def test_tolerates_quotes_wrapped_lines_and_html_escaped_ampersands(self):
        pasted = f'"npf{nintendo.CLIENT_ID}://auth#session_token_code=abc&amp;\nstate=xyz"'
        assert nintendo.parse_redirect(pasted) == ("abc", "xyz")

    def test_the_sign_in_page_address_gets_its_own_message(self):
        pasted = f"https://accounts.nintendo.com/connect/1.0.0/authorize?client_id={nintendo.CLIENT_ID}&state=xyz"
        with pytest.raises(nintendo.NintendoAuthenticationError) as exc:
            nintendo.parse_redirect(pasted)
        assert str(exc.value) == nintendo.PASTED_PAGE_ADDRESS

    def test_an_unrelated_text_is_not_recognised(self):
        with pytest.raises(nintendo.NintendoAuthenticationError) as exc:
            nintendo.parse_redirect("hello there")
        assert str(exc.value) == nintendo.LINK_NOT_RECOGNISED

    def test_a_url_missing_state_says_the_link_was_cut_short(self):
        with pytest.raises(nintendo.NintendoAuthenticationError) as exc:
            nintendo.parse_redirect(f"npf{nintendo.CLIENT_ID}://auth?session_token_code=abc")
        assert str(exc.value) == nintendo.LINK_MISSING_CODE

    def test_a_refused_sign_in_is_reported_as_such(self):
        with pytest.raises(nintendo.NintendoAuthenticationError) as exc:
            nintendo.parse_redirect(f"npf{nintendo.CLIENT_ID}://auth#error=access_denied&state=xyz")
        assert str(exc.value) == nintendo.LINK_DECLINED

    def test_the_pasted_secret_is_never_in_the_error(self):
        with pytest.raises(nintendo.NintendoAuthenticationError) as exc:
            nintendo.parse_redirect(f"npf{nintendo.CLIENT_ID}://auth?session_token_code=SECRETCODE")
        assert "SECRETCODE" not in str(exc.value)


class TestExchangeSessionTokenCode:
    def test_success_returns_the_session_token(self):
        with respx.mock:
            respx.post(f"{nintendo.NA_API_BASE}/api/session_token").mock(
                return_value=httpx.Response(200, json={"session_token": "real-token", "code": "abc"})
            )
            token, expires_at = nintendo.exchange_session_token_code("code", "verifier")
        assert token == "real-token"

    def test_reads_expiry_from_an_unverified_jwt_exp_claim(self):
        import base64
        import json
        import time

        payload = base64.urlsafe_b64encode(
            json.dumps({"exp": int(time.time()) + 3600}).encode()
        ).rstrip(b"=").decode()
        jwt_shaped_token = f"header.{payload}.signature"

        with respx.mock:
            respx.post(f"{nintendo.NA_API_BASE}/api/session_token").mock(
                return_value=httpx.Response(200, json={"session_token": jwt_shaped_token, "code": "abc"})
            )
            _, expires_at = nintendo.exchange_session_token_code("code", "verifier")
        assert expires_at is not None

    def test_a_malformed_token_has_no_expiry_rather_than_raising(self):
        with respx.mock:
            respx.post(f"{nintendo.NA_API_BASE}/api/session_token").mock(
                return_value=httpx.Response(200, json={"session_token": "not-a-real-jwt", "code": "abc"})
            )
            _, expires_at = nintendo.exchange_session_token_code("code", "verifier")
        assert expires_at is None

    def test_a_non_200_response_raises_authentication_error(self):
        with respx.mock:
            respx.post(f"{nintendo.NA_API_BASE}/api/session_token").mock(
                return_value=httpx.Response(400, json={"error": "invalid_grant"})
            )
            with pytest.raises(nintendo.NintendoAuthenticationError):
                nintendo.exchange_session_token_code("code", "verifier")

    def test_a_rejected_code_says_used_or_expired_and_logs_only_the_status(self, caplog):
        with respx.mock:
            respx.post(f"{nintendo.NA_API_BASE}/api/session_token").mock(
                return_value=httpx.Response(400, json={"error": "invalid_grant", "code": "SECRETCODE"})
            )
            with caplog.at_level("WARNING"):
                with pytest.raises(nintendo.NintendoAuthenticationError) as exc:
                    nintendo.exchange_session_token_code("SECRETCODE", "SECRETVERIFIER")
        assert str(exc.value) == nintendo.LINK_USED_OR_EXPIRED
        assert "400" in caplog.text
        assert "SECRET" not in caplog.text

    def test_a_reply_that_is_not_json_says_unreadable_instead_of_crashing(self):
        with respx.mock:
            respx.post(f"{nintendo.NA_API_BASE}/api/session_token").mock(
                return_value=httpx.Response(200, text="<html>maintenance</html>")
            )
            with pytest.raises(nintendo.NintendoAuthenticationError) as exc:
                nintendo.exchange_session_token_code("code", "verifier")
        assert str(exc.value) == nintendo.LINK_UNREADABLE_REPLY

    def test_a_nintendo_outage_says_unreachable_not_expired(self):
        with respx.mock:
            respx.post(f"{nintendo.NA_API_BASE}/api/session_token").mock(
                return_value=httpx.Response(503)
            )
            with pytest.raises(nintendo.NintendoAuthenticationError) as exc:
                nintendo.exchange_session_token_code("code", "verifier")
        assert str(exc.value) == nintendo.LINK_UNREACHABLE

    @pytest.mark.parametrize("status", [408, 429])
    def test_a_throttled_or_timed_out_nintendo_says_unreachable(self, status):
        with respx.mock:
            respx.post(f"{nintendo.NA_API_BASE}/api/session_token").mock(return_value=httpx.Response(status))
            with pytest.raises(nintendo.NintendoAuthenticationError) as exc:
                nintendo.exchange_session_token_code("code", "verifier")
        assert str(exc.value) == nintendo.LINK_UNREACHABLE

    def test_unreachable_advice_does_not_say_to_reuse_the_single_use_link(self):
        assert "same link" not in nintendo.LINK_UNREACHABLE

    def test_a_network_failure_says_unreachable(self):
        with respx.mock:
            respx.post(f"{nintendo.NA_API_BASE}/api/session_token").mock(side_effect=httpx.ConnectError("boom"))
            with pytest.raises(nintendo.NintendoAuthenticationError) as exc:
                nintendo.exchange_session_token_code("code", "verifier")
        assert str(exc.value) == nintendo.LINK_UNREACHABLE

    def test_a_200_with_no_session_token_raises(self):
        with respx.mock:
            respx.post(f"{nintendo.NA_API_BASE}/api/session_token").mock(
                return_value=httpx.Response(200, json={})
            )
            with pytest.raises(nintendo.NintendoAuthenticationError):
                nintendo.exchange_session_token_code("code", "verifier")


class TestFetchIdentity:
    def test_returns_na_id_and_nickname(self):
        with respx.mock:
            respx.get(f"{nintendo.NA_ACCOUNT_API_BASE}/users/me").mock(
                return_value=httpx.Response(200, json={"id": "na-123", "nickname": "Player One"})
            )
            identity = nintendo.fetch_identity("access-token")
        assert identity == {"na_id": "na-123", "nickname": "Player One"}


class TestLinkAccount:
    def test_chains_all_three_exchanges_into_one_result(self):
        with respx.mock:
            respx.post(f"{nintendo.NA_API_BASE}/api/session_token").mock(
                return_value=httpx.Response(200, json={"session_token": "real-token", "code": "abc"})
            )
            respx.post(f"{nintendo.NA_API_BASE}/api/token").mock(
                return_value=httpx.Response(200, json={"access_token": "moon-access-token", "expires_in": 900})
            )
            respx.get(f"{nintendo.NA_ACCOUNT_API_BASE}/users/me").mock(
                return_value=httpx.Response(200, json={"id": "na-123", "nickname": "Player One"})
            )
            identity = nintendo.link_account("code", "verifier")

        assert identity["session_token"] == "real-token"
        assert identity["na_id"] == "na-123"
        assert identity["nickname"] == "Player One"

    def test_a_failure_partway_through_raises_authentication_error(self):
        with respx.mock:
            respx.post(f"{nintendo.NA_API_BASE}/api/session_token").mock(
                return_value=httpx.Response(200, json={"session_token": "real-token", "code": "abc"})
            )
            respx.post(f"{nintendo.NA_API_BASE}/api/token").mock(return_value=httpx.Response(401))
            with pytest.raises(nintendo.NintendoAuthenticationError):
                nintendo.link_account("code", "verifier")


def _daily_summary(date: str, entries: list[tuple[str, int, str, str]]) -> dict:
    """One day in the current Parental Controls reply shape.

    entries: (application_id, minutes, title, image_url). Fake values only."""
    return {
        "date": date,
        "playingTime": sum(minutes for _, minutes, _, _ in entries),
        "players": [
            {
                "profile": {"playerId": "player-1", "nickname": "Player One"},
                "playingTime": sum(minutes for _, minutes, _, _ in entries),
                "playedGames": [
                    {
                        "meta": {
                            "applicationId": app_id,
                            "title": title,
                            "imageUri": {"large": image},
                        },
                        "playingTime": minutes,
                    }
                    for app_id, minutes, title, image in entries
                ],
            }
        ],
    }


class TestLinkAccountIdentityFailure:
    def test_a_failed_identity_fetch_says_to_start_over(self):
        with respx.mock:
            respx.post(f"{nintendo.NA_API_BASE}/api/session_token").mock(
                return_value=httpx.Response(200, json={"session_token": "real-token"})
            )
            respx.post(f"{nintendo.NA_API_BASE}/api/token").mock(
                return_value=httpx.Response(200, json={"access_token": "a"})
            )
            respx.get(f"{nintendo.NA_ACCOUNT_API_BASE}/users/me").mock(return_value=httpx.Response(500))
            with pytest.raises(nintendo.NintendoAuthenticationError) as exc:
                nintendo.link_account("code", "verifier")
        assert str(exc.value) == nintendo.LINK_IDENTITY_FAILED


def _mock_link_steps(*, mint=None, identity=None):
    respx.post(f"{nintendo.NA_API_BASE}/api/session_token").mock(
        return_value=httpx.Response(200, json={"session_token": "real-token"})
    )
    respx.post(f"{nintendo.NA_API_BASE}/api/token").mock(
        return_value=mint or httpx.Response(200, json={"access_token": "a"})
    )
    respx.get(f"{nintendo.NA_ACCOUNT_API_BASE}/users/me").mock(
        return_value=identity or httpx.Response(200, json={"id": "na-1", "nickname": "P"})
    )


class TestLinkAccountSteps:
    def test_an_unreadable_token_reply_says_unreadable(self):
        with respx.mock:
            _mock_link_steps(mint=httpx.Response(200, text="<html>"))
            with pytest.raises(nintendo.NintendoAuthenticationError) as exc:
                nintendo.link_account("code", "verifier")
        assert str(exc.value) == nintendo.LINK_UNREADABLE_REPLY

    def test_an_unreadable_identity_reply_says_unreadable(self):
        with respx.mock:
            _mock_link_steps(identity=httpx.Response(200, text=""))
            with pytest.raises(nintendo.NintendoAuthenticationError) as exc:
                nintendo.link_account("code", "verifier")
        assert str(exc.value) == nintendo.LINK_UNREADABLE_REPLY

    def test_an_identity_without_an_id_is_the_account_details_error(self):
        with respx.mock:
            _mock_link_steps(identity=httpx.Response(200, json={"nickname": "P"}))
            with pytest.raises(nintendo.NintendoAuthenticationError) as exc:
                nintendo.link_account("code", "verifier")
        assert str(exc.value) == nintendo.LINK_IDENTITY_FAILED

    def test_a_queue_timeout_after_the_code_is_spent_says_start_over(self, monkeypatch):
        from services.rate_limiter import RateLimitTimeout

        real_call = nintendo._call
        calls = {"n": 0}

        def second_call_times_out(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RateLimitTimeout("bucket")
            return real_call(*args, **kwargs)

        monkeypatch.setattr(nintendo, "_call", second_call_times_out)
        with respx.mock:
            _mock_link_steps()
            with pytest.raises(nintendo.NintendoAuthenticationError) as exc:
                nintendo.link_account("code", "verifier")
        assert str(exc.value) == nintendo.LINK_QUEUE_BUSY_CODE_SPENT

    def test_an_unexpected_failure_names_the_step_and_never_the_message(self, caplog):
        with respx.mock:
            _mock_link_steps(mint=httpx.Response(200, json={"access_token": "a"}))
            with caplog.at_level("ERROR"):
                with patch("services.nintendo.fetch_identity", side_effect=KeyError("SECRETCODE")):
                    with pytest.raises(nintendo.NintendoUnexpectedError) as exc:
                        nintendo.link_account("code", "verifier")
        assert exc.value.step == "identity"
        assert "identity" in caplog.text and "KeyError" in caplog.text
        assert "SECRETCODE" not in caplog.text


class TestFetchLibrary:
    def _mock_moon(self, devices: list[dict], summaries_by_device: dict[str, list[dict]]):
        respx.post(f"{nintendo.NA_API_BASE}/api/token").mock(
            return_value=httpx.Response(
                200, json={"access_token": "moon-access-token", "id_token": "moon-id-token", "expires_in": 900}
            )
        )
        respx.get(f"{nintendo.MOON_API_BASE}{nintendo.OWNED_DEVICES_PATH}").mock(
            return_value=httpx.Response(200, json={"ownedDevices": devices})
        )
        for device_id, summaries in summaries_by_device.items():
            respx.get(
                f"{nintendo.MOON_API_BASE}{nintendo.DAILY_SUMMARIES_PATH}", params={"deviceId": device_id}
            ).mock(return_value=httpx.Response(200, json={"dailySummaries": summaries}))

    def test_sums_minutes_for_one_title_across_multiple_days(self):
        summaries = [
            _daily_summary("2026-01-01", [("app-1", 30, "A Game", "https://img/a.png")]),
            _daily_summary("2026-01-02", [("app-1", 45, "A Game", "https://img/a.png")]),
        ]
        with respx.mock:
            self._mock_moon([{"deviceId": "device-1"}], {"device-1": summaries})
            result = nintendo.fetch_library("session-token", "na-123")

        assert result["device_count"] == 1
        titles = {t.application_id: t for t in result["titles"]}
        assert titles["app-1"].playtime_minutes == 75
        assert titles["app-1"].name == "A Game"
        assert titles["app-1"].image_url == "https://img/a.png"

    def test_sums_the_same_title_across_two_paired_devices(self):
        with respx.mock:
            self._mock_moon(
                [{"deviceId": "device-1"}, {"deviceId": "device-2"}],
                {
                    "device-1": [_daily_summary("2026-01-01", [("app-1", 20, "A Game", "img")])],
                    "device-2": [_daily_summary("2026-01-01", [("app-1", 10, "A Game", "img")])],
                },
            )
            result = nintendo.fetch_library("session-token", "na-123")

        titles = {t.application_id: t for t in result["titles"]}
        assert titles["app-1"].playtime_minutes == 30

    def test_keeps_each_day_a_title_was_played_without_the_minutes(self):
        summaries = [
            _daily_summary("2026-01-01", [("app-1", 30, "A Game", "img")]),
            _daily_summary("2026-01-03", [("app-1", 45, "A Game", "img")]),
        ]
        with respx.mock:
            self._mock_moon([{"deviceId": "device-1"}], {"device-1": summaries})
            result = nintendo.fetch_library("session-token", "na-123")

        title = result["titles"][0]
        assert title.play_dates == [date(2026, 1, 1), date(2026, 1, 3)]

    def test_a_day_reported_by_two_devices_is_kept_once(self):
        with respx.mock:
            self._mock_moon(
                [{"deviceId": "device-1"}, {"deviceId": "device-2"}],
                {
                    "device-1": [_daily_summary("2026-01-01", [("app-1", 20, "A Game", "img")])],
                    "device-2": [_daily_summary("2026-01-01", [("app-1", 10, "A Game", "img")])],
                },
            )
            result = nintendo.fetch_library("session-token", "na-123")

        assert result["titles"][0].play_dates == [date(2026, 1, 1)]

    def test_a_zero_minute_day_is_not_a_play_day(self):
        summaries = [_daily_summary("2026-01-01", [("app-1", 0, "A Game", "img")])]
        with respx.mock:
            self._mock_moon([{"deviceId": "device-1"}], {"device-1": summaries})
            result = nintendo.fetch_library("session-token", "na-123")

        assert result["titles"][0].play_dates == []

    def test_a_zero_minute_entry_does_not_break_the_sum(self):
        summaries = [_daily_summary("2026-01-01", [("app-1", 0, "A Game", "img")])]
        with respx.mock:
            self._mock_moon([{"deviceId": "device-1"}], {"device-1": summaries})
            result = nintendo.fetch_library("session-token", "na-123")

        titles = {t.application_id: t for t in result["titles"]}
        assert titles["app-1"].playtime_minutes == 0

    def test_last_played_is_the_most_recent_day_the_title_appears(self):
        summaries = [
            _daily_summary("2026-01-01", [("app-1", 10, "A Game", "img")]),
            _daily_summary("2026-01-15", [("app-1", 10, "A Game", "img")]),
            _daily_summary("2026-01-05", [("app-1", 10, "A Game", "img")]),
        ]
        with respx.mock:
            self._mock_moon([{"deviceId": "device-1"}], {"device-1": summaries})
            result = nintendo.fetch_library("session-token", "na-123")

        titles = {t.application_id: t for t in result["titles"]}
        assert titles["app-1"].last_played.strftime("%Y-%m-%d") == "2026-01-15"

    def test_a_title_only_some_devices_report_is_still_aggregated_fully(self):
        with respx.mock:
            self._mock_moon(
                [{"deviceId": "device-1"}, {"deviceId": "device-2"}],
                {
                    "device-1": [_daily_summary("2026-01-01", [("app-1", 20, "A Game", "img")])],
                    "device-2": [_daily_summary("2026-01-01", [("app-2", 15, "B Game", "img")])],
                },
            )
            result = nintendo.fetch_library("session-token", "na-123")

        titles = {t.application_id: t for t in result["titles"]}
        assert set(titles) == {"app-1", "app-2"}
        assert titles["app-1"].playtime_minutes == 20
        assert titles["app-2"].playtime_minutes == 15

    def test_zero_devices_returns_an_empty_list_not_an_error(self):
        with respx.mock:
            self._mock_moon([], {})
            result = nintendo.fetch_library("session-token", "na-123")

        assert result == {"titles": [], "device_count": 0}

    def test_an_access_token_failure_raises_authentication_error(self):
        with respx.mock:
            respx.post(f"{nintendo.NA_API_BASE}/api/token").mock(
                return_value=httpx.Response(401, json={"error": "invalid_grant"})
            )
            with pytest.raises(nintendo.NintendoAuthenticationError):
                nintendo.fetch_library("bad-session-token", "na-123")


class TestMoonRequests:
    """What the sync sends, and how it explains a refusal (specs/nintendo-switch-sync.md)."""

    def _mock_token(self):
        respx.post(f"{nintendo.NA_API_BASE}/api/token").mock(
            return_value=httpx.Response(200, json={"access_token": "fake-access", "id_token": "fake-id"})
        )

    def test_sends_the_named_app_version_and_the_id_token(self):
        with respx.mock:
            self._mock_token()
            route = respx.get(f"{nintendo.MOON_API_BASE}{nintendo.OWNED_DEVICES_PATH}").mock(
                return_value=httpx.Response(200, json={"ownedDevices": []})
            )
            nintendo.fetch_library("session-token", "na-123")
        sent = route.calls[0].request.headers
        assert sent["x-moon-app-display-version"] == nintendo.MOON_APP_DISPLAY_VERSION
        assert sent["x-moon-app-internal-version"] == nintendo.MOON_APP_BUILD
        assert nintendo.MOON_APP_DISPLAY_VERSION in sent["user-agent"]
        assert sent["authorization"] == "Bearer fake-id"

    def test_the_account_id_is_not_put_in_the_address(self):
        with respx.mock:
            self._mock_token()
            route = respx.get(f"{nintendo.MOON_API_BASE}{nintendo.OWNED_DEVICES_PATH}").mock(
                return_value=httpx.Response(200, json={"ownedDevices": []})
            )
            nintendo.fetch_library("session-token", "na-123")
        assert "na-123" not in str(route.calls[0].request.url)

    def test_falls_back_to_the_access_token_when_no_id_token_comes_back(self):
        with respx.mock:
            respx.post(f"{nintendo.NA_API_BASE}/api/token").mock(
                return_value=httpx.Response(200, json={"access_token": "fake-access"})
            )
            route = respx.get(f"{nintendo.MOON_API_BASE}{nintendo.OWNED_DEVICES_PATH}").mock(
                return_value=httpx.Response(200, json={"ownedDevices": []})
            )
            nintendo.fetch_library("session-token", "na-123")
        assert route.calls[0].request.headers["authorization"] == "Bearer fake-access"

    def test_a_400_update_required_says_nintendo_rejected_the_request(self):
        with respx.mock:
            self._mock_token()
            respx.get(f"{nintendo.MOON_API_BASE}{nintendo.OWNED_DEVICES_PATH}").mock(
                return_value=httpx.Response(
                    400, json={"errorCode": "update_required", "detail": "update required"}
                )
            )
            with pytest.raises(nintendo.NintendoRequestRejectedError) as exc:
                nintendo.fetch_library("session-token", "na-123")
        assert str(exc.value) == nintendo.SWITCH_REQUEST_REJECTED

    def test_the_message_has_no_url_status_or_id(self):
        message = nintendo.SWITCH_REQUEST_REJECTED
        for leaked in ("http", "400", "Bad Request", "na-123"):
            assert leaked not in message

    def test_a_401_says_to_link_again(self):
        with respx.mock:
            self._mock_token()
            respx.get(f"{nintendo.MOON_API_BASE}{nintendo.OWNED_DEVICES_PATH}").mock(
                return_value=httpx.Response(401)
            )
            with pytest.raises(nintendo.NintendoAuthenticationError) as exc:
                nintendo.fetch_library("session-token", "na-123")
        assert str(exc.value) == nintendo.sync_messages.SWITCH_LINK_STOPPED

    def test_a_404_for_devices_does_not_claim_no_console_is_paired(self):
        with respx.mock:
            self._mock_token()
            respx.get(f"{nintendo.MOON_API_BASE}{nintendo.OWNED_DEVICES_PATH}").mock(
                return_value=httpx.Response(404)
            )
            with pytest.raises(nintendo.NintendoRequestRejectedError) as exc:
                nintendo.fetch_library("session-token", "na-123")
        assert str(exc.value) == nintendo.SWITCH_NOTHING_FOUND
        assert "needs an update" in nintendo.SWITCH_NOTHING_FOUND
        assert "pair" in nintendo.SWITCH_NOTHING_FOUND

    def test_a_404_for_a_devices_summaries_is_not_dropped_silently(self, caplog):
        with respx.mock:
            self._mock_token()
            respx.get(f"{nintendo.MOON_API_BASE}{nintendo.OWNED_DEVICES_PATH}").mock(
                return_value=httpx.Response(200, json={"ownedDevices": [{"deviceId": "device-1"}]})
            )
            respx.get(f"{nintendo.MOON_API_BASE}{nintendo.DAILY_SUMMARIES_PATH}").mock(
                return_value=httpx.Response(404)
            )
            with pytest.raises(nintendo.NintendoRequestRejectedError) as exc:
                nintendo.fetch_library("session-token", "na-123")
        assert str(exc.value) == nintendo.SWITCH_NOTHING_FOUND

    def test_an_other_400_gets_its_own_message(self):
        with respx.mock:
            self._mock_token()
            respx.get(f"{nintendo.MOON_API_BASE}{nintendo.OWNED_DEVICES_PATH}").mock(
                return_value=httpx.Response(400, json={"errorCode": "something_else"})
            )
            with pytest.raises(nintendo.NintendoRequestRejectedError) as exc:
                nintendo.fetch_library("session-token", "na-123")
        assert str(exc.value) == nintendo.SWITCH_REFUSED_UNEXPLAINED

    def test_a_devices_reply_without_the_expected_key_is_an_error_not_an_empty_library(self, caplog):
        with respx.mock:
            self._mock_token()
            respx.get(f"{nintendo.MOON_API_BASE}{nintendo.OWNED_DEVICES_PATH}").mock(
                return_value=httpx.Response(200, json={"items": [{"deviceId": "secret-device"}]})
            )
            with caplog.at_level("WARNING"):
                with pytest.raises(nintendo.NintendoRequestRejectedError) as exc:
                    nintendo.fetch_library("session-token", "na-123")
        assert str(exc.value) == nintendo.SWITCH_REPLY_UNEXPECTED
        assert "ownedDevices" in caplog.text
        assert "secret-device" not in caplog.text

    def test_a_summaries_reply_without_the_expected_key_is_an_error(self, caplog):
        with respx.mock:
            self._mock_token()
            respx.get(f"{nintendo.MOON_API_BASE}{nintendo.OWNED_DEVICES_PATH}").mock(
                return_value=httpx.Response(200, json={"ownedDevices": [{"deviceId": "device-1"}]})
            )
            respx.get(f"{nintendo.MOON_API_BASE}{nintendo.DAILY_SUMMARIES_PATH}").mock(
                return_value=httpx.Response(200, json={"items": [{"date": "2026-01-01"}]})
            )
            with caplog.at_level("WARNING"):
                with pytest.raises(nintendo.NintendoRequestRejectedError) as exc:
                    nintendo.fetch_library("session-token", "na-123")
        assert str(exc.value) == nintendo.SWITCH_REPLY_UNEXPECTED
        assert "dailySummaries" in caplog.text

    def test_an_account_with_no_consoles_still_reports_zero_devices(self):
        with respx.mock:
            self._mock_token()
            respx.get(f"{nintendo.MOON_API_BASE}{nintendo.OWNED_DEVICES_PATH}").mock(
                return_value=httpx.Response(200, json={"ownedDevices": []})
            )
            result = nintendo.fetch_library("session-token", "na-123")
        assert result == {"titles": [], "device_count": 0}

    def test_sends_the_model_header(self):
        assert nintendo._MOON_HEADERS["X-Moon-Model"] == nintendo.MOON_DEVICE_MODEL

    def test_a_server_error_says_nintendo_could_not_be_reached(self):
        with respx.mock:
            self._mock_token()
            respx.get(f"{nintendo.MOON_API_BASE}{nintendo.OWNED_DEVICES_PATH}").mock(
                return_value=httpx.Response(503)
            )
            with pytest.raises(nintendo.NintendoRequestRejectedError) as exc:
                nintendo.fetch_library("session-token", "na-123")
        assert str(exc.value) == nintendo.SWITCH_UNREACHABLE
