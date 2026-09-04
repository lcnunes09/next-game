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
# unchanged. These are latency-sensitive, single-account operations that
# would otherwise share a queue with a long-running scheduled batch job
# (catalog ingest, weekly retrain) that can occupy every worker slot for
# minutes at a time. Routed onto a "sync" queue instead, consumed by its
# own small dedicated `celery-sync` worker service — a genuinely reserved
# slot, not just a hope that the batch queue happens to be free.
#
# Confirmed live which of these are actually reachable via Celery today:
# - sync_xbox_library_task / sync_psn_library_task: real interactive
#   dispatch — api/platforms.py's link/sync endpoint calls
#   `_sync_task_for(platform).delay(user.id)` directly, so an Xbox/PSN
#   "sync" click genuinely queues behind whatever this worker is doing.
#   This is the case the queue split exists for.
# - sync_library_task: the interactive "Sync Steam" click (api/library.py's
#   POST /sync) does NOT go through Celery at all — it runs inline via
#   FastAPI's own BackgroundTasks (_sync_library_bg), so this routing entry
#   only affects sync-library-daily's once-a-day scheduled run (below).
#   Still worth isolating on its own terms — a scheduled full-library sync
#   shouldn't have to wait behind an unrelated catalog-wide batch job
#   either — just not the "protects a click" case the plan assumed.
# - refresh_recommendations_task: defined but not currently dispatched
#   anywhere (the "Refresh recommendations" endpoint also uses
#   BackgroundTasks, not this task) — routed here for when/if that changes;
#   costs nothing to include now.
# ingest_master_database_task and recheck_unmatched_task are also
# user-triggered but are themselves long-running batch operations (minutes,
# not seconds) — putting them on the fast queue would block a real sync
# behind them just as surely as a scheduled job would, so they stay on the
# default queue.
CELERY_SYNC_QUEUE = "sync"
celery_app.conf.task_routes = {
    "tasks.sync_tasks.sync_library_task": {"queue": CELERY_SYNC_QUEUE},
    "tasks.sync_tasks.sync_xbox_library_task": {"queue": CELERY_SYNC_QUEUE},
    "tasks.sync_tasks.sync_psn_library_task": {"queue": CELERY_SYNC_QUEUE},
    "tasks.sync_tasks.refresh_recommendations_task": {"queue": CELERY_SYNC_QUEUE},
}

# Scheduled tasks
celery_app.conf.beat_schedule = {
    "sync-library-daily": {
        "task": "tasks.sync_tasks.sync_library_task",
        "schedule": crontab(hour=6, minute=0),
        "args": [],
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
    "retrain-models-weekly": {
        "task": "tasks.sync_tasks.retrain_models_task",
        "schedule": crontab(hour=3, minute=0, day_of_week=0),
    },
    "sync-gamepass-catalog-weekly": {
        "task": "tasks.sync_tasks.sync_gamepass_catalog_task",
        "schedule": crontab(hour=5, minute=0, day_of_week=0),
    },
}
