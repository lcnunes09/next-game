"""Daily Xbox and PlayStation syncs (specs/year-wrap-up-truthful-data.md).

Why: a play-change log is only day-level when each platform is checked daily,
and Steam was the only platform on a schedule. This queues the same sync a
press of Sync queues, with the same claim, so a person pressing Sync at the
same moment never starts a second one.

How it stays gentle:
- Never in the quiet hours (services/unlock_backfill.py), when the slow unlock
  fetch has the platforms to itself.
- PlayStation only while its shared request window has room, and only while its
  sign-in is valid; an expired sign-in is skipped without recording an error.
- Anything unusual (no token, unreadable token, a sign-in that already failed,
  a sync already running or queued, a broker failure) skips that account and
  never raises. A sign-in that failed stays skipped until the account is linked
  again, so a dead one is not called every day.
- Off when `next-game daily-sync off` set DAILY_PLATFORM_SYNC=false.
- It runs only while the app is running; a day it missed is not made up.

Returns counts only: nothing here logs a token, a name or an exception text.
"""
from __future__ import annotations

import logging
import json
from collections import Counter
from datetime import datetime, timezone
from typing import Callable, Optional

from sqlalchemy.orm import Session

import platforms
from models import PlatformAccount
from services import sync_messages, sync_state, token_crypto, unlock_backfill
from services.redis_client import safe_redis_from_url

logger = logging.getLogger(__name__)

SCHEDULED_PLATFORMS = (platforms.XBOX, platforms.PLAYSTATION)


def _skip_reason(account: PlatformAccount, now: datetime) -> str | None:
    if account.oauth_token is token_crypto.UNREADABLE:
        return "token_unreadable"
    if not account.oauth_token:
        return "no_token"
    if account.sync_last_error in sync_messages.TOKEN_EXPIRED_MESSAGES:
        return "sign_in_failed"
    if account.sync_started_at is not None and not sync_state.is_stale(account, now):
        return "already_syncing"
    if sync_state.is_queued(account, now):
        return "already_queued"
    if account.platform == platforms.PLAYSTATION:
        expires = account.oauth_expires_at
        if expires is not None and sync_state.ensure_aware_utc(expires) <= now:
            return "sign_in_expired"
        if not unlock_backfill.psn_has_headroom():
            return "psn_budget_busy"
    return None


def queue_daily(db: Session, platform: str, now: datetime, enqueue: Callable[[int], object]) -> dict:
    """Queue today's sync for every linked account of ``platform``.

    ``enqueue(user_id)`` hands one account to the sync worker. Returns
    ``{"queued": n, "skipped": {reason: count}}``; in the quiet hours every
    account is counted under ``quiet_hours`` (nothing when none are linked).
    """
    if platform not in SCHEDULED_PLATFORMS:
        raise ValueError(f"{platform} is not synced on a schedule")
    now = now.astimezone(timezone.utc)
    accounts = db.query(PlatformAccount).filter(PlatformAccount.platform == platform).all()
    skipped: Counter = Counter()
    queued = 0
    if unlock_backfill.in_quiet_hours(now):
        return {"queued": 0, "skipped": {"quiet_hours": len(accounts)} if accounts else {}}
    for account in accounts:
        reason = _skip_reason(account, now)
        if reason is None and not sync_state.try_queue(db, account, now):
            reason = "already_queued"
        if reason is not None:
            skipped[reason] += 1
            continue
        try:
            enqueue(account.user_id)
            queued += 1
        except Exception:  # noqa: BLE001 - a broker failure means nothing was queued
            logger.warning("Could not queue the daily %s sync", platform)
            account.sync_queued_at = None
            db.commit()
            skipped["queue_failed"] += 1
    return {"queued": queued, "skipped": dict(skipped)}


# ── the scheduled entry point and what `next-game daily-sync status` shows ───

_LAST_KEY = "daily_sync:last:{platform}"
_LAST_TTL_SECONDS = 14 * 24 * 3600


def _remember(platform: str, now: datetime, result: dict) -> None:
    client = safe_redis_from_url(_redis_url())
    if client is None:
        return
    try:
        client.set(_LAST_KEY.format(platform=platform), json.dumps({"at": now.isoformat(), **result}), ex=_LAST_TTL_SECONDS)
    except Exception:  # noqa: BLE001 - a status note must never break a sync
        logger.warning("Could not record the last daily sync outcome")


def _redis_url() -> str:
    from config import get_settings

    return get_settings().redis_url


def run_scheduled(
    db: Session, platform: str, now: datetime, tasks: dict[str, Callable[[int], object]], *, enabled: bool
) -> dict:
    """What the daily beat entry runs: queue the platform's sync, or note that the switch is off."""
    if not enabled:
        count = db.query(PlatformAccount).filter(PlatformAccount.platform == platform).count()
        result = {"queued": 0, "skipped": {"switched_off": count}}
    else:
        result = queue_daily(db, platform, now, tasks[platform])
    _remember(platform, now, result)
    return result


def last_outcomes() -> dict[str, Optional[dict]]:
    """The last scheduled run per platform, or None when none was recorded."""
    client = safe_redis_from_url(_redis_url())
    found: dict[str, Optional[dict]] = {}
    for platform in SCHEDULED_PLATFORMS:
        raw = None
        if client is not None:
            try:
                raw = client.get(_LAST_KEY.format(platform=platform))
            except Exception:  # noqa: BLE001
                raw = None
        found[platform] = json.loads(raw) if raw else None
    return found
