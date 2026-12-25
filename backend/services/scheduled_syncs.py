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
- Anything unusual (no token, unreadable token, a sync already running or
  queued, a broker failure) skips that account and never raises.

Returns counts only: nothing here logs a token, a name or an exception text.
"""
from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timezone
from typing import Callable

from sqlalchemy.orm import Session

import platforms
from models import PlatformAccount
from services import sync_state, token_crypto, unlock_backfill

logger = logging.getLogger(__name__)

SCHEDULED_PLATFORMS = (platforms.XBOX, platforms.PLAYSTATION)


def _skip_reason(account: PlatformAccount, now: datetime) -> str | None:
    if account.oauth_token is token_crypto.UNREADABLE:
        return "token_unreadable"
    if not account.oauth_token:
        return "no_token"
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

    ``enqueue(user_id)`` hands one account to the sync worker.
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
