"""
Shared pytest fixtures for all backend tests.

Uses an in-memory SQLite database so tests are fully isolated and fast —
no Docker/PostgreSQL required to run the test suite.

For integration tests that call FastAPI endpoints, the `client` fixture
provides an httpx.AsyncClient wired to the app with:
  - A fresh in-memory SQLite DB per test
  - A pre-injected `API_SECRET_KEY` so auth passes transparently

Also provides `sync_client` (starlette TestClient) for pytest-bdd synchronous step defs.
"""
import os
import sys
import pytest
import pytest_asyncio
import types as _types
from unittest.mock import MagicMock
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool
from httpx import AsyncClient, ASGITransport

# ── Environment variables BEFORE any app import ──────────────────────────────
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["REDIS_URL"] = "redis://invalid-redis:1/0"  # unreachable — tests must not use the cache
os.environ["OLLAMA_BASE_URL"] = "http://test-ollama:11434"  # stubbed, not used
os.environ["API_SECRET_KEY"] = "test-api-secret-key-for-nextgame-suite-32chars!!"
os.environ["AUTH_SECRET"] = "test-auth-secret-must-be-32-chars!!"
os.environ["STEAM_API_KEY"] = "fake-steam-key"
os.environ["IGDB_CLIENT_ID"] = "fake-igdb-id"
os.environ["IGDB_CLIENT_SECRET"] = "fake-igdb-secret"
# A throwaway Fernet key, new on every run, so the encrypted token column can be
# written in tests and no key value is committed.
from cryptography.fernet import Fernet as _Fernet
TEST_TOKEN_KEY = _Fernet.generate_key().decode()
os.environ["TOKEN_ENCRYPTION_KEY"] = TEST_TOKEN_KEY
os.environ.pop("TOKEN_ENCRYPTION_KEY_FILE", None)

# ── Patch PostgreSQL-specific ARRAY for SQLite ────────────────────────────────
from sqlalchemy import JSON as _JSON
import sqlalchemy as _sa
_sa.ARRAY = lambda *args, **kwargs: _JSON()  # type: ignore

# ── Stub modules not available in test env ────────────────────────────────────

def _stub(name: str, **attrs):
    mod = _types.ModuleType(name)
    for k, v in attrs.items():
        setattr(mod, k, v)
    sys.modules[name] = mod
    return mod

_stub("ollama", chat=MagicMock(return_value={"message": {"content": "Test"}}))
_stub("sentence_transformers", SentenceTransformer=MagicMock)
_stub("howlongtobeatpy", HowLongToBeat=MagicMock, HowLongToBeatEntry=MagicMock)
_impl = _stub("implicit", als=None)
_impl.als = _stub("implicit.als", AlternatingLeastSquares=MagicMock)
# Celery stub: return value must have .conf.update and .conf.beat_schedule for tasks to load
_mock_celery = MagicMock()
_mock_celery.conf = MagicMock()
_mock_celery.conf.update = MagicMock()
_mock_celery.conf.beat_schedule = {}
_stub("celery", Celery=MagicMock(return_value=_mock_celery))
_stub("celery.schedules", crontab=MagicMock())

# ── SQLite in-memory engine — StaticPool so all sessions share one connection ─
# Without StaticPool, SQLite in-memory creates a new database per connection,
# meaning data written by the test setup isn't visible to the app code.
SQLALCHEMY_TEST_URL = "sqlite:///:memory:"

test_engine = create_engine(
    SQLALCHEMY_TEST_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
    hide_parameters=True,  # same as database.py: no bound values in error text
)
TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


def _get_test_db():
    """DI override — yields sessions connected to the shared in-memory DB."""
    session = TestSessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


# ── Inject fake database module BEFORE app imports ────────────────────────────
_fake_db = _types.ModuleType("database")
_fake_db.engine = test_engine
_fake_db.SessionLocal = TestSessionLocal
_fake_db.get_db = _get_test_db
sys.modules["database"] = _fake_db

# App imports — safe now, use _fake_db
from models import Base
from main import app

# Used by client fixture for DI override
get_db = _fake_db.get_db


def reload_token_settings() -> None:
    """Re-read the token key variables into the shared settings object.

    The app modules hold the one cached Settings instance, so tests must change
    that instance rather than clear the cache (which would hand out a second one
    and break tests that patch the first).
    """
    from config import get_settings
    from services import token_crypto

    settings = get_settings()
    settings.token_encryption_key = os.environ.get("TOKEN_ENCRYPTION_KEY") or None
    settings.token_encryption_key_file = os.environ.get("TOKEN_ENCRYPTION_KEY_FILE") or None
    token_crypto._multi.cache_clear()


@pytest.fixture(autouse=True)
def _default_token_key():
    """Every test starts with the throwaway key the suite sets above."""
    from config import get_settings

    settings = get_settings()
    settings.token_encryption_key = TEST_TOKEN_KEY
    settings.token_encryption_key_file = None
    yield
    settings.token_encryption_key = TEST_TOKEN_KEY
    settings.token_encryption_key_file = None


def pytest_configure(config: pytest.Config) -> None:
    """Cap Hypothesis examples so property tests do not dominate suite time."""
    from hypothesis import settings as hyp_settings

    hyp_settings.register_profile(
        "nextgame",
        max_examples=int(os.environ.get("HYPOTHESIS_MAX_EXAMPLES", "30")),
        deadline=None,
    )
    hyp_settings.load_profile("nextgame")


DEFAULT_STEAM_ID = "76561198000000001"


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture(scope="session", autouse=True)
def create_tables():
    """Create all tables once for the entire test session."""
    Base.metadata.create_all(bind=test_engine)
    yield
    Base.metadata.drop_all(bind=test_engine)


@pytest_asyncio.fixture(autouse=True)
async def clean_db():
    """Delete all rows and flush the stats Redis cache before each test.

    Two things must be cleared:
    1. DB rows — so no data from a previous test bleeds through.
    2. Redis stats cache — the stats endpoint caches results under
       'stats:v5:<steam_id>'. If a real Redis server is reachable (common in
       local dev environments) stale cache entries from a previous test are
       returned instead of fresh DB data, causing spurious failures.
       REDIS_URL is pointed at an unreachable port so the cache is skipped
       entirely during tests, but we also flush defensively here."""
    # Tests set REDIS_URL to an unreachable host so the app skips Redis. Do not
    # open a real client here: resolving e.g. "invalid-redis" can take ~10s per
    # test on some systems (WSL/DNS), multiplying suite time by thousands of tests.
    _redis_url = os.environ.get("REDIS_URL", "")
    if "invalid-redis" not in _redis_url:
        try:
            import redis as _redis
            _rc = _redis.from_url(
                _redis_url,
                socket_connect_timeout=1,
                decode_responses=True,
            )
            keys = list(_rc.keys("stats:v*") or [])
            if keys:
                _rc.delete(*keys)
        except Exception:
            pass
    with test_engine.begin() as conn:
        conn.execute(text("PRAGMA foreign_keys = OFF"))
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())
        conn.execute(text("PRAGMA foreign_keys = ON"))
    yield


@pytest.fixture(autouse=True)
def _no_real_rate_limit_wait(request, monkeypatch):
    """
    Every external-API call site now goes through the shared rate limiter
    (services/rate_limiter.py). Its Redis-unreachable local fallback (the
    path every test takes, since REDIS_URL is the invalid-redis sentinel
    above) reserves a forward-advancing time slot per bucket that is never
    reset between tests — across a full suite run that debt keeps growing
    long after any individual test's own concern, eventually stalling
    unrelated tests for tens of seconds. Patching the one function both
    `acquire`/`acquire_async` funnel through (`try_acquire`) neutralizes it
    for every test by default. test_rate_limiter.py and test_call_policy.py
    exercise the real module directly and opt themselves out.
    """
    if "test_rate_limiter" in request.node.nodeid or "test_call_policy" in request.node.nodeid:
        yield
        return
    from services import rate_limiter
    monkeypatch.setattr(rate_limiter, "try_acquire", lambda *a, **k: 0.0)
    yield


@pytest.fixture
def open_nintendo_calls(monkeypatch):
    """A working Redis for the shared call rules, which fail closed without one for Nintendo."""
    pytest.importorskip("lupa")
    import fakeredis
    from services import call_guard, call_policy, rate_limiter

    client = fakeredis.FakeStrictRedis(server=fakeredis.FakeServer())
    wire = lambda url: client if url else None  # noqa: E731
    for module in (call_policy, call_guard, rate_limiter):
        monkeypatch.setattr(module, "safe_redis_from_url", wire)
    monkeypatch.setattr("services.nintendo.settings.redis_url", "redis://fake", raising=False)
    return client


@pytest.fixture
def db() -> Session:
    """Fresh SQLAlchemy session per test.
    Cleans all table data at setup so isolation is guaranteed even inside
    @pytest.mark.asyncio classes, where autouse sync fixtures are treated as
    class-scoped by pytest-asyncio and may not run between individual methods."""
    with test_engine.begin() as conn:
        conn.execute(text("PRAGMA foreign_keys = OFF"))
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())
        conn.execute(text("PRAGMA foreign_keys = ON"))
    session = TestSessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest_asyncio.fixture
async def client() -> AsyncClient:
    """
    Async HTTP client for FastAPI — use in @pytest.mark.asyncio tests.
    Automatically injects the test API_SECRET_KEY.
    """
    app.dependency_overrides[get_db] = _get_test_db
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={
            "Authorization": "Bearer test-api-secret-key-for-nextgame-suite-32chars!!",
            # Identity now arrives in headers, the way the Next.js proxy sends it
            "X-NextGame-Platform": "steam",
            "X-NextGame-Platform-User-Id": DEFAULT_STEAM_ID,
        },
    ) as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.fixture
def sync_client():
    """
    Synchronous TestClient for FastAPI — use in pytest-bdd step definitions.
    BDD steps cannot be async; starlette.testclient.TestClient wraps ASGI
    apps synchronously without needing ASGITransport.
    """
    from starlette.testclient import TestClient
    app.dependency_overrides[get_db] = _get_test_db
    with TestClient(
        app,
        base_url="http://test",
        headers={
            "Authorization": "Bearer test-api-secret-key-for-nextgame-suite-32chars!!",
            "X-NextGame-Platform": "steam",
            "X-NextGame-Platform-User-Id": DEFAULT_STEAM_ID,
        },
    ) as c:
        yield c
    app.dependency_overrides.clear()


# ── Data helpers ──────────────────────────────────────────────────────────────

# Steam ID no helper creates unless explicitly passed — use for unknown-user 404 API tests
UNKNOWN_STEAM_ID = "99999999999999999"

# Steam store appid no helper creates by default — use for "game not in DB" style tests
UNKNOWN_STEAM_APPID = 99999999


def as_platform_user(platform_user_id: str, platform: str = "steam") -> dict:
    """Headers that make a request act as a different account."""
    return {
        "X-NextGame-Platform": platform,
        "X-NextGame-Platform-User-Id": platform_user_id,
    }


def make_user(db: Session, steam_id: str = DEFAULT_STEAM_ID, name: str = "TestUser"):
    """A user with their Steam account linked — the shape upsert_user() produces."""
    from models import User
    import platforms
    from services import sync_state

    user = User(display_name=name, avatar_url="", profile_url="")
    db.add(user)
    db.flush()
    sync_state.ensure_account(db, user, platforms.STEAM, steam_id, display_name=name)
    db.commit()
    db.refresh(user)
    return user


def steam_account(db: Session, steam_id: str = "76561198000000001"):
    """The Steam PlatformAccount for a user — where sync state lives."""
    import platforms
    from services import sync_state
    return sync_state.get_by_identity(db, platforms.STEAM, steam_id)


def make_game(
    db: Session,
    steam_appid: int | None = 570,
    name: str = "Dota 2",
    genres: list | None = None,
    themes: list | None = None,
    game_modes: list | None = None,
    igdb_rating: float | None = 85.0,
    igdb_id: int | None = None,
    igdb_enriched_at=True,  # True = use now(), None = explicitly unenriched
    hltb_enriched_at=None,
    hltb_main: float | None = None,
    **kwargs,
):
    from models import Game
    from datetime import datetime, timezone
    if igdb_enriched_at is True:
        igdb_enriched_at = datetime.now(timezone.utc)
    # else: use as-is (None = unenriched, or caller passed a specific datetime)
    game = Game(
        steam_appid=steam_appid,
        igdb_id=igdb_id,
        name=name,
        genres=genres or ["Action", "Strategy"],
        themes=themes or ["Fantasy"],
        game_modes=game_modes or ["Multiplayer"],
        developer="Valve",
        igdb_rating=igdb_rating,
        igdb_enriched_at=igdb_enriched_at,
        hltb_enriched_at=hltb_enriched_at,
        hltb_main=hltb_main,
        **kwargs,
    )
    db.add(game)
    db.commit()
    db.refresh(game)
    return game


def make_user_game(
    db: Session,
    user,
    game,
    playtime_minutes: int = 0,
    status: str = "backlog",
    personal_rating: int | None = None,
    is_favorite: bool = False,
    hidden: bool = False,
    status_locked: bool = False,
    last_played=None,
):
    from models import UserGame
    ug = UserGame(
        user_id=user.id,
        game_id=game.id,
        playtime_minutes=playtime_minutes,
        status=status,
        personal_rating=personal_rating,
        is_favorite=is_favorite,
        hidden=hidden,
        status_locked=status_locked,
        last_played=last_played,
    )
    db.add(ug)
    db.commit()
    db.refresh(ug)
    return ug


def make_user_game_source(
    db: Session,
    user_game,
    platform: str,
    platform_game_id: str | None = None,
    format: str = "digital",
    playtime_minutes: int | None = None,
    platform_extra: dict | None = None,
):
    """Insert a UserGameSource row — the per-platform evidence behind a UserGame's `.platforms` property."""
    from models import UserGameSource

    src = UserGameSource(
        user_game_id=user_game.id,
        platform=platform,
        platform_game_id=platform_game_id,
        format=format,
        playtime_minutes=playtime_minutes,
        platform_extra=platform_extra,
    )
    db.add(src)
    db.commit()
    db.refresh(src)
    return src


def make_wishlist(db: Session, user, game, intended_platform: str | None = None):
    """Insert a UserWishlist row."""
    from models import UserWishlist

    w = UserWishlist(user_id=user.id, game_id=game.id, intended_platform=intended_platform)
    db.add(w)
    db.commit()
    db.refresh(w)
    return w


def make_recommendation_delivered(
    db: Session,
    user,
    game,
    *,
    rank_position: int = 1,
    recommendation_batch_id: str | None = None,
    model_version: str = "tfidf_v1",
    ranking_config_version: str = "baseline_v1",
    context: str | None = None,
):
    """Insert a RecommendationDelivered row (tracking API tests)."""
    import uuid

    from models import RecommendationDelivered

    batch = recommendation_batch_id or f"test-batch-{uuid.uuid4().hex[:12]}"
    row = RecommendationDelivered(
        user_id=user.id,
        game_id=game.id,
        rank_position=rank_position,
        recommendation_batch_id=batch,
        model_version=model_version,
        ranking_config_version=ranking_config_version,
        context=context,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def pytest_collection_modifyitems(config, items):
    """Tag everything under tests/integration/ for `pytest -m integration` / `-m 'not integration'`."""
    for item in items:
        path = getattr(item, "path", None)
        if path is None:
            continue
        parts = path.as_posix().split("/")
        if "integration" in parts:
            i = parts.index("integration")
            if i >= 1 and parts[i - 1] == "tests":
                item.add_marker(pytest.mark.integration)


@pytest.fixture
def redis_client():
    """Mock Redis client for testing."""
    from unittest.mock import MagicMock
    mock_redis = MagicMock()
    
    # Store data in-memory dict for test isolation
    _store = {}
    
    def mock_get(key):
        value = _store.get(key)
        return value.encode() if value else None
    
    def mock_setex(key, ttl, value):
        _store[key] = value
        return True

    def mock_set(key, value, ex=None, nx=False):
        if nx and key in _store:
            return False
        _store[key] = value
        return True
    
    def mock_delete(key):
        _store.pop(key, None)
        return True
    
    mock_redis.get.side_effect = mock_get
    mock_redis.setex.side_effect = mock_setex
    mock_redis.set.side_effect = mock_set
    mock_redis.delete.side_effect = mock_delete
    
    return mock_redis
