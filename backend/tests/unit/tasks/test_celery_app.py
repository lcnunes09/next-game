"""
Tests for tasks/celery_app.py's queue routing.

A "sync my library" (or Xbox/PSN sync, or "Refresh recommendations") click
used to land on the same single default queue as every scheduled batch job
(catalog ingest, weekly retrain) — a long-running batch task already
occupying every worker slot could make a quick, user-triggered click wait
behind it. task_routes sends the small, latency-sensitive set of tasks to
their own "sync" queue instead, consumed by a dedicated celery-sync worker
(docker-compose.yml) — a real reserved slot, not just a hope the batch
queue happens to be free.
"""
from celery import Celery

from config import get_settings
from tasks.celery_app import celery_app, CELERY_SYNC_QUEUE


class TestBrokerUsesTheSeparateRedisDb:
    def test_broker_and_backend_use_celery_redis_url_not_redis_url(self):
        """Celery's broker/result-backend live on a separate logical Redis
        DB from the app's own cache/rate-limiter DB (redis_url) — a future
        cache eviction policy on that DB must never be able to touch an
        in-flight Celery task. celery_app.py is only ever imported once per
        test session (conftest's Celery stub), so this call_args reflects
        the real construction call, not a re-run."""
        settings = get_settings()
        assert settings.celery_redis_url != settings.redis_url
        kwargs = Celery.call_args.kwargs
        assert kwargs["broker"] == settings.celery_redis_url
        assert kwargs["backend"] == settings.celery_redis_url


class TestTaskRoutes:
    def test_interactive_tasks_route_to_the_sync_queue(self):
        for task_name in [
            "tasks.sync_tasks.sync_library_task",
            "tasks.sync_tasks.sync_xbox_library_task",
            "tasks.sync_tasks.sync_psn_library_task",
            "tasks.sync_tasks.refresh_recommendations_task",
        ]:
            assert celery_app.conf.task_routes[task_name] == {"queue": CELERY_SYNC_QUEUE}

    def test_batch_and_scheduled_tasks_are_not_routed_to_the_sync_queue(self):
        """These are the exact category the sync queue exists to protect a
        user's click FROM — a long-running catalog-wide job (or a batch
        operation, even if user-triggered) staying on the default queue is
        what keeps it from blocking the sync queue's own workers."""
        for task_name in [
            "tasks.sync_tasks.enrich_igdb_task",
            "tasks.sync_tasks.enrich_steam_features_task",
            "tasks.sync_tasks.embed_game_metadata_task",
            "tasks.sync_tasks.enrich_reviews_task",
            "tasks.sync_tasks.enrich_hltb_task",
            "tasks.sync_tasks.recheck_unmatched_task",
            "tasks.sync_tasks.retrain_models_task",
            "tasks.sync_tasks.ingest_catalog_task",
            "tasks.sync_tasks.ingest_new_releases_task",
            "tasks.sync_tasks.sync_gamepass_catalog_task",
            "tasks.sync_tasks.ingest_master_database_task",
        ]:
            assert task_name not in celery_app.conf.task_routes
