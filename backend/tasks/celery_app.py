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
    "enrich-hltb-hourly": {
        "task": "tasks.sync_tasks.enrich_hltb_task",
        "schedule": crontab(minute=30),
    },
    "enrich-reviews-hourly": {
        "task": "tasks.sync_tasks.enrich_reviews_task",
        "schedule": crontab(minute=15),
    },
    "ingest-catalog-weekly": {
        "task": "tasks.sync_tasks.ingest_catalog_task",
        "schedule": crontab(hour=4, minute=0, day_of_week=0),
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
