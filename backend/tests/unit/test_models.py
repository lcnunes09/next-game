"""Unit tests for models.py's json_column() helper."""
from sqlalchemy.dialects import postgresql, sqlite

from models import json_column, Game, UserGameSource


class TestJsonColumn:
    def test_compiles_to_jsonb_on_postgres(self):
        """The actual bug this exists to prevent: plain Postgres `json`
        has no equality operator, so any query doing SELECT DISTINCT over
        a row containing a plain-JSON column fails outright — confirmed
        live to silently break three separate hourly Celery tasks'
        tiered-priority queries (games_needing_embeddings,
        games_needing_steam_features, games_needing_reviews)."""
        assert str(json_column().compile(dialect=postgresql.dialect())) == "JSONB"

    def test_compiles_to_plain_json_on_sqlite(self):
        """The portable fallback the test suite actually runs against —
        confirmed live that a bare `postgresql.JSONB` column type can't
        even be rendered by SQLite's DDL compiler at all (CompileError),
        which is why this needs the with_variant form rather than a
        straight JSONB import."""
        assert str(json_column().compile(dialect=sqlite.dialect())) == "JSON"

    def test_game_igdb_artwork_candidates_uses_json_column(self):
        assert str(Game.igdb_artwork_candidates.type.compile(dialect=postgresql.dialect())) == "JSONB"

    def test_user_game_source_platform_extra_uses_json_column(self):
        assert str(UserGameSource.platform_extra.type.compile(dialect=postgresql.dialect())) == "JSONB"
