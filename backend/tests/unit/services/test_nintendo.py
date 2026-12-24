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
import respx

from services import nintendo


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

    def test_an_unrelated_url_is_rejected(self):
        with pytest.raises(nintendo.NintendoAuthenticationError):
            nintendo.parse_redirect("https://example.com/not-the-right-thing")

    def test_a_url_missing_state_is_rejected(self):
        with pytest.raises(nintendo.NintendoAuthenticationError):
            nintendo.parse_redirect(f"npf{nintendo.CLIENT_ID}://auth?session_token_code=abc")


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
    """entries: (application_id, minutes, title, image_url)."""
    return {
        "date": date,
        "playingTime": sum(minutes for _, minutes, _, _ in entries),
        "playedApps": [
            {"applicationId": app_id, "title": title, "imageUri": {"large": image}}
            for app_id, _, title, image in entries
        ],
        "devicePlayers": [
            {
                "playerId": "player-1",
                "nickname": "Player One",
                "playingTime": sum(minutes for _, minutes, _, _ in entries),
                "playedApps": [
                    {"applicationId": app_id, "firstPlayDate": date, "playingTime": minutes}
                    for app_id, minutes, _, _ in entries
                ],
            }
        ],
    }


class TestFetchLibrary:
    def _mock_moon(self, devices: list[dict], summaries_by_device: dict[str, list[dict]]):
        respx.post(f"{nintendo.NA_API_BASE}/api/token").mock(
            return_value=httpx.Response(200, json={"access_token": "moon-access-token", "expires_in": 900})
        )
        respx.get(f"{nintendo.MOON_API_BASE}/v1/users/na-123/devices").mock(
            return_value=httpx.Response(200, json={"count": len(devices), "items": devices})
        )
        for device_id, summaries in summaries_by_device.items():
            respx.get(f"{nintendo.MOON_API_BASE}/v1/devices/{device_id}/daily_summaries").mock(
                return_value=httpx.Response(200, json={"count": len(summaries), "items": summaries})
            )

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
