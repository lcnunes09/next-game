"""Integration tests for merge history snapshot, listing, retention, and undo endpoints.

See specs/merge-safety-and-undo.md Phase 3.
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from models import Game, GamePlatformRef, MergeHistory, UserGame, UserGameSource
from tests.conftest import make_game, make_user, make_user_game


def _add_source(db, user_game: UserGame, platform: str, platform_game_id: str | None = None, **kwargs):
    src = UserGameSource(
        user_game_id=user_game.id,
        platform=platform,
        format=kwargs.pop("format", "digital"),
        platform_game_id=platform_game_id,
        **kwargs,
    )
    db.add(src)
    db.commit()
    return src


def _add_ref(db, game: Game, platform: str, platform_game_id: str):
    ref = GamePlatformRef(game_id=game.id, platform=platform, platform_game_id=platform_game_id)
    db.add(ref)
    db.commit()
    return ref


@pytest.mark.asyncio
class TestMergeHistoryAndUndoAPI:
    async def test_manual_merge_returns_merge_id_and_creates_snapshot(self, client, db):
        user = make_user(db)
        winner = make_game(db, name="Winner", steam_appid=None)
        loser = make_game(db, name="Loser", steam_appid=55555)
        w_ug = make_user_game(db, user, winner, playtime_minutes=15)
        l_ug = make_user_game(db, user, loser, playtime_minutes=45)
        _add_source(db, w_ug, "xbox", "X-1", playtime_minutes=15)
        _add_source(db, l_ug, "steam", "55555", playtime_minutes=45)
        _add_ref(db, loser, "steam", "55555")

        resp = await client.post(
            "/api/library/merge",
            json={"winner_game_id": winner.id, "loser_game_id": loser.id},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert isinstance(body["merge_id"], int)
        assert body["game"]["id"] == winner.id

        history = db.query(MergeHistory).filter_by(id=body["merge_id"]).first()
        assert history is not None
        assert history.user_id == user.id
        assert history.winner_name == "Winner"
        assert history.loser_name == "Loser"
        assert history.merge_source == "manual"
        assert history.undone_at is None

    async def test_failed_conflict_merge_creates_no_history_row(self, client, db):
        user = make_user(db)
        winner = make_game(db, name="Winner", steam_appid=100)
        loser = make_game(db, name="Loser", steam_appid=200)
        w_ug = make_user_game(db, user, winner)
        l_ug = make_user_game(db, user, loser)
        _add_source(db, w_ug, "steam", "100")
        _add_source(db, l_ug, "steam", "200")

        resp = await client.post(
            "/api/library/merge",
            json={"winner_game_id": winner.id, "loser_game_id": loser.id},
        )
        assert resp.status_code == 409
        assert db.query(MergeHistory).count() == 0

    async def test_list_merges_is_user_scoped_newest_first_and_filters_undone(self, client, db):
        user = make_user(db)
        other_user = make_user(db, steam_id="76561198000000099", name="Other")
        now = datetime.now(timezone.utc)

        m_old = MergeHistory(
            user_id=user.id, winner_game_id=1, loser_game_id=2,
            winner_name="A", loser_name="B", merge_source="manual",
            snapshot_json={}, created_at=now - timedelta(hours=2),
        )
        m_undone = MergeHistory(
            user_id=user.id, winner_game_id=3, loser_game_id=4,
            winner_name="C", loser_name="D", merge_source="manual",
            snapshot_json={}, created_at=now - timedelta(hours=1),
            undone_at=now - timedelta(minutes=30),
        )
        m_other = MergeHistory(
            user_id=other_user.id, winner_game_id=5, loser_game_id=6,
            winner_name="E", loser_name="F", merge_source="manual",
            snapshot_json={}, created_at=now,
        )
        db.add_all([m_old, m_undone, m_other])
        db.commit()

        # Default excludes undone and other users
        resp = await client.get("/api/library/merges")
        assert resp.status_code == 200
        assert [r["id"] for r in resp.json()] == [m_old.id]

        # include_undone=true returns newest-first for current user only
        resp_all = await client.get("/api/library/merges?include_undone=true")
        assert resp_all.status_code == 200
        assert [r["id"] for r in resp_all.json()] == [m_undone.id, m_old.id]
        assert resp_all.json()[0]["can_undo"] is False

    async def test_list_merges_filters_by_winner_game_id_and_respects_include_undone(self, client, db):
        user = make_user(db)
        other_user = make_user(db, steam_id="76561198000000099", name="Other")
        now = datetime.now(timezone.utc)

        m_target_active = MergeHistory(
            user_id=user.id, winner_game_id=10, loser_game_id=11,
            winner_name="Target", loser_name="Active Loser", merge_source="manual",
            snapshot_json={}, created_at=now - timedelta(hours=2),
        )
        m_target_undone = MergeHistory(
            user_id=user.id, winner_game_id=10, loser_game_id=12,
            winner_name="Target", loser_name="Undone Loser", merge_source="manual",
            snapshot_json={}, created_at=now - timedelta(hours=1),
            undone_at=now - timedelta(minutes=30),
        )
        m_other_winner = MergeHistory(
            user_id=user.id, winner_game_id=20, loser_game_id=21,
            winner_name="Other Winner", loser_name="Other Loser", merge_source="manual",
            snapshot_json={}, created_at=now,
        )
        m_other_user = MergeHistory(
            user_id=other_user.id, winner_game_id=10, loser_game_id=31,
            winner_name="Target", loser_name="Foreign Loser", merge_source="manual",
            snapshot_json={}, created_at=now,
        )
        db.add_all([m_target_active, m_target_undone, m_other_winner, m_other_user])
        db.commit()

        # Filters to winner_game_id=10, excludes undone and other users by default
        resp = await client.get("/api/library/merges?winner_game_id=10&include_undone=false")
        assert resp.status_code == 200
        assert [r["id"] for r in resp.json()] == [m_target_active.id]

        # include_undone=true includes undone rows for winner_game_id=10, still user-scoped
        resp_all = await client.get("/api/library/merges?winner_game_id=10&include_undone=true")
        assert resp_all.status_code == 200
        assert [r["id"] for r in resp_all.json()] == [m_target_undone.id, m_target_active.id]

    async def test_undo_endpoint_restores_both_entries_and_invalidates_cache(self, client, db):
        user = make_user(db)
        winner = make_game(db, name="Keep", steam_appid=None)
        loser = make_game(db, name="Drop", steam_appid=77777)
        w_ug = make_user_game(db, user, winner, playtime_minutes=20)
        l_ug = make_user_game(db, user, loser, playtime_minutes=60)
        _add_source(db, w_ug, "xbox", "X-1", playtime_minutes=20)
        _add_source(db, l_ug, "steam", "77777", playtime_minutes=60)
        _add_ref(db, loser, "steam", "77777")

        merge_resp = await client.post(
            "/api/library/merge",
            json={"winner_game_id": winner.id, "loser_game_id": loser.id},
        )
        merge_id = merge_resp.json()["merge_id"]

        with patch("services.library_cache.library_changed") as changed:
            undo_resp = await client.post(f"/api/library/merges/{merge_id}/undo")

        assert undo_resp.status_code == 200
        data = undo_resp.json()
        assert data["merge_id"] == merge_id
        assert data["winner"]["game"]["id"] == winner.id
        assert data["restored"]["game"]["name"] == "Drop"
        assert data["restored"]["game"]["steam_appid"] == 77777
        assert data["undone_at"] is not None
        changed.assert_called_once_with(user.id)

        # Calling undo again returns 409 already_undone
        again = await client.post(f"/api/library/merges/{merge_id}/undo")
        assert again.status_code == 409
        assert again.json()["detail"]["code"] == "already_undone"

    async def test_undo_returns_404_for_missing_or_other_users_merge(self, client, db):
        make_user(db)
        other_user = make_user(db, steam_id="76561198000000099", name="Other")
        other_merge = MergeHistory(
            user_id=other_user.id, winner_game_id=1, loser_game_id=2,
            winner_name="W", loser_name="L", merge_source="manual",
            snapshot_json={}, created_at=datetime.now(timezone.utc),
        )
        db.add(other_merge)
        db.commit()

        assert (await client.post("/api/library/merges/99999/undo")).status_code == 404
        assert (await client.post(f"/api/library/merges/{other_merge.id}/undo")).status_code == 404

    async def test_undo_returns_409_when_winner_missing_or_newer_merge_exists(self, client, db):
        user = make_user(db)
        # winner_missing
        missing_merge = MergeHistory(
            user_id=user.id, winner_game_id=99999, loser_game_id=88888,
            winner_name="Gone", loser_name="Also Gone", merge_source="manual",
            snapshot_json={"loser_game": {"name": "Also Gone"}, "moved_platform_refs": [], "loser_user_games": []},
            created_at=datetime.now(timezone.utc),
        )
        db.add(missing_merge)
        db.commit()

        resp_missing = await client.post(f"/api/library/merges/{missing_merge.id}/undo")
        assert resp_missing.status_code == 409
        assert resp_missing.json()["detail"]["code"] == "winner_missing"

        # newer_merge_exists
        g_win = make_game(db, name="Chain Winner", steam_appid=None)
        g_l1 = make_game(db, name="Chain Loser 1", steam_appid=None)
        g_l2 = make_game(db, name="Chain Loser 2", steam_appid=None)
        make_user_game(db, user, g_win)
        make_user_game(db, user, g_l1)
        make_user_game(db, user, g_l2)

        m1 = (await client.post("/api/library/merge", json={"winner_game_id": g_win.id, "loser_game_id": g_l1.id})).json()["merge_id"]
        (await client.post("/api/library/merge", json={"winner_game_id": g_win.id, "loser_game_id": g_l2.id}))

        resp_newer = await client.post(f"/api/library/merges/{m1}/undo")
        assert resp_newer.status_code == 409
        assert resp_newer.json()["detail"]["code"] == "newer_merge_exists"

    async def test_undo_returns_409_on_unique_conflict(self, client, db):
        user = make_user(db)
        winner = make_game(db, name="Winner", steam_appid=None)
        loser = make_game(db, name="Loser", steam_appid=33333)
        make_user_game(db, user, winner)
        make_user_game(db, user, loser)
        _add_ref(db, loser, "steam", "33333")

        merge_id = (
            await client.post("/api/library/merge", json={"winner_game_id": winner.id, "loser_game_id": loser.id})
        ).json()["merge_id"]

        # Winner's steam_appid is cleared and a third game takes 33333
        db.expire_all()
        w = db.query(Game).filter_by(id=winner.id).first()
        assert w.steam_appid == 33333
        w.steam_appid = None
        db.commit()
        third = make_game(db, name="Third", steam_appid=33333)
        assert third.id != winner.id

        resp = await client.post(f"/api/library/merges/{merge_id}/undo")
        assert resp.status_code == 409
        assert resp.json()["detail"]["code"] == "unique_conflict"

    async def test_undo_returns_409_undo_incomplete_when_entry_missing(self, client, db):
        from services import game_merge

        make_user(db)
        fake_result = game_merge.UndoMergeResult(
            merge_id=1,
            restored_user_game=None,
            winner_user_game=None,
            undone_at=datetime.now(timezone.utc),
        )
        with patch("services.game_merge.undo_merge", return_value=fake_result):
            resp = await client.post("/api/library/merges/1/undo")

        assert resp.status_code == 409
        assert resp.json()["detail"]["code"] == "undo_incomplete"

    async def test_profile_reads_and_updates_merge_history_retention_days(self, client, db):
        make_user(db)
        get_resp = await client.get("/api/profile")
        assert get_resp.status_code == 200
        assert get_resp.json()["merge_history_retention_days"] == 90

        patch_resp = await client.patch("/api/profile", json={"merge_history_retention_days": 0})
        assert patch_resp.status_code == 200
        assert patch_resp.json()["merge_history_retention_days"] == 0

        bad_resp = await client.patch("/api/profile", json={"merge_history_retention_days": -5})
        assert bad_resp.status_code == 422

        too_high = await client.patch("/api/profile", json={"merge_history_retention_days": 9999})
        assert too_high.status_code == 422
