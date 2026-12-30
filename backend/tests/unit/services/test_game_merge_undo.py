"""Unit tests for merge history snapshots, retention pruning, and undo.

See specs/merge-safety-and-undo.md Phase 3.
"""
from datetime import datetime, timedelta, timezone

import pytest

from models import Game, GamePlatformRef, MergeHistory, UserGame, UserGameSource
from services import game_merge
from tests.conftest import make_game, make_user, make_user_game


def _add_source(db, user_game: UserGame, platform: str, platform_game_id: str | None = None, **kwargs) -> UserGameSource:
    source = UserGameSource(
        user_game_id=user_game.id,
        platform=platform,
        format=kwargs.pop("format", "digital"),
        platform_game_id=platform_game_id,
        **kwargs,
    )
    db.add(source)
    db.flush()
    return source


def _add_ref(db, game: Game, platform: str, platform_game_id: str) -> GamePlatformRef:
    ref = GamePlatformRef(game_id=game.id, platform=platform, platform_game_id=platform_game_id)
    db.add(ref)
    db.flush()
    return ref


def test_snapshot_captures_loser_state_and_excludes_embeddings_and_secrets(db):
    user = make_user(db)
    winner = make_game(db, name="Winner Title", steam_appid=None, igdb_id=500, description=None)
    loser = make_game(
        db,
        name="Loser Title",
        steam_appid=12345,
        igdb_id=None,
        description="Recovered description",
        metadata_embedding=b"\x01\x02\x03\x04",
        metadata_embedding_version="v1_minilm",
    )
    winner_ug = make_user_game(db, user, winner, status="backlog", playtime_minutes=10)
    loser_ug = make_user_game(db, user, loser, status="playing", status_locked=True, playtime_minutes=120)
    loser_ug.notes = "Keep me"
    db.flush()
    _add_source(db, winner_ug, "xbox", "XBOX-1", playtime_minutes=10)
    _add_source(db, loser_ug, "steam", "12345", playtime_minutes=120)
    _add_ref(db, loser, "steam", "12345")

    _, history = game_merge.merge_and_record(
        db, user_id=user.id, loser=loser, winner=winner, merge_source="manual", retention_days=90
    )
    db.commit()

    snap = history.snapshot_json
    assert snap["loser_game"]["name"] == "Loser Title"
    assert "metadata_embedding" not in snap["loser_game"]
    assert "metadata_embedding_version" not in snap["loser_game"]
    assert "oauth_token" not in str(snap)
    assert snap["winner_unique_handed_over"]["steam_appid"] == {"before": None, "after": 12345}
    assert snap["winner_gap_fills"]["description"] == {"before": None, "after": "Recovered description"}
    assert snap["moved_platform_refs"] == [
        {"id": snap["moved_platform_refs"][0]["id"], "platform": "steam", "platform_game_id": "12345"}
    ]
    assert len(snap["loser_user_games"]) == 1
    assert snap["loser_user_games"][0]["surviving_changes"]["notes"] == {"before": None, "after": "Keep me"}


def test_undo_reverses_unique_handover_restores_loser_and_recomputes_rollups(db):
    user = make_user(db)
    winner = make_game(db, name="Winner Game", steam_appid=None, igdb_id=700)
    winner.developer = None
    loser = make_game(db, name="Loser Game", steam_appid=99911, igdb_id=None)
    loser.developer = "Studio L"
    db.flush()
    winner_ug = make_user_game(db, user, winner, playtime_minutes=30)
    loser_ug = make_user_game(db, user, loser, playtime_minutes=90, personal_rating=8)
    _add_source(db, winner_ug, "playstation", "PSN-1", playtime_minutes=30)
    _add_source(db, loser_ug, "steam", "99911", playtime_minutes=90)
    _add_ref(db, loser, "steam", "99911")

    _, history = game_merge.merge_and_record(
        db, user_id=user.id, loser=loser, winner=winner, merge_source="manual", retention_days=90
    )
    db.commit()
    db.refresh(winner)
    assert winner.steam_appid == 99911
    assert winner.developer == "Studio L"
    assert db.query(Game).filter_by(id=history.loser_game_id).first() is None

    result = game_merge.undo_merge(db, user_id=user.id, merge_id=history.id)
    db.commit()

    db.refresh(winner)
    restored_game = db.query(Game).filter_by(id=result.restored_user_game.game_id).first()
    assert restored_game is not None
    assert restored_game.name == "Loser Game"
    assert restored_game.steam_appid == 99911
    assert winner.steam_appid is None
    assert winner.developer is None

    restored_refs = db.query(GamePlatformRef).filter_by(game_id=restored_game.id).all()
    assert [(r.platform, r.platform_game_id) for r in restored_refs] == [("steam", "99911")]

    winner_refs = db.query(GamePlatformRef).filter_by(game_id=winner.id).all()
    assert winner_refs == []

    # Rollups recomputed independently for both entries
    assert result.winner_user_game.playtime_minutes == 30
    assert result.restored_user_game.playtime_minutes == 90
    assert result.winner_user_game.personal_rating is None
    assert result.restored_user_game.personal_rating == 8

    db.refresh(history)
    assert history.undone_at is not None


def test_undo_preserves_post_merge_edits_on_winner(db):
    user = make_user(db)
    winner = make_game(db, name="Winner", steam_appid=None, publisher=None)
    winner.developer = None
    loser = make_game(db, name="Loser", steam_appid=None, publisher="Old Pub")
    loser.developer = "Old Dev"
    winner_ug = make_user_game(db, user, winner, personal_rating=None)
    loser_ug = make_user_game(db, user, loser, personal_rating=7)
    loser_ug.notes = "Loser note"
    db.flush()
    _add_source(db, winner_ug, "xbox", "X-1", playtime_minutes=20)
    _add_source(db, loser_ug, "playstation", "P-1", playtime_minutes=40)

    _, history = game_merge.merge_and_record(
        db, user_id=user.id, loser=loser, winner=winner, merge_source="manual", retention_days=90
    )
    db.commit()

    # User edits developer and notes on winner after the merge
    winner.developer = "Edited Dev"
    winner_ug = db.query(UserGame).filter_by(user_id=user.id, game_id=winner.id).first()
    winner_ug.notes = "Edited after merge"
    db.commit()

    result = game_merge.undo_merge(db, user_id=user.id, merge_id=history.id)
    db.commit()

    db.refresh(winner)
    assert winner.developer == "Edited Dev"  # preserved post-merge edit
    assert winner.publisher is None  # rolled back because it still matched copied value
    assert result.winner_user_game.notes == "Edited after merge"  # preserved
    assert result.winner_user_game.personal_rating is None  # rolled back
    assert result.restored_user_game.notes == "Loser note"
    assert result.restored_user_game.personal_rating == 7


def test_undo_restores_merged_same_platform_source_and_rolls_back_clash_gaps(db):
    user = make_user(db)
    winner = make_game(db, name="Winner", steam_appid=None)
    loser = make_game(db, name="Loser", steam_appid=None)
    winner_ug = make_user_game(db, user, winner, playtime_minutes=50)
    loser_ug = make_user_game(db, user, loser, playtime_minutes=0)
    _add_source(
        db, winner_ug, "playstation", "CUSA-1",
        playtime_minutes=50, achievements_unlocked=None, achievements_total=None,
    )
    _add_source(
        db, loser_ug, "playstation", "NPWR-2",
        playtime_minutes=None, achievements_unlocked=10, achievements_total=20, completion_pct=50.0,
    )

    _, history = game_merge.merge_and_record(
        db, user_id=user.id, loser=loser, winner=winner, merge_source="manual", retention_days=90
    )
    db.commit()

    result = game_merge.undo_merge(db, user_id=user.id, merge_id=history.id)
    db.commit()

    winner_sources = db.query(UserGameSource).filter_by(user_game_id=result.winner_user_game.id).all()
    restored_sources = db.query(UserGameSource).filter_by(user_game_id=result.restored_user_game.id).all()
    assert len(winner_sources) == 1
    assert winner_sources[0].achievements_total is None
    assert winner_sources[0].playtime_minutes == 50
    assert len(restored_sources) == 1
    assert restored_sources[0].platform_game_id == "NPWR-2"
    assert restored_sources[0].achievements_total == 20


def test_prune_expired_merge_history_respects_retention_days(db):
    user = make_user(db)
    now = datetime.now(timezone.utc)
    old = MergeHistory(
        user_id=user.id,
        winner_game_id=1,
        loser_game_id=2,
        winner_name="W1",
        loser_name="L1",
        merge_source="manual",
        snapshot_json={},
        created_at=now - timedelta(days=120),
    )
    recent = MergeHistory(
        user_id=user.id,
        winner_game_id=1,
        loser_game_id=3,
        winner_name="W1",
        loser_name="L2",
        merge_source="manual",
        snapshot_json={},
        created_at=now - timedelta(days=30),
    )
    db.add_all([old, recent])
    db.commit()

    # 0 = never prune
    assert game_merge.prune_expired_merge_history(db, user.id, retention_days=0) == 0
    assert db.query(MergeHistory).count() == 2

    # 90 = prune rows older than 90 days
    deleted = game_merge.prune_expired_merge_history(db, user.id, retention_days=90)
    db.commit()
    assert deleted == 1
    remaining = db.query(MergeHistory).all()
    assert [r.id for r in remaining] == [recent.id]
