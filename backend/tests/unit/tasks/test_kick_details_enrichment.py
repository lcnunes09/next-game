"""
After a non-Steam sync, new games wait for the hourly details jobs unless a
run is started right away. A queue outage must never turn a good sync into a
failed one.
"""
from types import SimpleNamespace

from tasks import sync_tasks

# The Celery decorator is a shared MagicMock under the test stub, so the two
# tasks are replaced with distinct fakes.


# Other tests reload tasks.sync_tasks; patch the globals this function really uses.
_globals = sync_tasks.kick_details_enrichment.__globals__


class TestKickDetailsEnrichment:
    def test_queues_both_details_jobs(self, monkeypatch):
        queued = []
        monkeypatch.setitem(_globals, "enrich_igdb_task", SimpleNamespace(delay=lambda: queued.append("igdb")))
        monkeypatch.setitem(_globals, "enrich_hltb_task", SimpleNamespace(delay=lambda: queued.append("hltb")))

        sync_tasks.kick_details_enrichment()

        assert queued == ["igdb", "hltb"]

    def test_a_queue_failure_is_swallowed(self, monkeypatch):
        def boom():
            raise ConnectionError("broker down")

        monkeypatch.setitem(_globals, "enrich_igdb_task", SimpleNamespace(delay=boom))
        monkeypatch.setitem(_globals, "enrich_hltb_task", SimpleNamespace(delay=boom))

        sync_tasks.kick_details_enrichment()
