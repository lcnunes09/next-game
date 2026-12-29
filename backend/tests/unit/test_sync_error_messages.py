"""The error text the sync paths store, and how it is classified and sanitised."""
import pytest

from services import sync_messages, sync_state
from services.sync_status import classify_error

# The messages exactly as users see them today. A wording change must break
# this table, so classify_error cannot silently fall back to a generic code.
REAL_MESSAGES = [
    ("The Xbox authorisation is no longer valid. Select Reconnect to link the account again.", "token_expired"),
    # Wording stored by earlier versions must keep classifying as expired.
    ("The Xbox authorisation is no longer valid. Link the account again.", "token_expired"),
    ("That PlayStation session has expired — link your account again on the Platforms tab.", "token_expired"),
    ("That PlayStation code didn't work — it may be malformed, already "
     "used, or expired. Get a fresh one and try again.", "token_expired"),
    ("Your PlayStation code has stopped working — most likely it's "
     "simply expired, which happens roughly every 10 days. Paste a "
     "fresh one to keep syncing.", "token_expired"),
    ("The PlayStation authorisation is missing. Link the account again.", "token_expired"),
    ("This Nintendo Switch link has stopped working — link it again "
     "from Settings.", "token_expired"),
    ("This Nintendo link has expired or was already used. Start the link again.", "token_expired"),
    ("The saved sign-in for this account can't be read because the encryption "
     "key changed. Link the account again.", "token_expired"),
    ("Xbox asked the app to slow down, so this sync stopped early and some games may not be updated yet. "
     "Your sign-in is fine. The next sync will carry on where this one stopped.", "sync_failed"),
    ("The app reached its own safety limit for Xbox calls, so this sync stopped early and some games may not "
     "be updated yet. Your sign-in is fine. The next sync will carry on where this one stopped.", "sync_failed"),
    ("The app could not make Xbox calls safely right now. Your sign-in is fine. The next sync will try again.",
     "sync_failed"),
    ("Steam did not answer properly, so this sync stopped early. The next sync will try again later.",
     "sync_failed"),
    ("Steam asked the app to slow down, so this sync updated playtime but skipped some achievements. "
     "The next sync will try again later.", "sync_failed"),
    ("The app reached its own safety limit for Steam calls, so this sync updated playtime but skipped "
     "some achievements. The next sync will try again later.", "sync_failed"),
    ("Nintendo asked the app to slow down or did not answer properly, so this sync stopped early. Your link is fine. "
     "The next sync will try again later.", "sync_failed"),
    ("The app reached its own safety limit for Nintendo calls, so this sync stopped before anything "
     "was updated. Your link is fine. Try again later.", "sync_failed"),
    ("The app could not check its Nintendo safety limit, so it did not call Nintendo. "
     "Your link is fine. Try again shortly.", "sync_failed"),
    ("PlayStation asked the app to slow down, so this sync stopped early. Your sign-in is fine. "
     "The next sync will try again later.", "sync_failed"),
    ("The app paused PlayStation calls to stay within its own safety limit. Your sign-in is fine. "
     "Try again in about 15 minutes.", "sync_failed"),
    ("The app reached its own safety limit for PlayStation calls, so this sync stopped before anything "
     "was updated. Your sign-in is fine. The next sync will try again later.", "sync_failed"),
    ("The app could not check its PlayStation safety limit, so it did not call PlayStation. "
     "Your sign-in is fine. Try again shortly.", "sync_failed"),
    ("PlayStation did not answer properly. Your sign-in is fine. The next sync will try again.", "sync_failed"),
    ("Steam can't see your games. Set your profile's Game details to Public, then sync again.",
     "steam_profile_private"),
    ("Steam profile not found. Make sure your Steam profile is set to public, then sync again.",
     "steam_profile_not_found"),
    ("Library sync failed. Check STEAM_API_KEY, Docker can reach the internet, and backend logs.",
     "sync_failed"),
    ("Xbox sync failed: boom", "sync_failed"),
]


@pytest.mark.parametrize("message,code", REAL_MESSAGES)
def test_classifies_the_messages_the_sync_paths_write(message, code):
    outcome = sync_state.SIGN_IN_FAILED if code == "token_expired" else sync_state.ERROR
    assert classify_error(message, outcome) == code


@pytest.mark.parametrize("message,code", REAL_MESSAGES)
def test_the_stored_outcome_decides_a_failed_sign_in_not_the_wording(message, code):
    if code == "token_expired":
        assert classify_error(message, sync_state.ERROR) == "sync_failed"
    else:
        assert classify_error(message, sync_state.SIGN_IN_FAILED) in {
            "token_expired", "steam_profile_private", "steam_profile_not_found",
        }


def test_no_error_has_no_code():
    assert classify_error(None) is None
    assert classify_error("") is None


def test_shared_constants_hold_the_real_wording():
    literals = {m for m, _ in REAL_MESSAGES}
    for name in sync_messages.ALL_CLASSIFIED:
        assert getattr(sync_messages, name) in literals, name


@pytest.mark.parametrize("raw,leaked", [
    ("failed: https://api.example.com/x?key=SECRET123&steamid=1", "SECRET123"),
    ("Client error for url 'https://u:pw@host/p?access_token=abc.def'", "pw@"),
    ("Authorization: Bearer abcDEF123.xyz-456", "abcDEF123"),
    ("bad refresh_token=r3fr3sh and npsso: n9ss0value", "r3fr3sh"),
    ("jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2ln failed", "eyJhbGciOiJIUzI1NiJ9"),
])
def test_sanitize_removes_credentials(raw, leaked):
    cleaned = sync_state.sanitize_error(raw)
    assert leaked not in cleaned
    assert len(cleaned) <= 500


def test_sanitize_keeps_plain_messages_and_truncates():
    assert sync_state.sanitize_error("Xbox sync failed: timeout") == "Xbox sync failed: timeout"
    assert len(sync_state.sanitize_error("x" * 900)) == 500
    assert sync_state.sanitize_error(None) == "Unknown error"


def test_set_error_stores_the_sanitised_text(db):
    from tests.conftest import DEFAULT_STEAM_ID, make_user, steam_account
    from unittest.mock import patch

    make_user(db)
    with patch("database.SessionLocal", return_value=db):
        sync_state.set_steam_error(DEFAULT_STEAM_ID, "boom https://h/p?token=TOPSECRET")
    db.expire_all()
    assert "TOPSECRET" not in steam_account(db).sync_last_error
