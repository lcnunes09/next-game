"""
User-facing sync error messages shared by the code that writes them and the
code that classifies them (services.sync_status.classify_error).

Keeping them here means a reworded message cannot silently change which
"what to do next" copy the Library page shows.
"""

STEAM_PROFILE_PRIVATE = (
    "Steam can't see your games. Set your profile's Game details to Public, then sync again."
)
STEAM_PROFILE_NOT_FOUND = (
    "Steam profile not found. Make sure your Steam profile is set to public, then sync again."
)

XBOX_AUTH_EXPIRED = (
    "The Xbox authorisation is no longer valid. Select Reconnect to link the account again."
)
# Wording older versions stored; still classified as expired until the next sync
# replaces it. Left out of ALL_CLASSIFIED on purpose: it is covered by the
# REAL_MESSAGES table in tests/unit/test_sync_error_messages.py.
XBOX_AUTH_EXPIRED_LEGACY = (
    "The Xbox authorisation is no longer valid. Link the account again."
)

PSN_SESSION_EXPIRED = (
    "That PlayStation session has expired — link your account again on the Platforms tab."
)
PSN_CODE_REJECTED = (
    "That PlayStation code didn't work — it may be malformed, already "
    "used, or expired. Get a fresh one and try again."
)
PSN_CODE_STOPPED = (
    "Your PlayStation code has stopped working — most likely it's "
    "simply expired, which happens roughly every 10 days. Paste a "
    "fresh one to keep syncing."
)
PSN_AUTH_MISSING = "The PlayStation authorisation is missing. Link the account again."

# Reasons a PlayStation sync stopped that are NOT a rejected sign-in. Their stored outcome is never
# sign_in_failed, which is what switches the daily sync off until the user links again
# (specs/platform-call-safety.md).
PSN_THROTTLED = (
    "PlayStation asked the app to slow down, so this sync stopped early. Your sign-in is fine. "
    "The next sync will try again later."
)
PSN_BUDGET_STOPPED = (
    "The app paused PlayStation calls to stay within its own safety limit. Your sign-in is fine. "
    "Try again in about 15 minutes."
)
PSN_BUDGET_UNAVAILABLE = (
    "The app could not check its PlayStation safety limit, so it did not call PlayStation. "
    "Your sign-in is fine. Try again shortly."
)
PSN_LIMIT_REACHED = (
    "The app reached its own safety limit for PlayStation calls, so this sync stopped before anything "
    "was updated. Your sign-in is fine. The next sync will try again later."
)
PSN_UNAVAILABLE = "PlayStation did not answer properly. Your sign-in is fine. The next sync will try again."

# The saved sign-in exists but cannot be read: the token encryption key was lost
# or changed (specs/token-encryption.md). Nothing is deleted; linking again fixes it.
TOKEN_UNREADABLE = (
    "The saved sign-in for this account can't be read because the encryption "
    "key changed. Link the account again."
)

# Xbox stops that are not a rejected sign-in: their stored outcome is never sign_in_failed, so
# the daily sync keeps running (specs/platform-call-safety.md).
XBOX_THROTTLED = (
    "Xbox asked the app to slow down, so this sync stopped early and some games may not be updated yet. "
    "Your sign-in is fine. The next sync will carry on where this one stopped."
)
XBOX_LIMIT_REACHED = (
    "The app reached its own safety limit for Xbox calls, so this sync stopped early and some games may not "
    "be updated yet. Your sign-in is fine. The next sync will carry on where this one stopped."
)
XBOX_UNAVAILABLE = (
    "The app could not make Xbox calls safely right now. Your sign-in is fine. The next sync will try again."
)

STEAM_THROTTLED = (
    "Steam asked the app to slow down, so this sync updated playtime but skipped some achievements. "
    "The next sync will try again later."
)
STEAM_UNAVAILABLE = (
    "Steam did not answer properly, so this sync stopped early. The next sync will try again later."
)
STEAM_LIMIT_REACHED = (
    "The app reached its own safety limit for Steam calls, so this sync updated playtime but skipped "
    "some achievements. The next sync will try again later."
)

SWITCH_THROTTLED = (
    "Nintendo asked the app to slow down or did not answer properly, so this sync stopped early. Your link is fine. "
    "The next sync will try again later."
)
SWITCH_LIMIT_REACHED = (
    "The app reached its own safety limit for Nintendo calls, so this sync stopped before anything "
    "was updated. Your link is fine. Try again later."
)
SWITCH_BUDGET_UNAVAILABLE = (
    "The app could not check its Nintendo safety limit, so it did not call Nintendo. "
    "Your link is fine. Try again shortly."
)

SWITCH_LINK_STOPPED = (
    "This Nintendo Switch link has stopped working — link it again "
    "from Settings."
)
SWITCH_LINK_EXPIRED = "This Nintendo link has expired or was already used. Start the link again."

#: The messages that used to decide, by their text, that a sign-in had failed. Only the one-time
#: migration that gave existing rows a stored outcome (0082) reads this; everything else uses the
#: stored outcome (services/sync_state.py).
LEGACY_SIGN_IN_MESSAGES = frozenset({
    XBOX_AUTH_EXPIRED, XBOX_AUTH_EXPIRED_LEGACY, PSN_SESSION_EXPIRED, PSN_CODE_REJECTED, PSN_CODE_STOPPED,
    PSN_AUTH_MISSING, TOKEN_UNREADABLE, SWITCH_LINK_STOPPED, SWITCH_LINK_EXPIRED,
})

#: Constant names the classifier relies on; tests pin their wording.
ALL_CLASSIFIED = (
    "STEAM_PROFILE_PRIVATE", "STEAM_PROFILE_NOT_FOUND", "XBOX_AUTH_EXPIRED", "PSN_SESSION_EXPIRED",
    "PSN_CODE_REJECTED", "PSN_CODE_STOPPED", "PSN_AUTH_MISSING", "SWITCH_LINK_STOPPED",
    "PSN_THROTTLED", "PSN_BUDGET_STOPPED", "PSN_BUDGET_UNAVAILABLE", "PSN_LIMIT_REACHED", "PSN_UNAVAILABLE",
    "SWITCH_LINK_EXPIRED", "TOKEN_UNREADABLE", "XBOX_THROTTLED", "XBOX_LIMIT_REACHED", "XBOX_UNAVAILABLE",
    "STEAM_THROTTLED", "STEAM_UNAVAILABLE", "STEAM_LIMIT_REACHED", "SWITCH_THROTTLED", "SWITCH_LIMIT_REACHED", "SWITCH_BUDGET_UNAVAILABLE",
)
