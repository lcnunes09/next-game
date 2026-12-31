"""
Celery tasks for background processing:
- Library sync from Steam
- IGDB enrichment
- HLTB enrichment
- Model retraining
- Recommendation refresh
"""
import asyncio
import httpx
import logging
import time
import logging
from tasks.celery_app import celery_app
from services import call_policy, playtime_snapshots, unlock_backfill

logger = logging.getLogger(__name__)


def resolve_scheduled_steam_id() -> str | None:
    """
    Whose library the scheduled sync should refresh.

    NextGame is single-user and the account row is created the first time you
    sign in through Steam, so the database is the only source of truth. There is
    deliberately no configured default: if nobody has signed in there is nothing
    to sync, and inventing an ID would sync an account that does not exist.
    """
    from database import SessionLocal
    from models import User
    from services import sync_state
    import platforms

    db = SessionLocal()
    try:
        user = db.query(User).order_by(User.id).first()
        if user is None:
            return None
        account = sync_state.get_account(db, user.id, platforms.STEAM)
        return account.platform_user_id if account else None
    finally:
        db.close()


def bust_stats_cache(user_id: int) -> None:
    """Drop every cache built from the user's library after a background sync.

    A sync changes playtime, status and ownership without anyone touching the
    library screen, so Stats, Discover and Continue Playing would otherwise
    keep serving results built from the library as it was before the sync.
    Kept under its old name for the existing call sites.
    """
    from services.library_cache import library_changed

    library_changed(user_id)


def apply_auto_pause_after_sync(db, user_id: int) -> None:
    """Apply opt-in auto-pause after a platform sync finishes
    (specs/active-status.md). Never raises: a status sweep must not fail a sync."""
    from services import activity

    try:
        counts = activity.apply_auto_pause(db, user_id)
        if counts["paused"] or counts["resumed"]:
            db.commit()
    except Exception:
        logger.warning("Auto-pause sweep failed after sync for user_id=%s", user_id, exc_info=True)
        try:
            db.rollback()
        except Exception:
            pass


def record_playtime_snapshot(db, user_id: int, platform: str) -> None:
    """Refresh this week's playtime snapshot for one platform after its sync
    (specs/playtime-snapshots.md). Never raises: a snapshot problem must not
    turn a finished sync into a failed one."""
    from models import User

    try:
        # Save what the sync just set (its finish time, a cleared error) first,
        # so a snapshot failure below cannot roll those back.
        db.commit()
        user = db.get(User, user_id)
        if user is not None:
            playtime_snapshots.record_week(db, user, platform=platform)
            db.commit()
    except Exception:  # noqa: BLE001
        logger.exception("Could not record the playtime snapshot after the %s sync", platform)
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            logger.exception("Could not roll back after a playtime snapshot failure")


def record_all_playtime_snapshots(db) -> dict:
    """Record this week for every account on this machine. One account's
    failure is logged and counted, and does not stop the others."""
    from models import User

    rows = failed = 0
    users = db.query(User).order_by(User.id).all()
    for user in users:
        try:
            rows += playtime_snapshots.record_week(db, user)
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
            failed += 1
            logger.exception("Could not record the weekly playtime snapshot for one account")
    result = {"users": len(users), "rows": rows}
    if failed:
        result["failed"] = failed
    return result


@celery_app.task(name="tasks.sync_tasks.record_playtime_snapshots_task")
def record_playtime_snapshots_task():
    """Weekly safety net (specs/playtime-snapshots.md): records the current
    week even when no manual platform sync ran, from what the last syncs stored."""
    from database import SessionLocal

    db = SessionLocal()
    try:
        return record_all_playtime_snapshots(db)
    finally:
        db.close()


async def run_unlock_backfill_tick(db) -> dict:
    """One tick of the unlock-date fetch for every user who started it
    (specs/playtime-snapshots.md, Phase 4). One account's failure is logged
    (without its text, which could carry a URL) and does not stop the others."""
    from models import UnlockBackfillState, User

    ids = [row.user_id for row in db.query(UnlockBackfillState).filter_by(status="running").all()]
    for user_id in ids:
        user = db.get(User, user_id)
        if user is None:
            continue
        try:
            await unlock_backfill.run_batch(db, user)
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            logger.error("Unlock-date fetch tick failed (%s)", type(exc).__name__)
    return {"users": len(ids)}


#: Held for a little under the tick interval so a slow tick is never doubled up.
_UNLOCK_BACKFILL_LOCK = "unlock_backfill:tick"
_UNLOCK_BACKFILL_LOCK_SECONDS = 540


@celery_app.task(name="tasks.sync_tasks.backfill_unlock_dates_task")
def backfill_unlock_dates_task():
    """Every ten minutes. Does nothing unless the owner started the fetch."""
    from config import get_settings
    from database import SessionLocal
    from services.redis_client import safe_redis_from_url

    redis_client = safe_redis_from_url(get_settings().redis_url)
    if redis_client is not None:
        try:
            if not redis_client.set(_UNLOCK_BACKFILL_LOCK, "1", nx=True, ex=_UNLOCK_BACKFILL_LOCK_SECONDS):
                return {"skipped": "another tick is running"}
        except Exception:  # noqa: BLE001  Redis trouble must not block the tick.
            logger.warning("Could not take the unlock-date tick lock; carrying on")

    db = SessionLocal()
    try:
        return run_async(run_unlock_backfill_tick(db))
    finally:
        db.close()


def run_async(coro):
    """
    Run an async coroutine from a sync Celery task.

    The event-loop lookup and the actual run must not share one try/except:
    catching bare RuntimeError around `run_until_complete(coro)` also catches
    any RuntimeError the coroutine itself raises (e.g. RateLimitTimeout,
    which subclasses it) — and by the time that happens, `coro` has already
    started running, so retrying it via `asyncio.run(coro)` fails with
    "cannot reuse already awaited coroutine", masking whatever error the
    coroutine actually raised.
    """
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = None
    if loop is None or loop.is_closed():
        return asyncio.run(coro)
    return loop.run_until_complete(coro)


@celery_app.task(name="tasks.sync_tasks.sync_library_task", bind=True, max_retries=3)
def sync_library_task(self, steam_id: str = None):
    """
    Sync a Steam library.

    Called with an explicit ``steam_id`` from the API, and without one from the
    nightly beat schedule — in which case the signed-in account is read from the
    database (see :func:`resolve_scheduled_steam_id`).
    """
    from sqlalchemy.orm import joinedload
    from database import SessionLocal
    from models import User, UserGame
    from services import sync_state
    import platforms
    from api.steam import (
        fetch_owned_games, fetch_player_summary, fetch_achievements,
        upsert_user, upsert_game, upsert_user_game, SteamCallStats, log_sync_summary, stop_message,
    )
    from config import get_settings
    from services import call_guard, call_policy
    from datetime import datetime, timezone

    started = time.monotonic()
    target_steam_id = steam_id or resolve_scheduled_steam_id()
    if not target_steam_id:
        logger.error(
            "Scheduled library sync skipped: no account in the database. "
            "Sign in through Steam once so NextGame knows whose library to sync."
        )
        return {
            "error": "no_account",
            "detail": "No account has signed in yet — nothing to sync.",
        }

    db = SessionLocal()
    own_sync = False
    user_id = None
    call_stats = SteamCallStats()
    try:
        profile = run_async(fetch_player_summary(target_steam_id, stats=call_stats))
        if not profile:
            return {"error": "Steam profile not found or private"}

        user = upsert_user(db, target_steam_id, profile)
        # Plain int, read now: after a failed commit, user.id would reload from
        # the database inside the finally block below and could raise there.
        user_id = user.id
        now = datetime.now(timezone.utc)
        # Claim the sync on the account row, so a lock held here cannot block
        # another platform's sync for the same user.
        account = sync_state.ensure_account(db, user, platforms.STEAM, target_steam_id)
        if account.sync_started_at is not None and not sync_state.is_stale(account, now):
            return {"skipped": "sync_already_in_progress"}
        account.sync_started_at = now
        db.commit()
        own_sync = True

        games_raw = run_async(fetch_owned_games(target_steam_id, stats=call_stats))

        played = [g for g in games_raw if g.get("playtime_forever", 0) > 0]
        played_ids = {g["appid"] for g in played}

        for ug in (
            db.query(UserGame)
            .options(joinedload(UserGame.game))
            .filter(UserGame.user_id == user.id)
            .all()
        ):
            g = ug.game
            if g is None or g.steam_appid is None:
                continue
            aid = g.steam_appid
            if aid in played_ids:
                continue
            if (ug.achievement_unlocked or 0) > 0 or (ug.achievement_count or 0) > 0:
                sg = next((x for x in games_raw if x["appid"] == aid), None)
                if sg:
                    played.append(sg)
                    played_ids.add(aid)

        unplayed = [
            g
            for g in games_raw
            if g.get("playtime_forever", 0) == 0 and g["appid"] not in played_ids
        ]

        games_for_achievements = played + unplayed
        logger.info(
            "Celery sync: fetching achievements for %d owned games (%d with playtime>0, %d with 0)",
            len(games_for_achievements),
            len(played),
            len(unplayed),
        )

        ach_fetched = 0
        ach_skipped = 0
        # One client for every achievement call in this sync, same reasoning
        # as the interactive sync path (api/library.py) — a fresh client per
        # game paid a TCP/TLS handshake ~300 times. AsyncClient() itself is
        # a plain constructor (no coroutine needed); only aclose() is async,
        # so it's opened/closed manually here instead of `async with`, which
        # would need this whole loop to be one coroutine. Pacing is the
        # steam_web bucket's job, inside fetch_achievements.
        steam_client = httpx.AsyncClient(timeout=15)
        try:
            for i, sg in enumerate(games_for_achievements):
                game = upsert_game(db, sg)
                ach = run_async(fetch_achievements(
                    target_steam_id, sg["appid"], client=steam_client, stats=call_stats,
                ))
                if ach is not None:
                    ach_fetched += 1
                else:
                    ach_skipped += 1
                run_async(upsert_user_game(db, user, game, sg, ach, steam_id=target_steam_id))

                # Commit every 10 games instead of once per game (upsert_game/
                # upsert_user_game only flush now) — bounds how long any one
                # transaction stays open during a sync that's mostly waiting on
                # Steam's API, without going back to a per-game round trip. The
                # same commit refreshes the claim so a sync killed by a restart
                # is recognised as abandoned soon after.
                if (i + 1) % 10 == 0:
                    sync_state.heartbeat(account, datetime.now(timezone.utc))
                    db.commit()
        finally:
            run_async(steam_client.aclose())

        account.last_sync_at = datetime.now(timezone.utc)
        sync_state.record_stop(account, call_stats.stopped, stop_message(call_stats.stopped))
        if call_stats.stopped is None:
            call_guard.finish_sync(get_settings().redis_url, "steam_web", ok=True)
        db.commit()
        log_sync_summary(
            target_steam_id, len(games_raw), ach_fetched, ach_skipped, call_stats,
            time.monotonic() - started,
        )
        result = {"synced": len(games_raw), "steam_id": target_steam_id}
        record_playtime_snapshot(db, user_id, platforms.STEAM)
        apply_auto_pause_after_sync(db, user_id)
        enrich_reviews_task.delay()
        enrich_steam_features_task.delay()  # Fetch Steam tags for library games
        embed_game_metadata_task.delay()  # Embed game metadata for semantic similarity
        return result
    except call_policy.CallBlocked as exc:
        # A cap or a rest, not a failure: retrying every minute would only be held back again.
        sync_state.set_steam_error(target_steam_id, stop_message(exc.reason), sync_state.outcome_for_stop(exc.reason))
        logger.warning("Steam sync held back (%s) for %s", exc.reason, target_steam_id)
        return {"error": "held_back", "reason": exc.reason}
    except Exception as exc:
        raise self.retry(exc=exc, countdown=60)
    finally:
        # Steam commits every 10 games, so even a failed or retried run can
        # leave new playtime behind; clear the cache whatever the outcome.
        if user_id is not None:
            bust_stats_cache(user_id)
        if own_sync:
            try:
                sync_state.clear_steam_started(target_steam_id)
            except Exception:
                logger.exception(
                    "Failed to release the sync claim after Celery sync for %s",
                    target_steam_id,
                )
        try:
            db.close()
        except Exception:
            pass


def kick_details_enrichment() -> None:
    """
    Start the IGDB and HowLongToBeat jobs now instead of at their next hourly
    run, so newly imported games get their details within minutes. A queue
    outage is logged and ignored; the hourly schedule still picks them up.
    """
    try:
        enrich_igdb_task.delay()
        enrich_hltb_task.delay()
    except Exception:  # noqa: BLE001
        logger.warning("Could not queue game details loading after a sync", exc_info=True)


@celery_app.task(name="tasks.sync_tasks.sync_xbox_library_task", bind=True, max_retries=2)
def sync_xbox_library_task(self, user_id: int = None):
    """
    Sync the linked Xbox library.

    Xbox is optional and unofficial, so every failure here is contained: the
    error is recorded on the Xbox account and the task returns. It must never
    retry into a loop or take Steam down with it.
    """
    from database import SessionLocal
    from models import PlatformAccount
    import platforms

    db = SessionLocal()
    account = None
    try:
        query = db.query(PlatformAccount).filter(PlatformAccount.platform == platforms.XBOX)
        if user_id is not None:
            query = query.filter(PlatformAccount.user_id == user_id)
        account = query.first()
        return run_xbox_sync(db, account)
    except Exception as exc:  # noqa: BLE001
        # Anything that escapes run_xbox_sync — a bug in this task, not in
        # Xbox. Record it anyway: a sync that vanishes without a trace is worse
        # than one that reports a fault, because the UI just says "never synced".
        from services import sync_state

        logger.exception("Xbox sync crashed before it could report a failure")
        if account is not None:
            try:
                account.sync_started_at = None
                sync_state.record_result(account, sync_state.ERROR, f"Xbox sync failed unexpectedly: {exc}")
                db.commit()
            except Exception:
                db.rollback()
        return {"error": "unexpected"}
    finally:
        try:
            db.close()
        except Exception:
            pass


def run_xbox_sync(db, account) -> dict:
    """
    The Xbox sync logic, separate from the Celery wrapper so tests can call it.

    A stop from the shared call rules (a cap, a rest, a slow-down) is not a
    rejected sign-in: its stored outcome is never sign_in_failed,
    so the daily sync keeps running. A run that stops part-way still imports
    every title it listed, and records only the titles it read in full so the
    next run carries on with the rest (specs/platform-call-safety.md).
    """
    from datetime import datetime, timezone

    from config import get_settings
    from services import call_guard, call_policy, fetch_log, sync_state, xbox, xbox_sync
    import platforms

    if account is None:
        return {"skipped": "no_xbox_account_linked"}
    # Plain value, read before any commit can fail and expire the row.
    account_user_id = account.user_id
    unreadable = sync_state.skip_if_token_unreadable(db, account)
    if unreadable:
        return unreadable
    if not account.oauth_token:
        return {"skipped": "xbox_account_has_no_token"}

    now = datetime.now(timezone.utc)
    if account.sync_started_at is not None and not sync_state.is_stale(account, now):
        return {"skipped": "sync_already_in_progress"}
    account.sync_started_at = now
    account.sync_queued_at = None
    db.commit()

    redis_url = get_settings().redis_url
    try:
        fetched_at = fetch_log.last_fetched(db, account_user_id, platforms.XBOX)
        snapshot, token, expires_at = run_async(xbox.fetch_library(account.oauth_token, fetched_at))
        # Microsoft rotates refresh tokens; keeping the stale one would make
        # the *next* sync fail for no visible reason.
        account.oauth_token = token
        account.oauth_expires_at = expires_at
        if snapshot.get("gamertag"):
            account.display_name = snapshot["gamertag"]
        db.commit()

        result = xbox_sync.import_library(db, account.user, snapshot["titles"])
        fetch_log.mark_fetched(db, account_user_id, platforms.XBOX, snapshot.get("fetched_ids", []))
        account.last_sync_at = datetime.now(timezone.utc)
        stopped = snapshot.get("stopped")
        if stopped:
            result["partial"] = stopped
            sync_state.record_result(account, sync_state.outcome_for_stop(stopped), xbox.stop_outcome(stopped)[1])
        else:
            sync_state.record_result(account, sync_state.OK)
            call_guard.finish_sync(redis_url, "xbox", ok=True)
        record_playtime_snapshot(db, account_user_id, platforms.XBOX)
        apply_auto_pause_after_sync(db, account_user_id)
        kick_details_enrichment()
        return result
    except xbox.XboxAuthExpired as exc:
        sync_state.record_result(account, sync_state.SIGN_IN_FAILED, str(exc))
        logger.warning("Xbox sync: authorisation expired for user %s", account_user_id)
        return {"error": "auth_expired"}
    except (call_policy.CallBlocked, call_guard.CallFailed) as exc:
        reason = exc.reason if isinstance(exc, call_policy.CallBlocked) else xbox.STOPPED_FAILED
        code, message = xbox.stop_outcome(reason)
        sync_state.record_result(account, sync_state.outcome_for_stop(reason), message)
        logger.warning("Xbox sync stopped (%s) for user %s", reason, account_user_id)
        return {"error": code}
    except Exception as exc:  # noqa: BLE001
        sync_state.record_result(account, sync_state.ERROR, f"Xbox sync failed: {exc}")
        logger.exception("Xbox sync failed for user %s", account_user_id)
        return {"error": "sync_failed"}
    finally:
        bust_stats_cache(account_user_id)
        account.sync_started_at = None
        db.commit()


def run_psn_sync(db, account) -> dict:
    """
    The actual PSN sync logic, kept separate from the Celery task wrapper so
    it can be called and tested directly — the `@celery_app.task` decorator
    becomes a MagicMock under the test stub in conftest.py, which makes the
    decorated function itself unreachable from a test.

    `account` is an already-resolved PlatformAccount row (or None, meaning no
    PSN account is linked for whoever the caller looked up).
    """
    from datetime import datetime, timezone

    import platforms
    from config import get_settings
    from services import call_guard, psn, psn_sync, sync_state

    if account is None:
        return {"skipped": "no_psn_account_linked"}
    unreadable = sync_state.skip_if_token_unreadable(db, account)
    if unreadable:
        return unreadable
    if not account.oauth_token:
        return {"skipped": "psn_account_has_no_token"}

    now = datetime.now(timezone.utc)
    if account.sync_started_at is not None and not sync_state.is_stale(account, now):
        return {"skipped": "sync_already_in_progress"}
    # Plain value, read before any commit can fail and expire the row.
    account_user_id = account.user_id
    account.sync_started_at = now
    account.sync_queued_at = None
    db.commit()

    try:
        snapshot = psn.fetch_library(account.oauth_token)
        trophy_level = snapshot.get("trophy_level")
        if trophy_level is not None:
            result = psn_sync.import_library(db, account.user, snapshot["titles"], trophy_level=trophy_level)
        else:
            result = psn_sync.import_library(db, account.user, snapshot["titles"])
        account.last_sync_at = datetime.now(timezone.utc)
        sync_state.record_result(account, sync_state.OK)
        call_guard.finish_sync(get_settings().redis_url, "psn", ok=True)
        record_playtime_snapshot(db, account_user_id, platforms.PLAYSTATION)
        apply_auto_pause_after_sync(db, account_user_id)
        kick_details_enrichment()
        return result
    except psn.PSNAuthenticationError as exc:
        sync_state.record_result(account, sync_state.SIGN_IN_FAILED, str(exc))
        logger.warning("PSN sync: authorisation expired for user %s", account.user_id)
        return {"error": "auth_expired"}
    except (psn.PSNThrottled, psn.PSNBudgetStopped, psn.PSNUnavailable) as exc:
        # Not a rejected sign-in: the stored outcome is never sign_in_failed,
        # so the daily sync keeps running.
        stop_outcomes = {psn.PSNThrottled: sync_state.THROTTLED, psn.PSNBudgetStopped: sync_state.PAUSED,
                         psn.PSNUnavailable: sync_state.ERROR}
        sync_state.record_result(account, stop_outcomes[type(exc)], str(exc))
        logger.warning("PSN sync stopped (%s) for user %s", type(exc).__name__, account_user_id)
        stop_codes = {psn.PSNThrottled: "throttled", psn.PSNBudgetStopped: "budget_stopped",
                      psn.PSNUnavailable: "unavailable"}
        return {"error": stop_codes[type(exc)]}
    except Exception as exc:  # noqa: BLE001
        sync_state.record_result(account, sync_state.ERROR, f"PSN sync failed: {exc}")
        logger.exception("PSN sync failed for user %s", account.user_id)
        return {"error": "sync_failed"}
    finally:
        bust_stats_cache(account_user_id)
        account.sync_started_at = None
        db.commit()


@celery_app.task(name="tasks.sync_tasks.scheduled_platform_sync_task")
def scheduled_platform_sync_task(platform: str):
    """Once a day per platform: queue the Xbox or PlayStation sync when it is safe
    (specs/year-wrap-up-truthful-data.md). The sync itself is the one a press of Sync runs."""
    from datetime import datetime, timezone

    from config import get_settings
    from database import SessionLocal
    import platforms
    from services import scheduled_syncs

    tasks = {
        platforms.XBOX: sync_xbox_library_task.delay,
        platforms.PLAYSTATION: sync_psn_library_task.delay,
    }
    db = SessionLocal()
    try:
        return scheduled_syncs.run_scheduled(
            db, platform, datetime.now(timezone.utc), tasks, enabled=get_settings().daily_platform_sync
        )
    finally:
        db.close()


@celery_app.task(name="tasks.sync_tasks.sync_psn_library_task", bind=True, max_retries=2)
def sync_psn_library_task(self, user_id: int = None):
    """
    Sync the linked PlayStation library.

    Run by a press of Sync, and once a day by scheduled_platform_sync_task,
    which only queues it while the sign-in is valid and the request window has
    room: the npsso credential expires roughly every 10 days with no silent
    renewal, so an expired one is skipped there instead of accumulating
    stale-token errors, and the single PSN account has little rate-limit
    headroom to spend.

    PSNAWP is synchronous, unlike xbox-webapi — no run_async needed here.
    """
    from database import SessionLocal
    from models import PlatformAccount
    from services import sync_state
    import platforms

    db = SessionLocal()
    account = None
    try:
        query = db.query(PlatformAccount).filter(PlatformAccount.platform == platforms.PLAYSTATION)
        if user_id is not None:
            query = query.filter(PlatformAccount.user_id == user_id)
        account = query.first()
        return run_psn_sync(db, account)
    except Exception as exc:  # noqa: BLE001
        logger.exception("PSN sync crashed before it could report a failure")
        if account is not None:
            try:
                account.sync_started_at = None
                sync_state.record_result(account, sync_state.ERROR, f"PSN sync failed unexpectedly: {exc}")
                db.commit()
            except Exception:
                db.rollback()
        return {"error": "unexpected"}
    finally:
        try:
            db.close()
        except Exception:
            pass


def run_switch_sync(db, account) -> dict:
    """
    The actual Nintendo Switch sync logic, kept separate from the Celery task
    wrapper so it can be called and tested directly — the same split
    run_psn_sync uses, for the same reason.

    `account` is an already-resolved PlatformAccount row (or None, meaning no
    Switch account is linked for whoever the caller looked up). A zero-device
    result is a real, distinct outcome — pairing was never completed — not
    folded into the generic sync_failed branch.
    """
    from datetime import datetime, timezone

    import platforms
    from config import get_settings
    from services import call_guard, nintendo, nintendo_sync, sync_state

    if account is None:
        return {"skipped": "no_switch_account_linked"}
    unreadable = sync_state.skip_if_token_unreadable(db, account)
    if unreadable:
        return unreadable
    if not account.oauth_token:
        return {"skipped": "switch_account_has_no_token"}

    now = datetime.now(timezone.utc)
    if account.sync_started_at is not None and not sync_state.is_stale(account, now):
        return {"skipped": "sync_already_in_progress"}
    # Plain value, read before any commit can fail and expire the row.
    account_user_id = account.user_id
    account.sync_started_at = now
    account.sync_queued_at = None
    db.commit()

    try:
        snapshot = nintendo.fetch_library(account.oauth_token, account.platform_user_id)
        if snapshot["device_count"] == 0:
            call_guard.finish_sync(get_settings().redis_url, "nintendo", ok=True)  # Nintendo answered fine
            sync_state.record_result(
                account, sync_state.ERROR,
                "No paired Nintendo Switch console found. Pair your console to "
                "this Nintendo Account first, using the official Nintendo "
                "Switch Parental Controls app, then sync again.",
            )
            return {"error": "no_paired_device"}
        result = nintendo_sync.import_library(db, account.user, snapshot["titles"])
        account.last_sync_at = datetime.now(timezone.utc)
        sync_state.record_result(account, sync_state.OK)
        call_guard.finish_sync(get_settings().redis_url, "nintendo", ok=True)
        record_playtime_snapshot(db, account_user_id, platforms.SWITCH)
        apply_auto_pause_after_sync(db, account_user_id)
        kick_details_enrichment()
        return result
    except nintendo.NintendoAuthenticationError as exc:
        sync_state.record_result(account, sync_state.SIGN_IN_FAILED, str(exc))
        logger.warning("Switch sync: authorisation expired for user %s", account.user_id)
        return {"error": "auth_expired"}
    except nintendo.NintendoRequestRejectedError as exc:
        sync_state.record_result(account, sync_state.ERROR, str(exc))
        logger.warning("Switch sync: Nintendo refused the request for user %s", account.user_id)
        return {"error": "request_rejected"}
    except Exception as exc:  # noqa: BLE001
        sync_state.record_result(account, sync_state.ERROR, f"Switch sync failed: {exc}")
        logger.exception("Switch sync failed for user %s", account.user_id)
        return {"error": "sync_failed"}
    finally:
        bust_stats_cache(account_user_id)
        account.sync_started_at = None
        db.commit()


@celery_app.task(name="tasks.sync_tasks.sync_switch_library_task", bind=True, max_retries=2)
def sync_switch_library_task(self, user_id: int = None):
    """
    Sync the linked Nintendo Switch library.

    Deliberately absent from celery_app.py's beat_schedule, mirroring PSN's
    own exclusion — Nintendo's session_token is comparatively long-lived, but
    its real-world lifetime has not been measured against a live account yet
    (see specs/nintendo-switch-sync.md's open questions), so committing to an
    unattended schedule now would risk the same "routinely finds nothing to
    do" failure PSN's own docstring warns against, on an unmeasured premise.

    services/nintendo.py is synchronous, like psn.py and unlike xbox-webapi —
    no run_async needed here.
    """
    from database import SessionLocal
    from models import PlatformAccount
    from services import sync_state
    import platforms

    db = SessionLocal()
    account = None
    try:
        query = db.query(PlatformAccount).filter(PlatformAccount.platform == platforms.SWITCH)
        if user_id is not None:
            query = query.filter(PlatformAccount.user_id == user_id)
        account = query.first()
        return run_switch_sync(db, account)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Switch sync crashed before it could report a failure")
        if account is not None:
            try:
                account.sync_started_at = None
                sync_state.record_result(account, sync_state.ERROR, f"Switch sync failed unexpectedly: {exc}")
                db.commit()
            except Exception:
                db.rollback()
        return {"error": "unexpected"}
    finally:
        try:
            db.close()
        except Exception:
            pass


# enrich_game makes ~2 igdb_query calls per Steam-appid game
# (find_igdb_id_by_steam + fetch_igdb_game) and 1 per non-Steam game
# (search_igdb_candidates) — against the "igdb" rate bucket's 3.5 req/s
# (services/rate_limiter.py, ~12,600 req/hour budget, shared with on-demand
# enrichment and the weekly catalog ingest), a 50-game batch uses well
# under 1% of the hourly budget. At this hourly cadence, a large unenriched
# backlog (a fresh install, or a big batch of newly-ingested catalog rows)
# took days to clear instead of well under an hour. Raised conservatively,
# not to the ceiling — 500 games/run still leaves the large majority of the
# budget for everything else sharing this bucket.
IGDB_ENRICH_BATCH = 500  # games per run


def _record_lookup_failure(db, game, source: str, exc: BaseException, name: str) -> None:
    """Count a failed lookup. Never raises: a game the failure itself removed
    (a merge that was rolled back half-way) must not stop the rest of the batch."""
    from services import enrichment_state

    try:
        if enrichment_state.record_failure(db, game, source, exc) == "gave_up":
            logger.warning("%s enrichment gave up on %r after repeated failures", source.upper(), name)
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("Could not record the failed %s lookup for %r", source, name)


def _lookup_due(model, source: str):
    """SQL filter: the lookup is not waiting out a back-off."""
    from datetime import datetime, timezone

    from sqlalchemy import or_

    column = getattr(model, f"{source}_next_attempt_at")
    return or_(column.is_(None), column <= datetime.now(timezone.utc).replace(tzinfo=None))


def enrich_pending_games(db, batch_size: int = IGDB_ENRICH_BATCH) -> dict:
    """
    Match the next batch of unenriched games to IGDB.

    Library games go first. The catalog arrives from IGDB already enriched, so
    anything still waiting is a game someone owns — and an owned game with no
    genres is invisible to the recommender and is exactly what the catalog
    cleanup used to delete.

    Kept separate from the Celery task so it can be called and tested directly.
    """
    from sqlalchemy import select

    from models import Game, UserGame
    from api.igdb import enrich_game
    from services.rate_limiter import RateLimitTimeout

    # Every game awaiting enrichment, not only the Steam ones. The old filter
    # meant an Xbox title could never be enriched at all.
    owned = select(UserGame.game_id).distinct().scalar_subquery()
    # Games waiting out a back-off are left alone, and games that never failed
    # go first, so a few that keep failing cannot hold back the rest.
    games = (
        db.query(Game)
        .filter(Game.igdb_enriched_at.is_(None), _lookup_due(Game, "igdb"))
        .order_by(Game.id.in_(owned).desc(), Game.igdb_attempts, Game.id)
        .limit(batch_size)
        .all()
    )

    enriched = 0
    failed = 0
    processed = 0
    for game in games:
        name = game.name
        try:
            if run_async(enrich_game(game, db)):
                enriched += 1
            processed += 1
        except RateLimitTimeout:
            # Budget exhausted, not just this game — every remaining game
            # would fail identically. Stop cleanly; the next scheduled run
            # picks up where this one left off.
            logger.info("IGDB enrichment stopping early — rate limit budget exhausted (%d/%d processed)",
                        processed, len(games))
            break
        except Exception as exc:
            # A failed flush poisons the session. Without this rollback every
            # remaining game raises PendingRollbackError, and one bad row costs
            # the whole run — which is how 181 library games sat unenriched
            # while this task ran every hour.
            db.rollback()
            failed += 1
            processed += 1
            logger.exception("IGDB enrichment failed for %r", name)
            # Counted, backed off and finally given up on, instead of being
            # picked again on the very next run.
            _record_lookup_failure(db, game, "igdb", exc, name)

    return {"processed": processed, "enriched": enriched, "failed": failed}


@celery_app.task(name="tasks.sync_tasks.enrich_igdb_task", bind=True, max_retries=3)
@call_policy.in_metadata_run
def enrich_igdb_task(self, batch_size: int = IGDB_ENRICH_BATCH):
    """Enrich unenriched games with IGDB metadata."""
    from database import SessionLocal

    db = SessionLocal()
    try:
        return enrich_pending_games(db, batch_size)
    finally:
        db.close()


#: How long a confidently-matched game's IGDB data is trusted before it's
#: worth asking again — genres, ratings, and descriptions do occasionally
#: get corrected or expanded upstream, but rarely enough that checking
#: more often would just spend rate-limit budget re-confirming data that
#: hasn't changed. Same "assume stale after 90 days" precedent as
#: EVAL_GATE_PREVIOUS_MAX_AGE_DAYS (recommender/hybrid.py).
IGDB_METADATA_STALENESS_DAYS = 90


def refresh_stale_igdb_metadata(db, batch_size: int = IGDB_ENRICH_BATCH) -> dict:
    """
    Re-fetch IGDB data for games that were confidently matched a while ago.

    enrich_pending_games only ever asks IGDB about a game once —
    igdb_enriched_at gates it out of every future run the moment it's
    set, even for a confident match. IGDB's own entries get edited and
    expanded over time, and nothing else here ever asks again, so a
    game's stored metadata can drift arbitrarily far out of date.
    recheck_unmatched_task already covers "found nothing"; this is the
    "found something, might be outdated by now" case it deliberately
    leaves out — oldest-checked-first, owned games before catalog-only
    ones.

    Kept separate from the Celery task so it can be called and tested
    directly, same as enrich_pending_games.
    """
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import select

    from models import Game, UserGame
    from api.igdb import enrich_game
    from services.rate_limiter import RateLimitTimeout

    cutoff = datetime.now(timezone.utc) - timedelta(days=IGDB_METADATA_STALENESS_DAYS)
    owned = select(UserGame.game_id).distinct().scalar_subquery()
    games = (
        db.query(Game)
        .filter(
            Game.igdb_enriched_at.isnot(None),
            Game.igdb_enriched_at < cutoff,
            # Not .notin_(["none", None]) — SQL's NOT IN treats a NULL in
            # the list as "unknown" for every row, silently matching
            # nothing at all. isnot(None) and != "none" separately avoid it.
            Game.igdb_match_method.isnot(None),
            Game.igdb_match_method != "none",
        )
        .order_by(Game.id.in_(owned).desc(), Game.igdb_enriched_at.asc())
        .limit(batch_size)
        .all()
    )

    refreshed = 0
    failed = 0
    processed = 0
    for game in games:
        name = game.name
        try:
            if run_async(enrich_game(game, db)):
                refreshed += 1
            processed += 1
        except RateLimitTimeout:
            # Budget exhausted, not just this game — see enrich_pending_games.
            logger.info(
                "IGDB metadata refresh stopping early — rate limit budget exhausted (%d/%d processed)",
                processed, len(games),
            )
            break
        except Exception:
            db.rollback()
            failed += 1
            processed += 1
            logger.exception("IGDB metadata refresh failed for %r", name)

    return {"processed": processed, "refreshed": refreshed, "failed": failed}


@celery_app.task(name="tasks.sync_tasks.refresh_stale_igdb_metadata_task", bind=True, max_retries=2)
@call_policy.in_metadata_run
def refresh_stale_igdb_metadata_task(self, batch_size: int = IGDB_ENRICH_BATCH):
    """Re-fetch IGDB data for games whose confident match is older than
    IGDB_METADATA_STALENESS_DAYS."""
    from database import SessionLocal

    db = SessionLocal()
    try:
        return refresh_stale_igdb_metadata(db, batch_size)
    finally:
        db.close()


IMAGE_VALIDATION_BATCH = 200  # games per run
IMAGE_VALIDATION_CONCURRENCY = 8  # concurrent image fetches within one run — a CDN, not a documented per-app rate limit like IGDB/Steam/HLTB, so this is local concurrency, not a services.rate_limiter bucket


async def validate_pending_artwork(db, batch_size: int = IMAGE_VALIDATION_BATCH) -> dict:
    """
    Pixel-check the next batch of unvalidated igdb_artwork_url values.
    A corrupted or badly composed pick (see services/image_validation.py
    — IGDB's own artworks field can hold a genuine, valid, 200-OK image
    that's nonetheless entirely solid black, or real content crammed into
    a small corner of an otherwise-blank frame) is no longer
    just nulled out — igdb_artwork_candidates (services/igdb_match.py's
    resolution-floor-filtered runner-ups) gives this a real next option to
    try first. Falling straight to None used to fall through to
    header_image/the placeholder, both worse than a real, if second-choice,
    landscape image.

    Converges over the catalog like every sibling hourly enrichment task —
    igdb_artwork_validated_at means an already-checked URL is never
    re-fetched on a later run. Kept separate from the Celery task so it can
    be called and tested directly.
    """
    from datetime import datetime, timezone

    from models import Game
    from services.image_validation import is_likely_unusable_artwork

    games = (
        db.query(Game)
        .filter(Game.igdb_artwork_url.isnot(None), Game.igdb_artwork_validated_at.is_(None))
        .limit(batch_size)
        .all()
    )
    if not games:
        return {"processed": 0, "blanked": 0, "promoted": 0}

    semaphore = asyncio.Semaphore(IMAGE_VALIDATION_CONCURRENCY)

    async def _check(game):
        async with semaphore:
            return game, await is_likely_unusable_artwork(game.igdb_artwork_url)

    results = await asyncio.gather(*[_check(g) for g in games])

    now = datetime.now(timezone.utc)
    blanked = 0
    promoted = 0
    for game, is_unusable in results:
        if is_unusable:
            logger.info(
                "Unusable igdb_artwork_url for game_id=%s name=%r url=%r — trying fallback candidates",
                game.id, game.name, game.igdb_artwork_url,
            )
            # Sequential, off the shared semaphore: a game with multiple bad
            # candidates in its pool is rare enough that this doesn't need
            # its own concurrency, and keeps the promotion logic simple.
            remaining = list(game.igdb_artwork_candidates or [])
            promoted_candidate = None
            while remaining:
                candidate = remaining.pop(0)
                if not await is_likely_unusable_artwork(candidate["url"]):
                    promoted_candidate = candidate
                    break
                logger.info(
                    "Fallback candidate also unusable for game_id=%s url=%r", game.id, candidate["url"],
                )
            if promoted_candidate:
                game.igdb_artwork_url = promoted_candidate["url"]
                game.igdb_artwork_width = promoted_candidate["width"]
                game.igdb_artwork_height = promoted_candidate["height"]
                game.igdb_artwork_candidates = remaining or None
                promoted += 1
            else:
                game.igdb_artwork_url = None
                game.igdb_artwork_width = None
                game.igdb_artwork_height = None
                game.igdb_artwork_candidates = None
                blanked += 1
        game.igdb_artwork_validated_at = now
    db.commit()

    return {"processed": len(games), "blanked": blanked, "promoted": promoted}


@celery_app.task(name="tasks.sync_tasks.validate_artwork_task", bind=True, max_retries=2)
def validate_artwork_task(self, batch_size: int = IMAGE_VALIDATION_BATCH):
    """Pixel-check unvalidated igdb_artwork_url values, promoting a fallback
    candidate when the current pick is corrupted/blank, nulling out only
    once its candidate pool is exhausted."""
    from database import SessionLocal

    db = SessionLocal()
    try:
        return run_async(validate_pending_artwork(db, batch_size))
    finally:
        db.close()


REVIEWS_PER_GAME_TARGET = 25
REVIEW_ENRICH_BATCH = 12  # games per run to avoid Steam rate limits
STEAM_FEATURES_BATCH = 50  # games per run for Steam tags/features


def games_needing_steam_features(db, limit: int) -> list:
    """
    Up to `limit` games missing steam_tags, review_sentiment_score, or
    popularity_score — prioritized library games first, then catalog.

    All three are computed by enrich_game_features in one pass, but
    filtering on steam_tags alone (the original query) meant a game that
    already had tags fetched once was never selected again, even though
    review_sentiment_score/popularity_score can genuinely still be missing
    (e.g. enrich_reviews_task ingests a game's real reviews well after this
    task first tagged it) — 10,115/10,290 games had steam_tags set but no
    review_sentiment_score at all, including library games with real
    ingested reviews sitting unused.

    The sentiment/popularity clauses require the specific input
    enrich_game_features actually needs to be present, not just the output
    to be missing — otherwise a game with no IGDB rating and no ingested
    reviews (sentiment stays None) or no IGDB rating count (popularity
    stays None) would be re-selected every single run forever, the same
    "spins in place instead of progressing" bug already fixed once this
    session for review coverage (see reviews_exhausted_at) — this avoids
    reintroducing it for a different field.
    """
    from models import Game, GameReview, UserGame
    from sqlalchemy import and_, exists, or_

    has_real_reviews = exists().where(GameReview.steam_appid == Game.steam_appid)
    needs_sentiment = and_(
        Game.review_sentiment_score.is_(None),
        Game.steam_appid.isnot(None),
        or_(Game.igdb_rating.isnot(None), has_real_reviews),
    )
    needs_popularity = and_(
        Game.popularity_score.is_(None),
        Game.igdb_rating_count.isnot(None),
        # Same guard as needs_sentiment above, for the same reason:
        # enrich_game_features never touches popularity_score for a game
        # with no steam_appid (it returns early before reaching that
        # branch) — without this, such a game would satisfy this clause
        # forever and keep re-winning the query's limit, crowding out
        # catalog games that could actually make progress. Confirmed
        # live: 9,814 of 9,959 untagged catalog games have no steam_appid
        # but do have an igdb_rating_count, so this isn't a corner case.
        Game.steam_appid.isnot(None),
    )
    needs_enrichment = or_(Game.steam_tags.is_(None), needs_sentiment, needs_popularity)

    # Prioritize library games (games the user owns/played) — no
    # steam_appid filter here: a console-only entry (Xbox/PlayStation)
    # still goes through enrich_game_features' name-resolution fallback,
    # so e.g. Elden Ring played on PS5 gets tagged too, not just
    # Steam-linked titles.
    library_games = (
        db.query(Game)
        .join(UserGame, UserGame.game_id == Game.id)
        .filter(needs_enrichment)
        .distinct()
        .limit(limit)
        .all()
    )

    # If library is fully enriched, expand to catalog games — excluding
    # ids already picked up above, or this tier can re-select the same
    # library game instead of reaching a genuinely new one (confirmed by
    # a test: with one library game and one catalog game both needing
    # enrichment, the catalog query matched the library game a second
    # time — nothing here excluded already-owned games — and the real
    # catalog game was never reached).
    #
    # No `steam_appid.isnot(None)` filter here — that filter would exclude
    # exactly the games that need enrich_game_features' name-
    # resolution fallback (the library tier deliberately has no such
    # filter for the same reason). Of 9,993 catalog games, only 34 had a
    # steam_appid at all; this filter meant the other 9,959 — the entire
    # point of a catalog tag backfill — were structurally unreachable by
    # this task, forever, regardless of how many times it ran.
    if len(library_games) < limit:
        seen_ids = {g.id for g in library_games}
        catalog_games = (
            db.query(Game)
            .filter(
                needs_enrichment,
                Game.igdb_enriched_at.isnot(None),  # Only IGDB-enriched games
                Game.id.notin_(seen_ids) if seen_ids else True,
            )
            .limit(limit - len(library_games))
            .all()
        )
        return library_games + catalog_games
    return library_games


@celery_app.task(name="tasks.sync_tasks.enrich_steam_features_task", bind=True, max_retries=3)
@call_policy.in_metadata_run
def enrich_steam_features_task(self):
    """
    Enrich games with Steam tags, popularity score, and review sentiment.
    Prioritizes library games, then expands to catalog games. Rate limiting
    to SteamSpy/Steam's storefront search lives inside enrich_game_features
    itself (services.rate_limiter), shared across every process — this loop
    doesn't need its own, only a place to stop once the budget runs out.
    """
    from database import SessionLocal
    from services.game_features import enrich_game_features
    from services.rate_limiter import RateLimitTimeout

    db = SessionLocal()
    try:
        games_to_enrich = games_needing_steam_features(db, STEAM_FEATURES_BATCH)

        enriched_count = 0
        for game in games_to_enrich:
            try:
                # Rate limiting to SteamSpy/Steam's storefront search lives
                # inside enrich_game_features itself (services.rate_limiter)
                # — every caller gets it automatically, not just this loop.
                enrich_game_features(game, db)
                enriched_count += 1
            except RateLimitTimeout:
                logger.info("Steam features enrichment stopping early — rate limit budget exhausted "
                            "(%d/%d processed)", enriched_count, len(games_to_enrich))
                break
            except Exception as e:
                logger.warning("Failed to enrich features for %s (appid %s): %s", game.name, game.steam_appid, e)
                db.rollback()

        return {"enriched": enriched_count, "processed": len(games_to_enrich)}
    except Exception as exc:
        raise self.retry(exc=exc, countdown=300)  # Retry after 5 minutes
    finally:
        db.close()


EMBED_METADATA_BATCH = 50


def games_needing_embeddings(db, limit: int) -> dict:
    """
    Up to `limit` games never yet attempted for a metadata_embedding,
    prioritized library games first, then recently recommended games,
    then general catalog.

    Filters on `metadata_embedded_at IS NULL` — an "attempt made" marker
    enrich_game_embedding now sets even when embedding fails (insufficient
    metadata), not `metadata_embedding IS NULL` (the actual embedding
    itself, which genuinely stays unset on failure). Filtering on the
    embedding column instead would match a game with permanently
    insufficient metadata forever, re-selecting the exact same
    unresolvable games every run instead of ever reaching new ones —
    the same "spins in place" class already fixed for Steam tags
    (steam_tags = [] on a failed lookup) and reviews (reviews_exhausted_at).

    Returns a dict of tier name -> list, not a flat list — the caller
    needs each tier's count for its own return-value stats, and building
    that from a flat list after the fact would need the same tier
    boundaries recomputed anyway.

    The catalog tier is the other thing new here: this task's own
    docstring has claimed a "then catalog" priority since it was written,
    but nothing ever queried past library+recommended — a catalog game
    with no library/recommendation link never got a persisted embedding
    at all, unless/until it was recommended to a user first (an
    unbounded delay, not just an hourly one). Excludes ids already
    picked up by the earlier tiers the same way games_needing_steam_
    features' catalog tier does, for the same reason: an unfiltered
    query can re-select the same library/recommended game instead of
    reaching a genuinely new catalog one.
    """
    from models import Game, UserGame, Recommendation

    library_games = (
        db.query(Game)
        .join(UserGame, UserGame.game_id == Game.id)
        .filter(Game.metadata_embedded_at.is_(None))
        .distinct()
        .limit(limit)
        .all()
    )

    rec_games = []
    if len(library_games) < limit:
        seen_ids = {g.id for g in library_games}
        rec_games = (
            db.query(Game)
            .join(Recommendation, Recommendation.game_id == Game.id)
            .filter(
                Game.metadata_embedded_at.is_(None),
                Game.id.notin_(seen_ids) if seen_ids else True,
            )
            .distinct()
            .limit(limit - len(library_games))
            .all()
        )

    catalog_games = []
    already_selected = len(library_games) + len(rec_games)
    if already_selected < limit:
        seen_ids = {g.id for g in library_games + rec_games}
        catalog_games = (
            db.query(Game)
            .filter(
                Game.metadata_embedded_at.is_(None),
                Game.igdb_enriched_at.isnot(None),
                Game.id.notin_(seen_ids) if seen_ids else True,
            )
            .limit(limit - already_selected)
            .all()
        )

    return {"library": library_games, "recommended": rec_games, "catalog": catalog_games}


@celery_app.task(name="tasks.sync_tasks.embed_game_metadata_task", bind=True, max_retries=3)
def embed_game_metadata_task(self):
    """
    Embed game metadata for semantic similarity matching.
    Prioritizes library games, then recommended games, then catalog.
    Skips games with insufficient data (<3 words of metadata).
    """
    from database import SessionLocal
    from services.game_embeddings import enrich_game_embedding

    db = SessionLocal()
    try:
        tiers = games_needing_embeddings(db, EMBED_METADATA_BATCH)
        games_to_embed = tiers["library"] + tiers["recommended"] + tiers["catalog"]

        success_count = 0
        insufficient_data_count = 0

        for game in games_to_embed:
            if enrich_game_embedding(game, db):
                success_count += 1
            else:
                insufficient_data_count += 1
                logger.info(
                    "Game '%s' (appid %s) has insufficient metadata for embedding (needs genres/themes/tags)",
                    game.name,
                    game.steam_appid,
                )

        return {
            "embedded": success_count,
            "insufficient_data": insufficient_data_count,
            "library": len(tiers["library"]),
            "recommended": len(tiers["recommended"]),
            "catalog": len(tiers["catalog"]),
        }
    except Exception as exc:
        raise self.retry(exc=exc, countdown=300)  # Retry after 5 minutes
    finally:
        db.close()


def games_needing_reviews(db, limit: int) -> list:
    """
    Up to `limit` games with fewer than REVIEWS_PER_GAME_TARGET saved
    reviews, prioritized library games first, then recently recommended
    games, then general catalog — same reasoning and pattern as
    embed_game_metadata_task. At REVIEW_ENRICH_BATCH=12/hour, an
    undifferentiated ~10k-game catalog order meant a game could sit
    unreached for weeks even after being recommended to the user (confirmed
    live: a title recommended and asked about had zero reviews weeks after
    being added to the catalog) — the explanation LLM had no real review
    data for it to ground on, purely because review coverage hadn't
    reached it yet, nothing else.
    """
    from models import Game, GameReview, UserGame, Recommendation
    from sqlalchemy import func

    subq = (
        db.query(GameReview.steam_appid, func.count(GameReview.id).label("cnt"))
        .group_by(GameReview.steam_appid)
        .subquery()
    )

    def needs_reviews(query):
        return query.outerjoin(subq, Game.steam_appid == subq.c.steam_appid).filter(
            Game.steam_appid.isnot(None),
            Game.reviews_exhausted_at.is_(None),
            (subq.c.cnt.is_(None)) | (subq.c.cnt < REVIEWS_PER_GAME_TARGET),
        )

    # Priority 1: library games (owned/played)
    games = (
        needs_reviews(db.query(Game).join(UserGame, UserGame.game_id == Game.id))
        .distinct()
        .limit(limit)
        .all()
    )

    # Priority 2: recently recommended games
    if len(games) < limit:
        seen_ids = {g.id for g in games}
        rec_games = (
            needs_reviews(db.query(Game).join(Recommendation, Recommendation.game_id == Game.id))
            .filter(~Game.id.in_(seen_ids) if seen_ids else True)
            .distinct()
            .limit(limit - len(games))
            .all()
        )
        games += rec_games

    # Priority 3: general catalog, filling whatever's left of the batch
    if len(games) < limit:
        seen_ids = {g.id for g in games}
        catalog_games = (
            needs_reviews(db.query(Game))
            .filter(~Game.id.in_(seen_ids) if seen_ids else True)
            .limit(limit - len(games))
            .all()
        )
        games += catalog_games

    return games


#: A Steam reviews call that fails this many games in a row means the endpoint
#: itself is down or changed; stop the batch rather than keep asking.
REVIEW_FAILURE_STREAK_LIMIT = 3


def run_review_enrichment(db) -> dict:
    """
    One batch of review enrichment (the body of enrich_reviews_task, split out
    so it can be tested without Celery).

    A game is only marked reviews_exhausted_at after a *successful* Steam
    reply with fewer reviews than the target. A failed call (SteamReviewsError)
    or a rate limit leaves the game unmarked so a later run tries it again.
    """
    from datetime import datetime, timezone
    from services.steam_reviews import fetch_reviews, SteamReviewsError
    from services.rate_limiter import RateLimitTimeout
    from api.dataset import _save_reviews

    games = games_needing_reviews(db, REVIEW_ENRICH_BATCH)
    enriched = 0
    failure_streak = 0
    any_success = False
    for game in games:
        try:
            reviews = run_async(fetch_reviews(game.steam_appid, num=REVIEWS_PER_GAME_TARGET))
            failure_streak = 0
            any_success = True
            if reviews:
                saved = _save_reviews(db, game.steam_appid, game.name, reviews, "expanded", game)
                enriched += saved
            # Fewer than requested means Steam genuinely has no more to
            # give, not that this game just hasn't been reached enough
            # times yet — without marking that, this game (and every
            # other one like it) gets re-selected by every future run
            # forever, since its count can never reach the target.
            if len(reviews) < REVIEWS_PER_GAME_TARGET:
                game.reviews_exhausted_at = datetime.now(timezone.utc)
                db.commit()
        except RateLimitTimeout:
            # Budget exhausted, not just this game — steam_store is
            # shared with storesearch/SteamSpy lookups too, so every
            # remaining game here would wait on the same drained bucket.
            logger.info("Review enrichment stopping early — rate limit budget exhausted")
            break
        except SteamReviewsError as exc:
            # A failed call is not "no reviews": leave the game unmarked.
            failure_streak += 1
            logger.warning("Review enrichment: Steam call failed for appid %s: %s", game.steam_appid, exc)
            # Stop only if nothing has worked yet this batch (endpoint down).
            # After a success, a few persistently failing games must not
            # starve the games queued behind them.
            if failure_streak >= REVIEW_FAILURE_STREAK_LIMIT and not any_success:
                logger.warning("Review enrichment stopping early — %d Steam failures in a row", failure_streak)
                break
        except Exception:
            logger.exception("Review enrichment failed for appid %s", game.steam_appid)
            db.rollback()
    if enriched > 0:
        import threading
        from api.dataset import _embed_reviews_bg
        threading.Thread(target=_embed_reviews_bg, daemon=True).start()
    return {"enriched_games": len(games), "new_reviews": enriched}


@celery_app.task(name="tasks.sync_tasks.enrich_reviews_task", bind=True, max_retries=3)
@call_policy.in_metadata_run
def enrich_reviews_task(self):
    """
    Fetch top 25 Steam reviews for games that have none or fewer than 25.
    Covers both library and discover (catalog) games. New reviews are saved and
    queued for embedding so RAG can use them in recommendation explanations.
    See games_needing_reviews for the prioritization this draws its batch from.
    """
    from database import SessionLocal

    db = SessionLocal()
    try:
        return run_review_enrichment(db)
    except Exception as exc:
        raise self.retry(exc=exc, countdown=120)
    finally:
        db.close()


#: Both this task and recheck_unmatched_task's HLTB phase draw from the
#: identical rate-limited howlongtobeat.com bucket — running "at the same
#: time" doesn't enrich any faster (the bucket still only yields ~0.5
#: req/s combined), it just makes both progress bars crawl and makes it
#: look like two things are happening when really one is queued behind
#: the other — e.g. the hourly Beat schedule firing this while a
#: manually-triggered recheck is still mid-run. Whichever acquires this
#: lock first keeps it until its own HLTB work is done; the other skips
#: its HLTB phase for this run rather than contending for the same tokens.
HLTB_BUCKET_LOCK_KEY = "hltb_bucket_active"
HLTB_BUCKET_LOCK_TTL = 3600

#: Guards recheck_unmatched_task against itself — a second run queued while
#: one is still in progress (a double-click, two browser tabs, anything
#: without a network delay between them) shares this task's single Redis
#: progress key with the first — e.g. two runs a second apart: the second
#: loses the race for HLTB_BUCKET_LOCK_KEY and finishes in ~2s doing
#: nothing, but without this its cleanup would delete the shared progress
#: key the FIRST run is still actively updating — the UI would read that
#: as "nothing is running" and show the stale pre-run counts, even though
#: the first run keeps working correctly in the background the whole time.
RECHECK_UNMATCHED_LOCK_KEY = "recheck_unmatched_active"
RECHECK_UNMATCHED_LOCK_TTL = 3600


def enrich_pending_hltb_games(db, batch_size: int = 100, cancelled=lambda: False, progress=lambda done: None) -> dict:
    """
    Look up the next batch of games on HowLongToBeat.

    Library games go first, then games that never failed before games that did,
    and a game waiting out a back-off is left alone: a few games whose lookup
    keeps raising used to fill the batch on every run and hold back every game
    behind them. A raised error is counted and backed off (see
    services/enrichment_state.py); waiting on the rate limiter is not an error.

    Kept separate from the Celery task so it can be called and tested directly.
    """
    from sqlalchemy import select

    from models import Game, UserGame
    from api.hltb import enrich_game_hltb
    from services.rate_limiter import RateLimitTimeout

    owned = select(UserGame.game_id).distinct().scalar_subquery()
    games = (
        db.query(Game)
        .filter(Game.hltb_enriched_at.is_(None), _lookup_due(Game, "hltb"))
        .order_by(Game.id.in_(owned).desc(), Game.hltb_attempts, Game.id)
        .limit(batch_size)
        .all()
    )
    processed = 0
    failed = 0
    for game in games:
        if cancelled():
            logger.info("HLTB enrichment cancelled by user (%d/%d processed)", processed, len(games))
            break
        name = game.name
        try:
            run_async(enrich_game_hltb(game, db))
            processed += 1
            progress(processed)
        except RateLimitTimeout:
            logger.info("HLTB enrichment stopping early — rate limit budget exhausted (%d/%d processed)",
                        processed, len(games))
            break
        except Exception as exc:
            db.rollback()
            processed += 1
            failed += 1
            logger.exception("HLTB enrichment failed for %r", name)
            _record_lookup_failure(db, game, "hltb", exc, name)
    return {"processed": processed, "failed": failed}


@celery_app.task(name="tasks.sync_tasks.enrich_hltb_task", bind=True, max_retries=3)
@call_policy.in_metadata_run
def enrich_hltb_task(self, batch_size: int = 100):
    """
    Enrich unenriched games with HowLongToBeat times. Default batch: 100 games.

    Rate limiting to howlongtobeat.com lives in the shared limiter
    (services.rate_limiter), enforced at the hltb bucket — shared across
    every process, not just this task's own pacing.
    Updates progress in Redis for real-time UI tracking. Cancellable via
    the "hltb_enrichment_cancel" Redis flag (see /api/dataset/cancel-hltb-enrichment).
    """
    from database import SessionLocal
    from models import Game
    from celery import current_app

    db = SessionLocal()
    redis_client = current_app.backend.client
    progress_key = "hltb_enrichment_progress"
    cancel_key = "hltb_enrichment_cancel"

    if not redis_client.set(HLTB_BUCKET_LOCK_KEY, "hltb_enrichment_task", nx=True, ex=HLTB_BUCKET_LOCK_TTL):
        holder = redis_client.get(HLTB_BUCKET_LOCK_KEY)
        logger.info("HLTB enrichment skipped this run — bucket already in use by %r", holder)
        db.close()
        return {"status": "skipped", "reason": "hltb_bucket_busy"}

    redis_client.delete(cancel_key)  # clear any stale flag left by a previous cancelled run
    try:
        # Get total unenriched count
        total_unenriched = db.query(Game).filter(Game.hltb_enriched_at.is_(None)).count()

        # Store initial progress
        redis_client.setex(
            progress_key,
            3600,  # Expire after 1 hour
            f"{0}:{total_unenriched}:{self.request.id}"
        )

        result = enrich_pending_hltb_games(
            db,
            batch_size,
            cancelled=lambda: bool(redis_client.get(cancel_key)),
            progress=lambda done: redis_client.setex(
                progress_key, 3600, f"{done}:{total_unenriched}:{self.request.id}"
            ),
        )

        # Clear progress on completion
        redis_client.delete(progress_key)
        return {"enriched": result["processed"], "total_remaining": total_unenriched - result["processed"]}
    finally:
        redis_client.delete(HLTB_BUCKET_LOCK_KEY)
        redis_client.delete(cancel_key)
        db.close()


RECHECK_BATCH = 100


@celery_app.task(name="tasks.sync_tasks.recheck_unmatched_task", bind=True, max_retries=2)
@call_policy.in_metadata_run
def recheck_unmatched_task(self, batch_size: int = RECHECK_BATCH):
    """
    Re-attempts enrichment for games already checked once that came up with
    nothing — no IGDB match, no HowLongToBeat data, or (for a game IGDB
    knows about but has no steam_appid for) no Steam listing found. Their
    "checked" markers are reset to null and they're run back through the
    exact same enrichment calls a never-checked game gets, including the
    shared rate limiter — this task's only job is picking which rows are
    worth asking again, not reimplementing how to ask.

    Manually triggered, not on the Beat schedule: a matching-quality fix or
    an upstream library update (e.g. a scraper adapting to a site change —
    exactly what prompted this task to exist) only helps games that get
    asked again. Without it, "checked, found nothing" is permanent no
    matter how much better the underlying lookup gets later.

    Deliberately scoped to "found nothing", not "found something, maybe
    wrong" — re-verifying an existing fuzzy IGDB match against a possibly
    better candidate now is a different, riskier operation (it can change
    data a user might already be looking at) and isn't covered here.

    Cancellable via the "recheck_unmatched_cancel" Redis flag (see
    /api/dataset/cancel-recheck-unmatched), checked once per game across
    all three phases. The HLTB phase specifically defers to
    enrich_hltb_task if that's already running (see HLTB_BUCKET_LOCK_KEY) —
    they draw from the identical rate-limited bucket, so running both at
    once wouldn't finish either one faster.

    Guarded against a second run of itself (see RECHECK_UNMATCHED_LOCK_KEY)
    — skips immediately, without touching the shared progress key, if
    another run is already in progress.
    """
    from datetime import datetime, timezone
    from database import SessionLocal
    from models import Game
    from api.igdb import enrich_game, igdb_query
    from api.hltb import enrich_game_hltb
    from services.igdb_catalog import _extract_steam_appid
    from services.rate_limiter import RateLimitTimeout
    from celery import current_app

    db = SessionLocal()
    redis_client = current_app.backend.client
    progress_key = "recheck_unmatched_progress"
    cancel_key = "recheck_unmatched_cancel"

    if not redis_client.set(RECHECK_UNMATCHED_LOCK_KEY, self.request.id, nx=True, ex=RECHECK_UNMATCHED_LOCK_TTL):
        holder = redis_client.get(RECHECK_UNMATCHED_LOCK_KEY)
        logger.info("Recheck unmatched skipped this run — already in progress (holder=%r)", holder)
        db.close()
        return {"status": "skipped", "reason": "recheck_already_running"}

    redis_client.delete(cancel_key)  # clear any stale flag left by a previous cancelled run

    try:
        igdb_candidates = (
            db.query(Game)
            .filter(
                Game.igdb_enriched_at.isnot(None), Game.igdb_match_method.in_(["none", None]),
                # A game given up on after errors is not "found nothing": it
                # waits for someone to retry it (next-game data enrichment retry).
                Game.igdb_last_error.is_(None),
            )
            .limit(batch_size)
            .all()
        )
        hltb_candidates = (
            db.query(Game)
            .filter(
                Game.hltb_enriched_at.isnot(None),
                Game.hltb_main.is_(None), Game.hltb_extra.is_(None), Game.hltb_completionist.is_(None),
                Game.hltb_last_error.is_(None),
            )
            .limit(batch_size)
            .all()
        )
        appid_candidates = (
            db.query(Game)
            .filter(
                Game.steam_appid.is_(None),
                Game.igdb_id.isnot(None),
                Game.steam_appid_checked_at.isnot(None),
            )
            .limit(batch_size)
            .all()
        )

        total = len(igdb_candidates) + len(hltb_candidates) + len(appid_candidates)
        done = 0
        rematched = 0

        def _progress():
            redis_client.setex(progress_key, 3600, f"{done}:{total}:{self.request.id}")
        _progress()

        cancelled = False

        for game in igdb_candidates:
            if redis_client.get(cancel_key):
                logger.info("Recheck cancelled by user during IGDB phase (%d/%d processed)", done, total)
                cancelled = True
                break
            game.igdb_enriched_at = None
            game.igdb_match_method = None
            game.igdb_match_confidence = None
            db.commit()
            try:
                if run_async(enrich_game(game, db)):
                    rematched += 1
            except RateLimitTimeout:
                logger.info("Recheck stopping early on IGDB — rate limit budget exhausted")
                break
            except Exception:
                db.rollback()
            done += 1
            _progress()

        hltb_skipped = False
        if cancelled:
            pass
        elif redis_client.set(HLTB_BUCKET_LOCK_KEY, f"recheck_unmatched_task:{self.request.id}", nx=True, ex=HLTB_BUCKET_LOCK_TTL):
            try:
                for game in hltb_candidates:
                    if redis_client.get(cancel_key):
                        logger.info("Recheck cancelled by user during HLTB phase (%d/%d processed)", done, total)
                        cancelled = True
                        break
                    game.hltb_enriched_at = None
                    game.hltb_main = None
                    game.hltb_extra = None
                    game.hltb_completionist = None
                    db.commit()
                    try:
                        if run_async(enrich_game_hltb(game, db)):
                            rematched += 1
                    except RateLimitTimeout:
                        logger.info("Recheck stopping early on HLTB — rate limit budget exhausted")
                        break
                    except Exception:
                        db.rollback()
                    done += 1
                    _progress()
            finally:
                redis_client.delete(HLTB_BUCKET_LOCK_KEY)
        else:
            # The routine hourly job already owns the shared HLTB bucket —
            # skip this phase entirely rather than contend for the same
            # tokens; still counted as "done" so the progress bar reaches
            # 100% instead of stalling on games that were never attempted.
            holder = redis_client.get(HLTB_BUCKET_LOCK_KEY)
            logger.info("Recheck: HLTB phase skipped this run — bucket already in use by %r", holder)
            hltb_skipped = True
            done += len(hltb_candidates)
            _progress()

        if not cancelled:
            for game in appid_candidates:
                if redis_client.get(cancel_key):
                    logger.info("Recheck cancelled by user during Steam appid phase (%d/%d processed)", done, total)
                    cancelled = True
                    break
                game.steam_appid_checked_at = None
                db.commit()
                try:
                    query = (
                        "fields external_games.uid,external_games.external_game_source; "
                        f"where id = {game.igdb_id};"
                    )
                    results = run_async(igdb_query("games", query))
                    steam_appid = _extract_steam_appid(results[0]) if results else None
                    if steam_appid:
                        game.steam_appid = steam_appid
                        rematched += 1
                    game.steam_appid_checked_at = datetime.now(timezone.utc)
                    db.commit()
                except RateLimitTimeout:
                    logger.info("Recheck stopping early on Steam appid backfill — rate limit budget exhausted")
                    break
                except Exception:
                    db.rollback()
                done += 1
                _progress()

        redis_client.delete(progress_key)
        return {
            "checked": done, "total": total, "rematched": rematched,
            "cancelled": cancelled, "hltb_skipped": hltb_skipped,
        }
    finally:
        redis_client.delete(RECHECK_UNMATCHED_LOCK_KEY)
        redis_client.delete(cancel_key)
        db.close()


@celery_app.task(name="tasks.sync_tasks.retrain_models_task", bind=True, max_retries=2)
def retrain_models_task(self, trigger: str = "cron"):
    """Retrain ALS and content-based models. `trigger` defaults to "cron"
    since the weekly beat schedule calls this with no args — the
    feedback/interaction-threshold trigger passes trigger="feedback_signal"
    explicitly, recorded on each RankerEvalRun row (see hybrid.py)."""
    from database import SessionLocal
    from recommender.hybrid import retrain_models

    db = SessionLocal()
    try:
        retrain_models(db, trigger=trigger)
        return {"status": "retrained"}
    except Exception as exc:
        raise self.retry(exc=exc, countdown=300)
    finally:
        db.close()


@celery_app.task(name="tasks.sync_tasks.ingest_catalog_task", bind=True, max_retries=2)
@call_policy.in_metadata_run
def ingest_catalog_task(self, limit: int = None):
    """Ingest discover catalog from IGDB (top games by rating). Idempotent; triggers model retrain after."""
    from database import SessionLocal
    from services.igdb_catalog import ingest_catalog
    from recommender.hybrid import retrain_models

    db = SessionLocal()
    try:
        count = run_async(ingest_catalog(db, limit=limit))
        retrain_models(db, trigger="catalog_ingest")
        enrich_hltb_task.delay()
        enrich_reviews_task.delay()
        return {"status": "ok", "ingested": count}
    except call_policy.HeldBack as held:
        # A cap or a rest lasts longer than a retry in five minutes would wait.
        logger.info("%s stopped: IGDB held back (%s)", "ingest_catalog_task", held.reason)
        return {"status": "held_back", "reason": held.reason}
    except Exception as exc:
        raise self.retry(exc=exc, countdown=300)
    finally:
        db.close()


@celery_app.task(name="tasks.sync_tasks.ingest_new_releases_task", bind=True, max_retries=2)
@call_policy.in_metadata_run
def ingest_new_releases_task(self):
    """
    Ingest recently released games IGDB has follows/hypes signal for,
    bypassing the rating_count floor the weekly catalog ingest relies on —
    see services.igdb_catalog.ingest_new_releases.

    retrain_models is mandatory here, unlike the enrichment tasks below:
    _generate_ranked_recommendations resolves candidates through the last
    trained content model (recommend_content(..., include_only_ids=...)) —
    a game absent from that model is silently DROPPED from scoring, not
    scored low. Without this, a freshly-ingested new release would be
    invisible to the very scoring pass meant to surface it, until the next
    weekly retrain caught up days later.

    Deliberately does NOT chain enrich_hltb_task/enrich_reviews_task the way
    ingest_catalog_task does — both already run hourly and will reach these
    games naturally. Forcing them early on a launch-day title (no submitted
    HLTB times yet, few Steam reviews yet) risks prematurely setting
    hltb_listed_no_data/reviews_exhausted_at — sticky "permanently absent"
    markers whose whole purpose is distinguishing "checked, genuinely
    nothing there" from "not checked yet". Also skips
    embed_game_metadata_task — also hourly already, and
    candidate_embedding_for computes an embedding on the fly when none is
    stored, so a missing one is a slower path, not an invisible one.
    """
    from database import SessionLocal
    from services.igdb_catalog import ingest_new_releases
    from recommender.hybrid import retrain_models

    db = SessionLocal()
    try:
        count = run_async(ingest_new_releases(db))
        retrain_models(db, trigger="new_releases_ingest")
        return {"status": "ok", "ingested": count}
    except call_policy.HeldBack as held:
        # A cap or a rest lasts longer than a retry in five minutes would wait.
        logger.info("%s stopped: IGDB held back (%s)", "ingest_new_releases_task", held.reason)
        return {"status": "held_back", "reason": held.reason}
    except Exception as exc:
        raise self.retry(exc=exc, countdown=300)
    finally:
        db.close()


@celery_app.task(name="tasks.sync_tasks.ingest_upcoming_releases_task", bind=True, max_retries=2)
@call_policy.in_metadata_run
def ingest_upcoming_releases_task(self):
    """
    Ingest not-yet-released games matching the Coming Soon lane's ingest
    window — see services.igdb_catalog.ingest_upcoming_releases. Mirrors
    ingest_new_releases_task exactly, including the same mandatory
    retrain (a freshly-ingested candidate is silently dropped from
    scoring, not scored low, until the content model is retrained) and the
    same reasoning for not chaining the hourly enrichment tasks.
    """
    from database import SessionLocal
    from services.igdb_catalog import ingest_upcoming_releases
    from recommender.hybrid import retrain_models

    db = SessionLocal()
    try:
        count = run_async(ingest_upcoming_releases(db))
        # RankerEvalRun.trigger is String(20) — "upcoming_releases_ingest"
        # (24 chars) overflowed it live; confirmed against Column(String(20))
        # in models.py, same limit "new_releases_ingest" (19 chars) already
        # sits right against.
        retrain_models(db, trigger="upcoming_ingest")
        return {"status": "ok", "ingested": count}
    except call_policy.HeldBack as held:
        # A cap or a rest lasts longer than a retry in five minutes would wait.
        logger.info("%s stopped: IGDB held back (%s)", "ingest_upcoming_releases_task", held.reason)
        return {"status": "held_back", "reason": held.reason}
    except Exception as exc:
        raise self.retry(exc=exc, countdown=300)
    finally:
        db.close()


@celery_app.task(name="tasks.sync_tasks.sync_gamepass_catalog_task", bind=True, max_retries=2)
def sync_gamepass_catalog_task(self):
    """
    Sync all three Game Pass catalogs (Console/PC/EA Play). Global, not
    per-user — catalog.gamepass.com is public and unauthenticated, unlike
    Xbox library sync. See services/gamepass_sync.py.
    """
    from database import SessionLocal
    from services.gamepass_sync import sync_all

    db = SessionLocal()
    try:
        return run_async(sync_all(db))
    except Exception as exc:
        raise self.retry(exc=exc, countdown=300)
    finally:
        db.close()


@celery_app.task(name="tasks.sync_tasks.refresh_recommendations_task", bind=True, max_retries=3)
def refresh_recommendations_task(self, steam_id: str):
    """Generate and save fresh recommendations for a user."""
    from database import SessionLocal
    from recommender.hybrid import generate_recommendations, save_recommendations
    from services import sync_state
    import platforms

    db = SessionLocal()
    try:
        account = sync_state.get_by_identity(db, platforms.STEAM, steam_id)
        if account is None:
            return {"error": "No account linked for that Steam id"}
        user = account.user
        recs = generate_recommendations(user, db)
        save_recommendations(user, db, recs)
        return {"status": "ok", "count": len(recs)}
    except Exception as exc:
        raise self.retry(exc=exc, countdown=60)
    finally:
        db.close()


def run_auto_resume_master_db(db, redis_client, settings) -> dict:
    """Enqueue Master DB ingestion when incomplete and IGDB call policy allows."""
    from services.igdb_catalog import (
        MASTER_DB_AUTO_RESUME_LOCK_KEY,
        should_auto_resume_master_db,
    )

    ok, reason = should_auto_resume_master_db(db, redis_client, settings)
    if not ok:
        return {"status": "skipped", "reason": reason}

    acquired = redis_client.set(MASTER_DB_AUTO_RESUME_LOCK_KEY, "1", nx=True, ex=120)
    if not acquired:
        return {"status": "skipped", "reason": "locked"}

    ingest_master_database_task.delay()
    return {"status": "queued"}


def run_ingest_master_database(db, redis_client) -> dict:
    """Core runner for Master DB ingestion using Redis DB 0 (shared with API)."""
    from services import call_policy
    from services.igdb_catalog import (
        MASTER_DB_HELD_BACK_TTL,
        MASTER_DB_PROGRESS_KEY,
        ingest_master_database,
    )

    if redis_client is None:
        logger.warning("ingest_master_database_task skipped: Redis DB 0 unavailable")
        return {"status": "skipped", "reason": "redis_unavailable"}

    try:
        count = run_async(ingest_master_database(db, redis_client))
        return {"status": "complete", "ingested": count}
    except call_policy.HeldBack as held:
        # A cap or rest lasts longer than a short Celery retry, so persist
        # held_back and let auto_resume_master_database_task retry safely.
        redis_client.setex(MASTER_DB_PROGRESS_KEY, MASTER_DB_HELD_BACK_TTL, "held_back")
        logger.info("%s stopped: IGDB held back (%s)", "ingest_master_database_task", held.reason)
        return {"status": "held_back", "reason": held.reason}


@celery_app.task(name="tasks.sync_tasks.ingest_master_database_task", bind=True, max_retries=2)
@call_policy.in_metadata_run
def ingest_master_database_task(self):
    """
    Ingest master game database from IGDB with quality filters.
    Fetches up to 10,000 games in batches of 500, with Redis DB 0 progress tracking.
    Resumable: can stop and restart without duplicates.
    """
    from config import get_settings
    from database import SessionLocal
    from services.igdb_catalog import MASTER_DB_HELD_BACK_TTL, MASTER_DB_PROGRESS_KEY
    from services.redis_client import safe_redis_from_url

    settings = get_settings()
    db = SessionLocal()
    redis_client = safe_redis_from_url(settings.redis_url)

    try:
        return run_ingest_master_database(db, redis_client)
    except call_policy.HeldBack as held:
        if redis_client is not None:
            redis_client.setex(MASTER_DB_PROGRESS_KEY, MASTER_DB_HELD_BACK_TTL, "held_back")
        logger.info("%s stopped: IGDB held back (%s)", "ingest_master_database_task", held.reason)
        return {"status": "held_back", "reason": held.reason}
    except Exception as exc:
        if redis_client is not None:
            redis_client.setex(MASTER_DB_PROGRESS_KEY, 3600, "failed")
        raise self.retry(exc=exc, countdown=300)
    finally:
        db.close()


@celery_app.task(name="tasks.sync_tasks.auto_resume_master_database_task")
def auto_resume_master_database_task():
    """Periodic safe auto-resume for incomplete Master DB ingestion."""
    from config import get_settings
    from database import SessionLocal
    from services.redis_client import safe_redis_from_url

    settings = get_settings()
    db = SessionLocal()
    redis_client = safe_redis_from_url(settings.redis_url)
    try:
        return run_auto_resume_master_db(db, redis_client, settings)
    finally:
        db.close()


@celery_app.task(name="tasks.sync_tasks.measure_recommendation_outcomes_task")
def measure_recommendation_outcomes_task():
    """Daily: record what users did with past recommendations (specs/enhanced-recommendations.md Phase 5)."""
    from database import SessionLocal
    from services.outcome_tracking import measure_outcomes

    db = SessionLocal()
    try:
        return measure_outcomes(db)
    finally:
        db.close()


@celery_app.task(name="tasks.sync_tasks.apply_auto_pause_daily_task")
def apply_auto_pause_daily_task():
    """Daily: apply opt-in auto-pause for users who enabled it (specs/active-status.md)."""
    from database import SessionLocal
    from services.activity import run_daily_auto_pause

    db = SessionLocal()
    try:
        return run_daily_auto_pause(db)
    finally:
        db.close()
