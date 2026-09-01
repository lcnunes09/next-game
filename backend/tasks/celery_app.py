from celery import Celery
from celery.schedules import crontab
from config import get_settings

settings = get_settings()

celery_app = Celery(
    "nextgame",
    broker=settings.redis_url,
    backend=settings.redis_url,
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
    "retrain-models-weekly": {
        "task": "tasks.sync_tasks.retrain_models_task",
        "schedule": crontab(hour=3, minute=0, day_of_week=0),
    },
    "sync-gamepass-catalog-weekly": {
        "task": "tasks.sync_tasks.sync_gamepass_catalog_task",
        "schedule": crontab(hour=5, minute=0, day_of_week=0),
    },
}
