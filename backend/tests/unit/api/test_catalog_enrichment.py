"""
Unit tests for the on-demand catalog enrichment endpoint.

POST /api/catalog/enrich/{game_id} fills in whatever of four independent
signals a game is still missing — Steam appid, IGDB genres/themes, HLTB
times, and community tags — each gated on its own null check so a game
that's only missing one of the four isn't re-fetched on the rest.
"""
import os

import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from main import app
from database import get_db
from services.rate_limiter import Lane, RateLimitTimeout

_API_KEY = os.environ.get("API_SECRET_KEY", "test-api-secret-key-for-nextgame-suite-32chars!!")
_AUTH = {
    "Authorization": f"Bearer {_API_KEY}",
    "X-NextGame-Platform": "steam",
    "X-NextGame-Platform-User-Id": "76561198000000001",
}
from models import Base, User, Game


# In-memory SQLite for testing
SQLALCHEMY_DATABASE_URL = "sqlite:///:memory:"
engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture
def db_session():
    """Create a fresh database for each test."""
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client(db_session):
    """Create a test client with dependency override."""
    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def test_user(db_session):
    user = User(display_name="Test User", avatar_url="https://example.com/avatar.jpg")
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def _make_game(db_session, **overrides):
    """
    A game with all four enrichment signals already present by default, so
    a test only has to null out the one signal it's actually exercising —
    otherwise every test would need to mock all four external calls just to
    keep the other three from firing.
    """
    defaults = dict(
        steam_appid=123456,
        igdb_id=999,
        name="Test Game",
        header_image="https://example.com/header.jpg",
        igdb_enriched_at=datetime.now(timezone.utc),
        hltb_main=10.5,
        hltb_extra=15.0,
        hltb_completionist=25.0,
        hltb_enriched_at=datetime.now(timezone.utc),
        steam_tags=["Souls-like"],
    )
    defaults.update(overrides)
    game = Game(**defaults)
    db_session.add(game)
    db_session.commit()
    db_session.refresh(game)
    return game


class TestSkipsWhateverIsAlreadyEnriched:
    @patch("api.igdb.igdb_query")
    @patch("api.igdb.enrich_game")
    @patch("api.hltb.enrich_game_hltb")
    @patch("services.game_features.enrich_game_features")
    def test_a_fully_enriched_game_triggers_no_external_calls(
        self, mock_tags, mock_hltb, mock_igdb_enrich, mock_igdb_query,
        client, test_user, db_session,
    ):
        game = _make_game(db_session)

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "already_enriched"
        assert data == {
            "status": "already_enriched",
            "game_id": game.id,
            "steam_appid_status": "skipped",
            "igdb_status": "skipped",
            "hltb_status": "skipped",
            "tags_status": "skipped",
            "steam_appid": game.steam_appid,
            "game": data["game"],  # asserted separately below
        }
        mock_igdb_query.assert_not_called()
        mock_igdb_enrich.assert_not_called()
        mock_hltb.assert_not_called()
        mock_tags.assert_not_called()

    def test_response_carries_the_updated_game(self, client, test_user, db_session):
        game = _make_game(db_session)

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        body = response.json()["game"]
        assert body["id"] == game.id
        assert body["steam_tags"] == ["Souls-like"]
        assert body["hltb_main"] == 10.5


class TestSteamAppidBackfill:
    @patch("api.igdb.igdb_query")
    def test_fetches_steam_appid_when_missing(self, mock_igdb_query, client, test_user, db_session):
        game = _make_game(db_session, steam_appid=None)
        mock_igdb_query.return_value = [
            {"id": 999, "external_games": [{"external_game_source": 1, "uid": "123456"}]}
        ]

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        data = response.json()
        assert data["steam_appid_status"] == "matched"
        assert data["steam_appid"] == 123456
        db_session.refresh(game)
        assert game.steam_appid == 123456

    @patch("api.igdb.igdb_query")
    def test_skipped_when_steam_appid_already_present(self, mock_igdb_query, client, test_user, db_session):
        game = _make_game(db_session)  # steam_appid already set

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        assert response.json()["steam_appid_status"] == "skipped"
        mock_igdb_query.assert_not_called()

    @patch("api.igdb.igdb_query")
    def test_stamps_steam_appid_checked_at_even_when_no_match_is_found(
        self, mock_igdb_query, client, test_user, db_session
    ):
        """
        A game IGDB has no Steam listing for (empty external_games result)
        never gets a steam_appid, however many times it's asked — without
        its own "checked" marker, this becomes the one enrichment step
        that retries forever (a real client-side loop once sent 2,000+
        IGDB requests for a single such game).
        """
        game = _make_game(db_session, steam_appid=None, steam_appid_checked_at=None)
        mock_igdb_query.return_value = [{"id": 999, "external_games": []}]

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        assert response.json()["steam_appid_status"] == "no_match"
        db_session.refresh(game)
        assert game.steam_appid is None
        assert game.steam_appid_checked_at is not None

    @patch("api.igdb.igdb_query")
    def test_does_not_retry_once_checked_even_though_steam_appid_is_still_missing(
        self, mock_igdb_query, client, test_user, db_session
    ):
        game = _make_game(
            db_session,
            steam_appid=None,
            steam_appid_checked_at=datetime.now(timezone.utc),
        )

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        assert response.json()["steam_appid_status"] == "skipped"
        mock_igdb_query.assert_not_called()

    @patch("api.igdb.igdb_query")
    def test_a_rate_limit_timeout_does_not_stamp_checked_at(
        self, mock_igdb_query, client, test_user, db_session
    ):
        """Never having gotten to try must not look the same as having tried
        and found nothing — that would permanently give up on a game that
        was merely rate-limited at the moment it was opened."""
        game = _make_game(db_session, steam_appid=None, steam_appid_checked_at=None)
        mock_igdb_query.side_effect = RateLimitTimeout("no budget")

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        assert response.json()["steam_appid_status"] == "rate_limited"
        db_session.refresh(game)
        assert game.steam_appid_checked_at is None


class TestIgdbEnrichment:
    @patch("api.igdb.enrich_game")
    def test_enriches_igdb_data_when_missing(self, mock_enrich, client, test_user, db_session):
        game = _make_game(db_session, igdb_enriched_at=None)

        async def fake(g, db, **kwargs):
            g.genres = ["Action"]
            g.igdb_enriched_at = datetime.now(timezone.utc)
            db.commit()
            return g
        mock_enrich.side_effect = fake

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        assert response.json()["igdb_status"] == "matched"
        mock_enrich.assert_called_once()
        _, kwargs = mock_enrich.call_args
        assert kwargs["lane"] is Lane.INTERACTIVE

    @patch("api.igdb.enrich_game")
    def test_reports_no_match_when_igdb_has_nothing(self, mock_enrich, client, test_user, db_session):
        """Opening a game can show no visible change with no explanation —
        the frontend needs this distinction (genuinely no IGDB match, not
        silently broken) to show a toast instead of doing nothing."""
        game = _make_game(db_session, igdb_enriched_at=None)

        async def fake(g, db, **kwargs):
            g.igdb_enriched_at = datetime.now(timezone.utc)
            db.commit()
            return None
        mock_enrich.side_effect = fake

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        assert response.json()["igdb_status"] == "no_match"

    @patch("api.igdb.enrich_game")
    def test_skipped_when_already_igdb_enriched(self, mock_enrich, client, test_user, db_session):
        game = _make_game(db_session)  # igdb_enriched_at already set

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        assert response.json()["igdb_status"] == "skipped"
        mock_enrich.assert_not_called()

    @patch("api.igdb.enrich_game")
    def test_re_checks_a_confidently_matched_game_once_its_data_is_stale(
        self, mock_enrich, client, test_user, db_session
    ):
        """A game opened right now shouldn't have to wait for the weekly
        refresh_stale_igdb_metadata_task (tasks/sync_tasks.py) — IGDB's own
        entry can be edited after the initial match, and a user looking at
        the game right now is exactly when it's worth checking again."""
        from datetime import timedelta
        from tasks.sync_tasks import IGDB_METADATA_STALENESS_DAYS

        stale_at = datetime.now(timezone.utc) - timedelta(days=IGDB_METADATA_STALENESS_DAYS + 1)
        game = _make_game(db_session, igdb_enriched_at=stale_at, igdb_match_method="steam_appid")

        async def fake(g, db, **kwargs):
            g.genres = ["Action", "Arcade"]
            g.igdb_enriched_at = datetime.now(timezone.utc)
            db.commit()
            return g
        mock_enrich.side_effect = fake

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        assert response.json()["igdb_status"] == "matched"
        mock_enrich.assert_called_once()

    @patch("api.igdb.enrich_game")
    def test_a_recently_matched_game_is_not_re_checked(self, mock_enrich, client, test_user, db_session):
        from datetime import timedelta
        from tasks.sync_tasks import IGDB_METADATA_STALENESS_DAYS

        recent_at = datetime.now(timezone.utc) - timedelta(days=IGDB_METADATA_STALENESS_DAYS - 1)
        game = _make_game(db_session, igdb_enriched_at=recent_at, igdb_match_method="steam_appid")

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        assert response.json()["igdb_status"] == "skipped"
        mock_enrich.assert_not_called()

    @patch("api.igdb.enrich_game")
    def test_a_stale_but_never_matched_game_is_left_to_recheck_unmatched_task(
        self, mock_enrich, client, test_user, db_session
    ):
        """method="none" is recheck_unmatched_task's own scope, not this
        endpoint's — see that task's docstring on why re-verifying an
        existing match is treated differently from filling in a miss."""
        from datetime import timedelta
        from tasks.sync_tasks import IGDB_METADATA_STALENESS_DAYS

        stale_at = datetime.now(timezone.utc) - timedelta(days=IGDB_METADATA_STALENESS_DAYS + 1)
        game = _make_game(db_session, igdb_enriched_at=stale_at, igdb_match_method="none")

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        assert response.json()["igdb_status"] == "skipped"
        mock_enrich.assert_not_called()


class TestHltbEnrichment:
    @patch("api.hltb.enrich_game_hltb")
    def test_enriches_hltb_when_missing(self, mock_enrich, client, test_user, db_session):
        game = _make_game(db_session, hltb_main=None, hltb_extra=None,
                           hltb_completionist=None, hltb_enriched_at=None)

        async def fake(g, db, **kwargs):
            g.hltb_main = 12.0
            g.hltb_enriched_at = datetime.now(timezone.utc)
            db.commit()
            return True
        mock_enrich.side_effect = fake

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        data = response.json()
        assert data["status"] == "enriched"
        assert data["hltb_status"] == "matched"
        mock_enrich.assert_called_once()
        _, kwargs = mock_enrich.call_args
        assert kwargs["lane"] is Lane.INTERACTIVE

    @patch("api.hltb.enrich_game_hltb")
    def test_reports_no_match_when_hltb_has_nothing(self, mock_enrich, client, test_user, db_session):
        """The other half of the same distinction: a visual "not found on
        HLTB" message needs to be distinguishable from "already had
        times" or "still pending"."""
        game = _make_game(db_session, hltb_main=None, hltb_extra=None,
                           hltb_completionist=None, hltb_enriched_at=None)

        async def fake(g, db, **kwargs):
            g.hltb_enriched_at = datetime.now(timezone.utc)
            db.commit()
            return False
        mock_enrich.side_effect = fake

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        assert response.json()["hltb_status"] == "no_match"

    @patch("api.hltb.enrich_game_hltb")
    def test_skipped_when_already_hltb_enriched(self, mock_enrich, client, test_user, db_session):
        game = _make_game(db_session)  # hltb_enriched_at already set

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        assert response.json()["hltb_status"] == "skipped"
        mock_enrich.assert_not_called()


class TestSteamTagsEnrichment:
    @patch("services.game_features.enrich_game_features")
    def test_enriches_tags_when_missing(self, mock_enrich, client, test_user, db_session):
        game = _make_game(db_session, steam_tags=None)

        def fake(g, db, **kwargs):
            g.steam_tags = ["Roguelike"]
            db.commit()
        mock_enrich.side_effect = fake

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        data = response.json()
        assert data["tags_status"] == "matched"
        assert data["game"]["steam_tags"] == ["Roguelike"]
        mock_enrich.assert_called_once()
        _, kwargs = mock_enrich.call_args
        assert kwargs["lane"] is Lane.INTERACTIVE

    @patch("services.game_features.enrich_game_features")
    def test_skipped_when_tags_already_present(self, mock_enrich, client, test_user, db_session):
        game = _make_game(db_session)  # steam_tags already set

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        assert response.json()["tags_status"] == "skipped"
        mock_enrich.assert_not_called()

    @patch("services.game_features.enrich_game_features")
    def test_a_failed_attempt_that_left_steam_tags_null_is_reported_as_no_match(
        self, mock_enrich, client, test_user, db_session
    ):
        """
        enrich_game_features stamps [] on a genuine "nothing found" outcome
        — steam_tags staying None means it raised or otherwise didn't run to
        completion, which must not be reported the same as a real success.
        """
        game = _make_game(db_session, steam_tags=None)
        mock_enrich.side_effect = lambda g, db, **kwargs: None  # leaves steam_tags as None

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        assert response.json()["tags_status"] == "no_match"

    @patch("services.game_features.enrich_game_features")
    def test_does_not_run_on_the_event_loop(self, mock_enrich, client, test_user, db_session):
        """enrich_game_features is sync/blocking — it must run via the
        threadpool, not directly inline on the request's event loop."""
        game = _make_game(db_session, steam_tags=None)
        seen_thread = {}

        def fake(g, db, **kwargs):
            import threading
            seen_thread["name"] = threading.current_thread().name
            g.steam_tags = []
            db.commit()
        mock_enrich.side_effect = fake

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        assert response.status_code == 200
        assert seen_thread["name"] != "MainThread"


class TestPartialFailureIsolation:
    @patch("api.igdb.igdb_query")
    @patch("api.igdb.enrich_game")
    @patch("api.hltb.enrich_game_hltb")
    def test_one_step_timing_out_does_not_abort_the_others(
        self, mock_hltb, mock_igdb_enrich, mock_igdb_query, client, test_user, db_session
    ):
        game = _make_game(db_session, steam_appid=None, igdb_enriched_at=None)
        mock_igdb_query.side_effect = RateLimitTimeout("no budget")

        async def fake_igdb_enrich(g, db, **kwargs):
            g.igdb_enriched_at = datetime.now(timezone.utc)
            db.commit()
            return g
        mock_igdb_enrich.side_effect = fake_igdb_enrich

        async def fake_hltb(g, db, **kwargs):
            g.hltb_enriched_at = datetime.now(timezone.utc)
            db.commit()
            return True
        mock_hltb.side_effect = fake_hltb

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        data = response.json()
        assert response.status_code == 200
        assert data["steam_appid_status"] == "rate_limited"  # timed out, not crashed
        # IGDB enrichment step still ran despite the appid backfill's timeout
        mock_igdb_enrich.assert_called_once()

    @patch("api.igdb.igdb_query")
    def test_an_unexpected_exception_does_not_break_the_response(
        self, mock_igdb_query, client, test_user, db_session
    ):
        game = _make_game(db_session, steam_appid=None)
        mock_igdb_query.side_effect = RuntimeError("boom")

        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        assert response.status_code == 200
        assert response.json()["steam_appid_status"] == "error"


class TestEnrichCooldown:
    """
    A second, independent line of defense on top of each step's own
    "already tried" marker (see steam_appid_checked_at above) — a cheap
    circuit breaker at the endpoint's front door that caps repeat calls for
    the same game regardless of which internal step's bookkeeping might be
    wrong, now or in some future change.
    """

    @patch("api.catalog.safe_redis_from_url")
    def test_a_second_call_within_the_cooldown_window_is_a_no_op(
        self, mock_redis_factory, client, test_user, db_session
    ):
        # A minimal fake matching just the redis-py `SET ... NX` contract:
        # first caller gets it, everyone else within the window doesn't.
        class FakeRedis:
            def __init__(self):
                self._keys = set()
            def set(self, key, value, nx=False, ex=None):
                if nx and key in self._keys:
                    return None
                self._keys.add(key)
                return True
        mock_redis_factory.return_value = FakeRedis()

        game = _make_game(db_session, steam_appid=None, steam_appid_checked_at=None)

        first = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)
        second = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        assert first.json()["status"] != "cooldown"
        body = second.json()
        assert (body["status"], body["game_id"]) == ("cooldown", game.id)
        # The open detail view needs the game as it is now, or it has nothing
        # to settle on while the cooldown runs.
        assert body["game"]["id"] == game.id

    @patch("api.catalog.safe_redis_from_url")
    def test_a_different_game_is_not_affected_by_another_games_cooldown(
        self, mock_redis_factory, client, test_user, db_session
    ):
        class FakeRedis:
            def __init__(self):
                self._keys = set()
            def set(self, key, value, nx=False, ex=None):
                if nx and key in self._keys:
                    return None
                self._keys.add(key)
                return True
        mock_redis_factory.return_value = FakeRedis()

        game_a = _make_game(db_session, steam_appid=None, igdb_id=999, steam_appid_checked_at=None)
        game_b = _make_game(db_session, steam_appid=None, igdb_id=998, steam_appid_checked_at=None)

        client.post(f"/api/catalog/enrich/{game_a.id}", headers=_AUTH)
        response = client.post(f"/api/catalog/enrich/{game_b.id}", headers=_AUTH)

        assert response.json()["status"] != "cooldown"

    def test_fails_open_when_redis_is_unreachable(self, client, test_user, db_session):
        """The real test environment's REDIS_URL is the invalid-redis
        sentinel — every other test in this file already exercises this
        path implicitly, but this makes the intent explicit."""
        game = _make_game(db_session)  # fully enriched — cooldown, if wrongly
        # active, would be indistinguishable from "already_enriched" here,
        # so assert the request completes normally either way.
        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)

        assert response.status_code == 200
        assert response.json()["status"] != "cooldown"


def test_enrich_nonexistent_game(client, test_user):
    response = client.post("/api/catalog/enrich/99999", headers=_AUTH)

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "not_found"
    assert data["game_id"] == 99999


def test_enrich_requires_authentication(client, test_user, db_session):
    game = _make_game(db_session)
    response = client.post(f"/api/catalog/enrich/{game.id}")

    assert response.status_code == 401


class TestRecheckHltb:
    """
    POST /api/catalog/recheck-hltb/{game_id} — the manual escape hatch for
    a game already marked hltb_enriched_at but showing no times, since that
    state can mean either "genuinely nothing on HLTB" or "a past search
    failure got recorded as a genuine miss" (see fetch_hltb_times's
    docstring). Unlike POST /enrich, this always calls through regardless
    of hltb_enriched_at already being set.
    """

    @patch("api.hltb.enrich_game_hltb")
    def test_forces_a_fresh_lookup_even_though_already_checked(
        self, mock_enrich, client, test_user, db_session
    ):
        game = _make_game(
            db_session, hltb_main=None, hltb_extra=None, hltb_completionist=None
        )  # hltb_enriched_at already set — the exact "not found" state

        async def fake(g, db, **kwargs):
            g.hltb_main = 12.0
            g.hltb_enriched_at = datetime.now(timezone.utc)
            db.commit()
            return True
        mock_enrich.side_effect = fake

        response = client.post(f"/api/catalog/recheck-hltb/{game.id}", headers=_AUTH)

        data = response.json()
        assert data["status"] == "matched"
        assert data["game"]["hltb_main"] == 12.0
        mock_enrich.assert_called_once()
        _, kwargs = mock_enrich.call_args
        assert kwargs["lane"] is Lane.INTERACTIVE

    @patch("api.hltb.enrich_game_hltb")
    def test_reports_no_match_when_still_genuinely_nothing(
        self, mock_enrich, client, test_user, db_session
    ):
        game = _make_game(
            db_session, hltb_main=None, hltb_extra=None, hltb_completionist=None
        )

        async def fake(g, db, **kwargs):
            g.hltb_enriched_at = datetime.now(timezone.utc)
            db.commit()
            return False
        mock_enrich.side_effect = fake

        response = client.post(f"/api/catalog/recheck-hltb/{game.id}", headers=_AUTH)

        assert response.json()["status"] == "no_match"

    @patch("api.hltb.enrich_game_hltb")
    def test_reports_listed_no_data_when_hltb_has_the_game_but_no_hours(
        self, mock_enrich, client, test_user, db_session
    ):
        """
        A game can be listed on HLTB (a confident title match) but have no
        submitted completion times — reporting that identically to
        "no_match" would tell the user Recheck found nothing, when HLTB
        actually has the game.
        """
        game = _make_game(
            db_session, hltb_main=None, hltb_extra=None, hltb_completionist=None
        )

        async def fake(g, db, **kwargs):
            g.hltb_enriched_at = datetime.now(timezone.utc)
            g.hltb_listed_no_data = True
            db.commit()
            return False
        mock_enrich.side_effect = fake

        response = client.post(f"/api/catalog/recheck-hltb/{game.id}", headers=_AUTH)

        assert response.json()["status"] == "listed_no_data"

    @patch("api.hltb.enrich_game_hltb")
    def test_a_rate_limit_timeout_is_reported_not_raised(
        self, mock_enrich, client, test_user, db_session
    ):
        game = _make_game(db_session)
        mock_enrich.side_effect = RateLimitTimeout("no budget")

        response = client.post(f"/api/catalog/recheck-hltb/{game.id}", headers=_AUTH)

        assert response.status_code == 200
        assert response.json()["status"] == "rate_limited"

    def test_recheck_nonexistent_game(self, client, test_user):
        response = client.post("/api/catalog/recheck-hltb/99999", headers=_AUTH)

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "not_found"
        assert data["game_id"] == 99999

    def test_recheck_requires_authentication(self, client, test_user, db_session):
        game = _make_game(db_session)
        response = client.post(f"/api/catalog/recheck-hltb/{game.id}")

        assert response.status_code == 401


class TestRecheckIgdb:
    """
    POST /api/catalog/recheck-igdb/{game_id} — the manual escape hatch for
    a game matched to the *wrong* IGDB entry, since recheck_unmatched_task
    deliberately never re-verifies an existing match (a riskier operation
    than filling in a missing one — see that task's own docstring). Unlike
    POST /enrich, this always calls through regardless of igdb_enriched_at
    already being set.
    """

    @patch("api.igdb.enrich_game")
    def test_forces_a_fresh_match_even_though_already_checked(
        self, mock_enrich, client, test_user, db_session
    ):
        game = _make_game(db_session)  # igdb_enriched_at already set by default

        async def fake(g, db, **kwargs):
            g.igdb_rating = 89.78
            g.igdb_enriched_at = datetime.now(timezone.utc)
            db.commit()
            return g
        mock_enrich.side_effect = fake

        response = client.post(f"/api/catalog/recheck-igdb/{game.id}", headers=_AUTH)

        data = response.json()
        assert data["status"] == "matched"
        assert data["game"]["igdb_rating"] == 89.78
        mock_enrich.assert_called_once()
        _, kwargs = mock_enrich.call_args
        assert kwargs["lane"] is Lane.INTERACTIVE

    @patch("api.igdb.enrich_game")
    def test_serializes_the_surviving_row_when_the_match_merges_into_a_duplicate(
        self, mock_enrich, client, test_user, db_session
    ):
        """
        Regression test for a real bug found live: enrich_game() can
        resolve to an igdb_id a *different* existing row already holds — a
        stale duplicate left over from an earlier matching pass — and
        merges the two, deleting the row that was passed in (see
        enrich_game's own docstring). The response must reflect whichever
        row actually survived; serializing the original (now possibly
        deleted) `game` reference silently made a real fix invisible.
        """
        stale_duplicate = _make_game(
            db_session, steam_appid=227300, igdb_id=52973, name="Euro Truck Simulator 2 (stale)"
        )
        winner = _make_game(
            db_session, steam_appid=227301, igdb_id=3070,
            name="Euro Truck Simulator 2", igdb_rating=78.19,
        )

        async def fake(g, db, **kwargs):
            # Simulates _apply_igdb_match's merge: the row passed in is not
            # the one returned.
            return winner
        mock_enrich.side_effect = fake

        response = client.post(f"/api/catalog/recheck-igdb/{stale_duplicate.id}", headers=_AUTH)

        data = response.json()
        assert data["status"] == "matched"
        assert data["game"]["id"] == winner.id
        assert data["game"]["igdb_rating"] == 78.19

    @patch("api.igdb.enrich_game")
    def test_reports_no_match_when_still_nothing_confident(
        self, mock_enrich, client, test_user, db_session
    ):
        game = _make_game(db_session)

        async def fake(g, db, **kwargs):
            g.igdb_enriched_at = datetime.now(timezone.utc)
            db.commit()
            return False
        mock_enrich.side_effect = fake

        response = client.post(f"/api/catalog/recheck-igdb/{game.id}", headers=_AUTH)

        assert response.json()["status"] == "no_match"

    @patch("api.igdb.enrich_game")
    def test_a_rate_limit_timeout_is_reported_not_raised(
        self, mock_enrich, client, test_user, db_session
    ):
        game = _make_game(db_session)
        mock_enrich.side_effect = RateLimitTimeout("no budget")

        response = client.post(f"/api/catalog/recheck-igdb/{game.id}", headers=_AUTH)

        assert response.status_code == 200
        assert response.json()["status"] == "rate_limited"

    def test_recheck_nonexistent_game(self, client, test_user):
        response = client.post("/api/catalog/recheck-igdb/99999", headers=_AUTH)

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "not_found"
        assert data["game_id"] == 99999

    def test_recheck_requires_authentication(self, client, test_user, db_session):
        game = _make_game(db_session)
        response = client.post(f"/api/catalog/recheck-igdb/{game.id}")

        assert response.status_code == 401


class TestManualHltbMatch:
    """
    POST /api/catalog/manual-hltb-match/{game_id} — applies a
    howlongtobeat.com/game/<id> link a human found themselves, for a game
    the automatic search/scoring can't place safely (a genuine alternate
    title, e.g. "Sword and Fairy 7" listed on HLTB as "Sword and Fairy:
    Together Forever"). Trusts the pasted link at full confidence,
    skipping fetch_hltb_times()'s search and scoring.
    """

    def test_a_valid_link_matches_the_game(self, client, test_user, db_session):
        from unittest.mock import MagicMock, AsyncMock

        game = _make_game(
            db_session, name="Sword and Fairy 7",
            hltb_main=None, hltb_extra=None, hltb_completionist=None, hltb_enriched_at=None,
        )

        entry = MagicMock()
        entry.main_story = 21.36
        entry.main_extra = 28.34
        entry.completionist = 35.96
        entry.coop_time = 0.0
        entry.mp_time = 0.0

        mock_instance = MagicMock()
        mock_instance.async_search_from_id = AsyncMock(return_value=entry)
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            response = client.post(
                f"/api/catalog/manual-hltb-match/{game.id}",
                json={"url": "https://howlongtobeat.com/game/99305"},
                headers=_AUTH,
            )

        assert response.status_code == 200
        data = response.json()
        assert data["game"]["hltb_main"] == 21.36
        assert data["game"]["hltb_extra"] == 28.34
        assert data["game"]["hltb_completionist"] == 35.96
        mock_instance.async_search_from_id.assert_awaited_once_with("99305")

    def test_an_invalid_url_returns_400(self, client, test_user, db_session):
        game = _make_game(db_session)

        response = client.post(
            f"/api/catalog/manual-hltb-match/{game.id}",
            json={"url": "https://store.steampowered.com/app/1332010"},
            headers=_AUTH,
        )

        assert response.status_code == 400

    def test_an_id_with_no_hltb_match_returns_400(self, client, test_user, db_session):
        from unittest.mock import MagicMock, AsyncMock

        game = _make_game(db_session)

        mock_instance = MagicMock()
        mock_instance.async_search_from_id = AsyncMock(return_value=None)
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            response = client.post(
                f"/api/catalog/manual-hltb-match/{game.id}",
                json={"url": "https://howlongtobeat.com/game/999999999"},
                headers=_AUTH,
            )

        assert response.status_code == 400

    def test_an_unknown_game_id_returns_404(self, client, test_user):
        response = client.post(
            "/api/catalog/manual-hltb-match/999999",
            json={"url": "https://howlongtobeat.com/game/99305"},
            headers=_AUTH,
        )

        assert response.status_code == 404

    def test_requires_authentication(self, client, test_user, db_session):
        game = _make_game(db_session)

        response = client.post(
            f"/api/catalog/manual-hltb-match/{game.id}",
            json={"url": "https://howlongtobeat.com/game/99305"},
        )

        assert response.status_code == 401


class TestFailedLookupsAreRemembered:
    """specs/enrichment-retry.md: a raised error is counted, backed off and
    finally given up on, and the response says which."""

    @patch("api.igdb.enrich_game")
    def test_a_failed_igdb_lookup_is_counted_and_waits(self, mock_enrich, client, test_user, db_session):
        game = _make_game(db_session, igdb_enriched_at=None)
        mock_enrich.side_effect = RuntimeError("boom")

        data = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH).json()

        assert data["igdb_status"] == "error"
        db_session.refresh(game)
        assert game.igdb_attempts == 1
        assert game.igdb_last_error == "RuntimeError"
        assert game.igdb_next_attempt_at is not None
        assert data["game"]["enrichment_state"] == "retrying"

    @patch("api.igdb.enrich_game")
    def test_a_game_waiting_for_its_next_attempt_is_not_asked_again(
        self, mock_enrich, client, test_user, db_session
    ):
        game = _make_game(
            db_session, igdb_enriched_at=None, igdb_attempts=1, igdb_last_error="RuntimeError",
            igdb_next_attempt_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1),
        )

        data = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH).json()

        assert data["igdb_status"] == "retry_later"
        mock_enrich.assert_not_called()

    @patch("api.igdb.enrich_game")
    def test_the_fifth_failure_gives_up_and_the_game_settles(self, mock_enrich, client, test_user, db_session):
        game = _make_game(db_session, igdb_enriched_at=None, igdb_attempts=4, igdb_last_error="RuntimeError")
        mock_enrich.side_effect = RuntimeError("boom")

        data = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH).json()

        assert data["igdb_status"] == "gave_up"
        assert data["game"]["enrichment_state"] == "gave_up"
        assert data["game"]["igdb_enriched_at"] is not None  # no longer "loading"

    @patch("api.hltb.enrich_game_hltb")
    def test_a_failed_hltb_lookup_is_counted_too(self, mock_hltb, client, test_user, db_session):
        game = _make_game(db_session, hltb_enriched_at=None, hltb_main=None, hltb_extra=None, hltb_completionist=None)
        mock_hltb.side_effect = RuntimeError("boom")

        data = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH).json()

        assert data["hltb_status"] == "error"
        db_session.refresh(game)
        assert game.hltb_attempts == 1

    @patch("api.igdb.enrich_game")
    def test_waiting_on_the_rate_limiter_is_not_counted(self, mock_enrich, client, test_user, db_session):
        game = _make_game(db_session, igdb_enriched_at=None)
        mock_enrich.side_effect = RateLimitTimeout("busy")

        data = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH).json()

        assert data["igdb_status"] == "rate_limited"
        db_session.refresh(game)
        assert game.igdb_attempts == 0


class TestRetryEnrichment:
    def test_resets_a_game_that_gave_up_and_returns_it(self, client, test_user, db_session):
        game = _make_game(
            db_session, igdb_attempts=5, igdb_last_error="RuntimeError", igdb_match_method="none",
        )

        response = client.post(f"/api/catalog/retry-enrichment/{game.id}", headers=_AUTH)

        assert response.status_code == 200
        db_session.refresh(game)
        assert (game.igdb_attempts, game.igdb_last_error) == (0, None)
        assert game.igdb_enriched_at is None
        assert response.json()["game"]["enrichment_state"] == "ok"

    def test_clears_the_enrich_cooldown_so_the_next_open_really_asks(self, client, test_user, db_session):
        game = _make_game(db_session)
        with patch("api.catalog.safe_redis_from_url") as factory:
            client.post(f"/api/catalog/retry-enrichment/{game.id}", headers=_AUTH)
            factory.return_value.delete.assert_called_once_with(f"catalog:enrich:cooldown:{game.id}")

    def test_unknown_game_is_a_404(self, client, test_user):
        assert client.post("/api/catalog/retry-enrichment/999999", headers=_AUTH).status_code == 404


class TestRetryEnrichmentSafety:
    def test_only_the_lookup_that_failed_is_reset(self, client, test_user, db_session):
        game = _make_game(
            db_session, igdb_match_method="manual", hltb_enriched_at=None,
            hltb_attempts=5, hltb_last_error="RuntimeError",
        )
        client.post(f"/api/catalog/retry-enrichment/{game.id}", headers=_AUTH)
        db_session.refresh(game)
        assert game.igdb_match_method == "manual"
        assert game.igdb_enriched_at is not None

    @patch("api.catalog.safe_redis_from_url")
    def test_a_second_reset_within_a_minute_is_refused(self, factory, client, test_user, db_session):
        factory.return_value.set.side_effect = [True, None]
        game = _make_game(db_session)
        first = client.post(f"/api/catalog/retry-enrichment/{game.id}", headers=_AUTH)
        second = client.post(f"/api/catalog/retry-enrichment/{game.id}", headers=_AUTH)
        assert first.status_code == 200
        assert second.status_code == 429

    @patch("api.catalog.enrichment_state.record_failure", side_effect=RuntimeError("row gone"))
    @patch("api.igdb.enrich_game", side_effect=RuntimeError("boom"))
    def test_a_failure_that_cannot_be_recorded_does_not_break_the_response(
        self, _enrich, _record, client, test_user, db_session
    ):
        game = _make_game(db_session, igdb_enriched_at=None)
        response = client.post(f"/api/catalog/enrich/{game.id}", headers=_AUTH)
        assert response.status_code == 200
        assert response.json()["igdb_status"] == "error"
