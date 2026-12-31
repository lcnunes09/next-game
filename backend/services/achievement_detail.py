"""
Per-achievement/trophy detail — name, description, unlock state — behind
the aggregate counts on UserGameSource. See UserGameAchievement's own
docstring in models.py for why this exists and why it's deliberately not
backfilled for a whole library.

Xbox is the exception: its normal sync already gets full per-achievement
detail for free (services/xbox.py's _decorate), so Xbox rows are persisted
during the regular sync path (services/xbox_sync.py), not through this
module. This module covers Steam (needs a new schema call) and PlayStation
(needs a new, rate-budget-expensive per-trophy call) — the two platforms
where getting detail costs something extra, which is exactly why it's
fetched lazily, only for a game someone actually asked about, not for the
whole library up front.
"""
import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

import platforms
from models import PlatformAccount, UserGameAchievement, UserGameSource
from services.rate_limiter import Lane

logger = logging.getLogger(__name__)

#: How long a fetch is trusted before a fresh one is worth the cost —
#: matches CONTINUE_PLAYING_MIN_STALENESS_DAYS' own cadence reasoning in
#: recommender/hybrid.py: a game only reaches this feature once it's
#: already sat untouched for two weeks, so refreshing more often than that
#: buys nothing real.
DETAIL_STALENESS_DAYS = 14


def upsert_achievements(db: Session, user_game_source: UserGameSource, entries: list[dict]) -> list[UserGameAchievement]:
    """
    entries: [{external_key, name, description, unlocked, unlocked_at,
    trophy_group_id?, trophy_type?, rarity_pct?, points?, is_rare?,
    is_base_game?, set_id?, set_name?, icon_url?}]. Upserts by
    (user_game_source_id, external_key) — idempotent, calling again just
    refreshes.
    """
    now = datetime.now(timezone.utc)
    existing = {
        row.external_key: row
        for row in db.query(UserGameAchievement)
        .filter(UserGameAchievement.user_game_source_id == user_game_source.id)
        .all()
    }
    result = []
    for entry in entries:
        key = entry.get("external_key")
        if not key:
            continue
        row = existing.get(key)
        if row is None:
            row = UserGameAchievement(user_game_source_id=user_game_source.id, external_key=key)
            db.add(row)
        row.name = entry.get("name")
        row.description = entry.get("description")
        row.unlocked = bool(entry.get("unlocked"))
        row.unlocked_at = entry.get("unlocked_at")
        row.trophy_group_id = entry.get("trophy_group_id")
        row.trophy_type = entry.get("trophy_type")
        row.rarity_pct = entry.get("rarity_pct")
        row.points = entry.get("points")
        row.is_rare = entry.get("is_rare")
        row.is_base_game = entry.get("is_base_game")
        row.set_id = entry.get("set_id")
        row.set_name = entry.get("set_name")
        row.icon_url = entry.get("icon_url")
        row.fetched_at = now
        result.append(row)
    db.flush()
    return result


def needs_fetch(user_game_source: UserGameSource) -> bool:
    """No detail persisted yet, or what's there is old enough to be worth refreshing."""
    if not user_game_source.achievements:
        return True
    fetched_at = user_game_source.achievements[0].fetched_at
    if fetched_at is None:
        return True
    if fetched_at.tzinfo is None:
        fetched_at = fetched_at.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - fetched_at).days >= DETAIL_STALENESS_DAYS


async def fetch_and_persist_achievement_detail(
    db: Session, user_game_source: UserGameSource, *, steam_id: Optional[str] = None,
    lane: Lane = Lane.INTERACTIVE,
) -> list[UserGameAchievement]:
    """
    Dispatch by platform, fetch fresh detail, persist it. Returns the
    persisted rows (empty list if nothing usable came back or the
    platform/inputs aren't supported). Never raises — callers should
    proceed without detail on failure, matching this app's existing
    per-explanation fallback discipline (see api/recommendations.py's own
    `except Exception` around nudge generation).
    """
    try:
        if user_game_source.platform == platforms.STEAM:
            entries = await _fetch_steam_entries(user_game_source, steam_id=steam_id, lane=lane)
        elif user_game_source.platform in (platforms.PS5, platforms.PS4, platforms.PS3, platforms.PS_VITA):
            # PSNAWP's own client is synchronous (unlike Steam's httpx call
            # above) — this blocks the event loop for the duration of the
            # real network round-trip. Acceptable here the same way the
            # existing lazy Steam-tag enrichment in the discover endpoint
            # already blocks inline: this fires only when a user actually
            # opens one explanation, not on every request, and the whole
            # endpoint is already synchronous DB work + a blocking Ollama
            # call regardless.
            entries = fetch_psn_entries(db, user_game_source)
        else:
            # Xbox is persisted during the normal sync path (see
            # services/xbox_sync.py); the generic platforms.PLAYSTATION
            # bucket (no specific console resolved) has no np_communication_id
            # to key a per-title trophy fetch on. Neither is an error.
            return []
    except Exception:
        logger.warning(
            "Achievement detail fetch failed for source %s (%s)",
            user_game_source.id, user_game_source.platform, exc_info=True,
        )
        return []

    if not entries:
        return []
    return upsert_achievements(db, user_game_source, entries)


async def fetch_detail_outcome(
    db: Session, user_game_source: UserGameSource, *, steam_id: Optional[str] = None,
    lane: Lane = Lane.INTERACTIVE,
) -> tuple[str, list[UserGameAchievement]]:
    """
    Like fetch_and_persist_achievement_detail, but says what happened, for the
    background unlock-date fetch (services/unlock_backfill.py):

    - ("answered", rows): the platform replied. rows is empty when it holds
      no achievements for this game, which is a real answer.
    - ("unavailable", []): the call did not work (network, rate limit, expired
      sign-in, missing input). Says nothing about the game, so callers must not
      count it against it.

    Never raises.
    """
    try:
        if user_game_source.platform == platforms.STEAM:
            if not steam_id or not user_game_source.platform_game_id:
                return "unavailable", []
            from api.steam import fetch_achievement_detail

            entries = await fetch_achievement_detail(
                steam_id, int(user_game_source.platform_game_id), lane=lane,
            )
        elif user_game_source.platform in (platforms.PS5, platforms.PS4, platforms.PS3, platforms.PS_VITA):
            if not (user_game_source.platform_extra or {}).get("np_communication_id"):
                return "answered", []  # permanent: this copy has no trophy list to ask for
            account = (
                db.query(PlatformAccount)
                .filter(
                    PlatformAccount.user_id == user_game_source.user_game.user_id,
                    PlatformAccount.platform == platforms.PLAYSTATION,
                )
                .first()
            )
            if not account or not account.oauth_token:
                return "unavailable", []
            from services.psn import fetch_trophy_detail

            entries = fetch_trophy_detail(
                account.oauth_token, user_game_source.platform_extra["np_communication_id"],
                user_game_source.platform,
            )
        else:
            return "answered", []
    except Exception:
        logger.warning(
            "Achievement detail fetch failed for source %s (%s)",
            user_game_source.id, user_game_source.platform, exc_info=True,
        )
        return "unavailable", []

    if entries is None:
        return "unavailable", []
    if not entries:
        return "answered", []
    return "answered", upsert_achievements(db, user_game_source, entries)


async def _fetch_steam_entries(
    source: UserGameSource, *, steam_id: Optional[str], lane: Lane = Lane.INTERACTIVE,
) -> list[dict]:
    from api.steam import fetch_achievement_detail

    if not steam_id or not source.platform_game_id:
        return []
    try:
        appid = int(source.platform_game_id)
    except (TypeError, ValueError):
        return []
    return await fetch_achievement_detail(steam_id, appid, lane=lane) or []


def fetch_psn_entries(db: Session, source: UserGameSource) -> list[dict]:
    """
    Public (not just this module's own dispatcher): services/completion_capture.py
    reuses this directly for its synchronous capture path — PSN's underlying
    fetch is synchronous regardless, so that path never needs the async
    dispatcher above at all.
    """
    from services.psn import fetch_trophy_detail

    np_communication_id = (source.platform_extra or {}).get("np_communication_id")
    if not np_communication_id:
        return []

    account = (
        db.query(PlatformAccount)
        .filter(
            PlatformAccount.user_id == source.user_game.user_id,
            PlatformAccount.platform == platforms.PLAYSTATION,
        )
        .first()
    )
    if not account or not account.oauth_token:
        return []

    return fetch_trophy_detail(account.oauth_token, np_communication_id, source.platform) or []
