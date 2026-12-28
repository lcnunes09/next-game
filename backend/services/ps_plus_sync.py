"""
PlayStation Plus catalog sync.

Confirmed via scripts/subscriptions-spike/psplus.py, by reading psn-api's
(github.com/achievements-app/psn-api) own persisted-query hash table rather
than guessing: getPurchasedGameList / purchasedTitlesRetrieve with
membership="PS_PLUS" returns exactly the titles this account has *because of*
the subscription — measured at 210 titles, correctly excluding titles the
account owns outright.

Unlike Game Pass, this needs the account's own npsso and is account-scoped,
not global — see SubscriptionCatalogEntry's docstring on why entries here
carry a user_id. It's also manual-trigger only (a "Sync PS Plus catalog"
button, see api/platforms.py), not piggybacked on library sync and not
scheduled: refetching a catalog that only changes monthly on every library
sync would burn the self-imposed PSN request budget (services/
psn_rate_limit.py) for no benefit — the exact reason PSN library sync itself
stays manual (see tasks/sync_tasks.py's sync_psn_library_task docstring).

Every raw HTTP call this module makes is counted against that same budget
explicitly. The shared rate-limit hook (psn._make_client) only sees
calls that go through psnawp's own client methods — these paginated GraphQL
calls are hand-rolled, exactly like the spike script referenced above, so
they'd otherwise bypass the budget entirely.
"""
import json
import logging
import urllib.parse
from datetime import datetime, timezone

import httpx
from sqlalchemy.orm import Session

import platforms
import subscriptions
from config import get_settings
from models import GamePlatformRef, PlatformAccount
from services import call_guard, http_identity, psn_rate_limit, sync_messages
from services.psn import (
    PSNAuthenticationError, PSNThrottled, PSNUnavailable, _classify_fetch_error, _make_client,
)
from services.subscription_matching import build_normalised_index, find_or_create_game, sweep_stale_entries, upsert_entry

logger = logging.getLogger(__name__)
settings = get_settings()

API_URL = "https://web.np.playstation.com/api/graphql/v1/op"
GET_PURCHASED_GAME_LIST_HASH = "827a423f6a8ddca4107ac01395af2ec0eafd8396fc7fa204aaf9b7ed2eefa168"
PAGE_SIZE = 100


def _access_token(npsso: str) -> str:
    """Same lazy-exchange pattern as psn.exchange_npsso: PSNAWP defers the
    real token exchange until the first authenticated call. Goes through
    _make_client so the shared rate-limit hook gets installed and this one
    psnawp-native call (trophy_summary) is counted by it automatically."""
    client = _make_client(npsso)
    try:
        client.me().trophy_summary()
    except Exception as exc:  # noqa: BLE001
        raise (
            _classify_fetch_error(exc, sign_in_message=sync_messages.PSN_SESSION_EXPIRED)
            or PSNAuthenticationError(sync_messages.PSN_SESSION_EXPIRED)
        ) from exc
    return client.authenticator.token_response["access_token"]


def _fetch_page(access_token: str, start: int) -> dict:
    variables = {
        "isActive": True,
        "platform": ["ps4", "ps5"],
        "size": PAGE_SIZE,
        "start": start,
        "sortBy": "ACTIVE_DATE",
        "sortDirection": "desc",
        "membership": "PS_PLUS",
    }
    extensions = {"persistedQuery": {"version": 1, "sha256Hash": GET_PURCHASED_GAME_LIST_HASH}}
    query = urllib.parse.urlencode({
        "operationName": "getPurchasedGameList",
        "variables": json.dumps(variables),
        "extensions": json.dumps(extensions),
    })

    try:
        guard = psn_rate_limit.before_request(settings.redis_url)
    except Exception as exc:  # noqa: BLE001
        raise (_classify_fetch_error(exc) or exc) from exc
    try:
        with httpx.Client(timeout=20) as client:
            resp = client.get(
                f"{API_URL}?{query}",
                headers={
                    **http_identity.headers(),
                    "Authorization": f"Bearer {access_token}",
                    "content-type": "application/json",
                },
            )
    except httpx.TransportError as exc:  # timeouts and dropped connections
        psn_rate_limit.record(settings.redis_url, 1)  # it still reached Sony's server
        call_guard.end_call(guard, call_guard.TIMEOUT_KIND)
        raise PSNUnavailable(sync_messages.PSN_UNAVAILABLE) from exc
    except BaseException:
        psn_rate_limit.record(settings.redis_url, 1)
        call_guard.end_call(guard)
        raise
    kind = {429: call_guard.THROTTLED_KIND}.get(resp.status_code) or (
        call_guard.SERVER_KIND if resp.status_code >= 500 else None
    )
    psn_rate_limit.record(settings.redis_url, 1)  # counts even a failed attempt
    call_guard.end_call(guard, kind, resp.status_code if kind else None)
    if resp.status_code == 429:
        raise PSNThrottled(sync_messages.PSN_THROTTLED)
    if resp.status_code >= 500:
        raise PSNUnavailable(sync_messages.PSN_UNAVAILABLE)
    if resp.status_code == 401:
        raise PSNAuthenticationError(sync_messages.PSN_SESSION_EXPIRED)

    resp.raise_for_status()
    return resp.json()


def fetch_full_catalog(npsso: str) -> list[dict]:
    access_token = _access_token(npsso)
    games: list[dict] = []
    start = 0
    while True:
        data = _fetch_page(access_token, start)
        node = data["data"]["purchasedTitlesRetrieve"]
        games.extend(node["games"])
        if node["pageInfo"]["isLast"]:
            break
        start += PAGE_SIZE
    return games


def _find_or_create_game(db: Session, title: dict, index: dict[str, int]):
    """Short-circuits on GamePlatformRef when this account's own PSN library
    sync already resolved an identity for this title (the common case: a
    subscription title the user has actually played) — psn_sync.py's own
    _find_game pattern, reused. Falls back to normalised-name matching for
    titles the account never played."""
    title_id = title.get("titleId")
    if title_id:
        ref = (
            db.query(GamePlatformRef)
            .filter(
                GamePlatformRef.platform == platforms.PLAYSTATION,
                GamePlatformRef.platform_game_id == title_id,
            )
            .first()
        )
        if ref:
            return ref.game
    return find_or_create_game(db, title["name"], index)


def sync_catalog(db: Session, account: PlatformAccount) -> dict:
    """Sync one account's PS Plus catalog. Idempotent, scoped to account.user_id."""
    run_started_at = datetime.now(timezone.utc)
    index = build_normalised_index(db)

    games = fetch_full_catalog(account.oauth_token)

    seen_game_ids: set[int] = set()
    for title in games:
        if not title.get("name"):
            continue
        game = _find_or_create_game(db, title, index)
        if game.id in seen_game_ids:
            continue
        seen_game_ids.add(game.id)
        upsert_entry(db, game, subscriptions.PS_PLUS, run_started_at, user_id=account.user_id)
    db.commit()

    removed = sweep_stale_entries(
        db, subscriptions.PS_PLUS, run_started_at, user_id=account.user_id
    )
    db.commit()

    logger.info(
        "PS Plus catalog sync (user %s): %d titles seen, %d left the catalog",
        account.user_id, len(games), removed,
    )
    return {"seen": len(games), "removed": removed}
