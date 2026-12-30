"""Integration tests for platform ref listing and unlink endpoints.

See specs/merge-safety-and-undo.md Phase 2.
"""
from unittest.mock import patch

import pytest

from models import GamePlatformRef
from tests.conftest import make_game, make_user, make_user_game


def _add_ref(db, game_id: int, platform: str, platform_game_id: str) -> GamePlatformRef:
    ref = GamePlatformRef(
        game_id=game_id,
        platform=platform,
        platform_game_id=platform_game_id,
    )
    db.add(ref)
    db.commit()
    db.refresh(ref)
    return ref


@pytest.mark.asyncio
class TestListGamePlatformRefs:
    async def test_returns_refs_ordered_deterministically_for_owned_game(self, client, db):
        user = make_user(db)
        game = make_game(db, name="Example Game", steam_appid=None)
        make_user_game(db, user, game)

        _add_ref(db, game.id, "xbox", "XBOX-200")
        _add_ref(db, game.id, "playstation", "CUSA-999")
        _add_ref(db, game.id, "playstation", "CUSA-111")

        resp = await client.get(f"/api/library/game/{game.id}/platform-refs")
        assert resp.status_code == 200
        data = resp.json()
        assert [(r["platform"], r["platform_game_id"]) for r in data] == [
            ("playstation", "CUSA-111"),
            ("playstation", "CUSA-999"),
            ("xbox", "XBOX-200"),
        ]
        assert all(isinstance(r["id"], int) for r in data)

    async def test_returns_404_when_game_not_in_library(self, client, db):
        make_user(db)
        game = make_game(db, name="Unowned Game", steam_appid=None)
        _add_ref(db, game.id, "playstation", "CUSA-001")

        resp = await client.get(f"/api/library/game/{game.id}/platform-refs")
        assert resp.status_code == 404


@pytest.mark.asyncio
class TestUnlinkGamePlatformRef:
    async def test_unlinks_duplicate_ref_leaves_sibling_and_invalidates_cache(self, client, db):
        user = make_user(db)
        game = make_game(db, name="Merged Game", steam_appid=None)
        make_user_game(db, user, game)

        first = _add_ref(db, game.id, "playstation", "CUSA-111")
        second = _add_ref(db, game.id, "playstation", "NPWR-222")
        xbox = _add_ref(db, game.id, "xbox", "XBOX-333")

        with patch("services.library_cache.library_changed") as changed:
            resp = await client.delete(f"/api/library/game/{game.id}/platform-refs/{second.id}")

        assert resp.status_code == 200
        data = resp.json()
        assert data["removed_ref_id"] == second.id
        assert data["platform"] == "playstation"
        assert data["platform_game_id"] == "NPWR-222"
        assert "sync" in data["message"].lower()
        assert [(r["id"], r["platform"], r["platform_game_id"]) for r in data["remaining_refs"]] == [
            (first.id, "playstation", "CUSA-111"),
            (xbox.id, "xbox", "XBOX-333"),
        ]
        assert db.query(GamePlatformRef).filter(GamePlatformRef.id == second.id).first() is None
        assert db.query(GamePlatformRef).filter(GamePlatformRef.id == first.id).first() is not None
        assert db.query(GamePlatformRef).filter(GamePlatformRef.id == xbox.id).first() is not None
        changed.assert_called_once_with(user.id)

    async def test_returns_409_when_deleting_last_ref_for_platform(self, client, db):
        user = make_user(db)
        game = make_game(db, name="Single Ref Game", steam_appid=None)
        make_user_game(db, user, game)
        only_ref = _add_ref(db, game.id, "playstation", "CUSA-111")

        with patch("services.library_cache.library_changed") as changed:
            resp = await client.delete(f"/api/library/game/{game.id}/platform-refs/{only_ref.id}")

        assert resp.status_code == 409
        assert "last" in resp.json()["detail"].lower()
        assert db.query(GamePlatformRef).filter(GamePlatformRef.id == only_ref.id).first() is not None
        changed.assert_not_called()

    async def test_returns_404_when_ref_missing_or_belongs_to_other_game(self, client, db):
        user = make_user(db)
        game_a = make_game(db, name="Game A", steam_appid=None)
        game_b = make_game(db, name="Game B", steam_appid=None)
        make_user_game(db, user, game_a)
        make_user_game(db, user, game_b)
        other_ref = _add_ref(db, game_b.id, "playstation", "CUSA-999")

        missing_resp = await client.delete(f"/api/library/game/{game_a.id}/platform-refs/99999")
        assert missing_resp.status_code == 404

        other_resp = await client.delete(f"/api/library/game/{game_a.id}/platform-refs/{other_ref.id}")
        assert other_resp.status_code == 404
        assert db.query(GamePlatformRef).filter(GamePlatformRef.id == other_ref.id).first() is not None

    async def test_returns_404_when_game_not_owned_by_user(self, client, db):
        make_user(db)
        unowned_game = make_game(db, name="Other User Game", steam_appid=None)
        ref_1 = _add_ref(db, unowned_game.id, "playstation", "CUSA-111")
        _add_ref(db, unowned_game.id, "playstation", "CUSA-222")

        with patch("services.library_cache.library_changed") as changed:
            resp = await client.delete(f"/api/library/game/{unowned_game.id}/platform-refs/{ref_1.id}")

        assert resp.status_code == 404
        assert db.query(GamePlatformRef).filter(GamePlatformRef.id == ref_1.id).first() is not None
        changed.assert_not_called()
