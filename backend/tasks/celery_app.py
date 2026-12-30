from celery import Celery
from celery.schedules import crontab
from config import get_settings

settings = get_settings()

# A separate logical Redis DB from settings.redis_url (the app's own
# cache/rate-limiter DB, used by rate_limiter.py, catalog/discover/
# continue-playing caching, retrain_trigger, psn_rate_limit) — see
# config.py's celery_redis_url docstring for why.
celery_app = Celery(
    "nextgame",
    broker=settings.celery_redis_url,
    backend=settings.celery_redis_url,
    include=["tasks.sync_tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
)

# Everything else lands on the default "celery" queue, consumed by the
# existing `celery` worker service (docker-compose.yml, --concurrency=2) —
# unchanged. Latency-sensitive, single-account operations are routed onto
# a "sync" queue instead, consumed by its own small dedicated
# `celery-sync` worker service — a genuinely reserved slot, so a sync
# never queues behind a long-running scheduled batch job (catalog ingest,
# weekly retrain) that can occupy every worker slot for minutes at a time.
# ingest_master_database_task and recheck_unmatched_task are themselves
# long-running batch operations, so they stay on the default queue rather
# than blocking a real sync behind them the same way a scheduled job would.
CELERY_SYNC_QUEUE = "sync"
celery_app.conf.task_routes = {
    "tasks.sync_tasks.sync_library_task": {"queue": CELERY_SYNC_QUEUE},
    "tasks.sync_tasks.sync_xbox_library_task": {"queue": CELERY_SYNC_QUEUE},
    "tasks.sync_tasks.sync_psn_library_task": {"queue": CELERY_SYNC_QUEUE},
    "tasks.sync_tasks.sync_switch_library_task": {"queue": CELERY_SYNC_QUEUE},
    "tasks.sync_tasks.refresh_recommendations_task": {"queue": CELERY_SYNC_QUEUE},
}

#: Hour and minute (UTC) of the daily Xbox and PlayStation syncs. Both fall
#: after the quiet hours (services/unlock_backfill.py), and PlayStation runs
#: fifteen minutes after Xbox so the two never queue together.
DAILY_SYNC_TIMES_UTC = {"xbox": (7, 15), "playstation": (7, 30)}

# Scheduled tasks
celery_app.conf.beat_schedule = {
    "sync-library-daily": {
        "task": "tasks.sync_tasks.sync_library_task",
        "schedule": crontab(hour=6, minute=0),
        "args": [],
    },
    # Xbox and PlayStation, once a day after the quiet hours, so each platform is
    # checked daily and a play change can be placed on a day
    # (specs/year-wrap-up-truthful-data.md).
    "sync-xbox-daily": {
        "task": "tasks.sync_tasks.scheduled_platform_sync_task",
        "schedule": crontab(hour=DAILY_SYNC_TIMES_UTC["xbox"][0], minute=DAILY_SYNC_TIMES_UTC["xbox"][1]),
        "args": ["xbox"],
    },
    "sync-playstation-daily": {
        "task": "tasks.sync_tasks.scheduled_platform_sync_task",
        "schedule": crontab(hour=DAILY_SYNC_TIMES_UTC["playstation"][0], minute=DAILY_SYNC_TIMES_UTC["playstation"][1]),
        "args": ["playstation"],
    },
    # Monday, half an hour after the daily Steam sync, so the first snapshot of
    # each week holds fresh Steam figures (specs/playtime-snapshots.md).
    "record-playtime-snapshots-weekly": {
        "task": "tasks.sync_tasks.record_playtime_snapshots_task",
        "schedule": crontab(hour=6, minute=30, day_of_week=1),
    },
    # Does nothing unless `next-game data unlock-dates start` was run; then fetches a
    # few games per tick in the quiet hours (specs/playtime-snapshots.md, Phase 4).
    "unlock-date-backfill-tick": {
        "task": "tasks.sync_tasks.backfill_unlock_dates_task",
        "schedule": crontab(minute="*/10"),
    },
    "measure-recommendation-outcomes-daily": {
        "task": "tasks.sync_tasks.measure_recommendation_outcomes_task",
        "schedule": crontab(hour=7, minute=0),
    },
    # Daily opt-in auto-pause sweep so games crossing the configured stale
    # window transition even without a manual sync (specs/active-status.md).
    "apply-auto-pause-daily": {
        "task": "tasks.sync_tasks.apply_auto_pause_daily_task",
        "schedule": crontab(hour=8, minute=0),
    },
    "enrich-igdb-hourly": {
        "task": "tasks.sync_tasks.enrich_igdb_task",
        "schedule": crontab(minute=0),
    },
    # Previously only ran reactively (queued from inside a Steam sync), so a
    # library larger than one batch (50 games) only made progress on the
    # next sync — this makes it converge on its own, like IGDB above,
    # instead of depending on how often syncs happen to run.
    "enrich-steam-features-hourly": {
        "task": "tasks.sync_tasks.enrich_steam_features_task",
        "schedule": crontab(minute=45),
    },
    "enrich-hltb-hourly": {
        "task": "tasks.sync_tasks.enrich_hltb_task",
        "schedule": crontab(minute=30),
    },
    "enrich-reviews-hourly": {
        "task": "tasks.sync_tasks.enrich_reviews_task",
        "schedule": crontab(minute=15),
    },
    # Defined since the semantic-diversity-badge work but never scheduled —
    # metadata_embedding sat populated for ~3% of the catalog (whatever a
    # few manual runs covered) until this was added. Needed for real:
    # discover ranking now blends embedding similarity into content_score.
    "embed-game-metadata-hourly": {
        "task": "tasks.sync_tasks.embed_game_metadata_task",
        "schedule": crontab(minute=20),
    },
    "validate-artwork-hourly": {
        "task": "tasks.sync_tasks.validate_artwork_task",
        "schedule": crontab(minute=50),
    },
    "ingest-catalog-weekly": {
        "task": "tasks.sync_tasks.ingest_catalog_task",
        "schedule": crontab(hour=4, minute=0, day_of_week=0),
    },
    # Daily, not weekly like the catalog ingest above — "new" decays fast,
    # and the lane's own 30-day display window would otherwise sit mostly
    # stale between runs.
    "ingest-new-releases-daily": {
        "task": "tasks.sync_tasks.ingest_new_releases_task",
        "schedule": crontab(hour=4, minute=30),
    },
    # A different minute from the entry above so the two daily
    # ingest+retrain passes don't collide.
    "ingest-upcoming-releases-daily": {
        "task": "tasks.sync_tasks.ingest_upcoming_releases_task",
        "schedule": crontab(hour=4, minute=40),
    },
    # Resumes incomplete or rate-limit-paused Master Game Database runs safely
    # while IGDB call-policy headroom is healthy (specs/master-game-database.md).
    "auto-resume-master-database": {
        "task": "tasks.sync_tasks.auto_resume_master_database_task",
        "schedule": crontab(minute="10,40"),
    },
    "retrain-models-weekly": {
        "task": "tasks.sync_tasks.retrain_models_task",
        "schedule": crontab(hour=3, minute=0, day_of_week=0),
    },
    "sync-gamepass-catalog-weekly": {
        "task": "tasks.sync_tasks.sync_gamepass_catalog_task",
        "schedule": crontab(hour=5, minute=0, day_of_week=0),
    },
    # A different day/hour from the other weekly jobs above so this
    # doesn't compete with them for the same IGDB rate-limit budget.
    "refresh-stale-igdb-metadata-weekly": {
        "task": "tasks.sync_tasks.refresh_stale_igdb_metadata_task",
        "schedule": crontab(hour=3, minute=30, day_of_week=3),
    },
}
