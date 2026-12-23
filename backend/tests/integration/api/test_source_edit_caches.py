"""
Editing an ownership record changes what a library entry says about where and
how it is owned, so the caches built from the library must be cleared.
"""
from unittest.mock import patch

import pytest

import platforms
from models import UserGameSource
from services import library_rollup
from tests.conftest import make_game, make_user, make_user_game


def _source(db, user, platform=platforms.PLAYSTATION):
    entry = make_user_game(db, user, make_game(db, name="Hades"))
    library_rollup.upsert_source(db, entry, platform, playtime_minutes=60)
    db.commit()
    return db.query(UserGameSource).one()


@pytest.mark.asyncio
class TestSourceEditsClearCaches:
    async def test_changing_the_format(self, client, db):
        user = make_user(db)
        source = _source(db, user)

        with patch("services.library_cache.library_changed") as changed:
            response = await client.patch(f"/api/library/sources/{source.id}", json={"format": "physical"})

        assert response.status_code == 200
        changed.assert_called_once_with(user.id)

    async def test_correcting_the_platform(self, client, db):
        user = make_user(db)
        source = _source(db, user)

        with patch("services.library_cache.library_changed") as changed:
            response = await client.patch(
                f"/api/library/sources/{source.id}/platform", json={"platform": platforms.PS5}
            )

        assert response.status_code == 200
        changed.assert_called_once_with(user.id)

    async def test_marking_a_source_current(self, client, db):
        user = make_user(db)
        source = _source(db, user)

        with patch("services.library_cache.library_changed") as changed:
            response = await client.patch(f"/api/library/sources/{source.id}/current", json={"current": True})

        assert response.status_code == 200
        changed.assert_called_once_with(user.id)

    async def test_a_rejected_edit_clears_nothing(self, client, db):
        user = make_user(db)
        _source(db, user)

        with patch("services.library_cache.library_changed") as changed:
            response = await client.patch("/api/library/sources/9999", json={"format": "physical"})

        assert response.status_code == 404
        changed.assert_not_called()
