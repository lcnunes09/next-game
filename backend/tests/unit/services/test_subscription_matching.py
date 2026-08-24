"""
Unit tests for services/subscription_matching.py — shared by gamepass_sync.py
and ps_plus_sync.py.

The one behavior worth its own coverage beyond "does upsert work": entries
are scoped by user_id (None for global sources like Game Pass, set for
account-scoped ones like PS Plus) — see SubscriptionCatalogEntry's docstring
for why. A global entry and a per-user entry for the same game/source must
not collide or overwrite each other.
"""
from datetime import datetime, timedelta, timezone

from models import Game, SubscriptionCatalogEntry
from services import subscription_matching
from tests.conftest import make_game, make_user


class TestFindOrCreateGame:
    def test_creates_a_new_game_when_no_match_exists(self, db):
        game = subscription_matching.find_or_create_game(db, "A Brand New Title")
        db.commit()
        assert game.id is not None
        assert game.name == "A Brand New Title"
        assert db.query(Game).filter_by(name="A Brand New Title").count() == 1

    def test_matches_an_existing_game_case_insensitively(self, db):
        existing = make_game(db, steam_appid=999, name="Baldur's Gate 3")
        found = subscription_matching.find_or_create_game(db, "baldur's gate 3")
        assert found.id == existing.id
        assert db.query(Game).filter(Game.name.ilike("baldur's gate 3")).count() == 1


class TestUpsertEntry:
    def test_creates_a_new_global_entry(self, db):
        game = make_game(db, steam_appid=1)
        now = datetime.now(timezone.utc)
        subscription_matching.upsert_entry(db, game, "gamepass_console", now)
        db.commit()

        entry = db.query(SubscriptionCatalogEntry).one()
        assert entry.game_id == game.id
        assert entry.user_id is None

    def test_re_upserting_bumps_last_seen_instead_of_duplicating(self, db):
        game = make_game(db, steam_appid=1)
        first_run = datetime.now(timezone.utc) - timedelta(days=7)
        subscription_matching.upsert_entry(db, game, "gamepass_console", first_run)
        db.commit()

        second_run = datetime.now(timezone.utc)
        subscription_matching.upsert_entry(db, game, "gamepass_console", second_run)
        db.commit()

        entries = db.query(SubscriptionCatalogEntry).all()
        assert len(entries) == 1
        assert entries[0].last_seen_at.replace(tzinfo=timezone.utc) == second_run

    def test_a_global_entry_and_a_per_user_entry_do_not_collide(self, db):
        """
        A Game Pass entry (user_id=None) and a PS Plus entry (user_id=<user>)
        for the same game must coexist as two distinct rows, not overwrite
        each other — the partial unique indexes exist precisely for this.
        """
        game = make_game(db, steam_appid=1)
        user = make_user(db)
        now = datetime.now(timezone.utc)

        subscription_matching.upsert_entry(db, game, "gamepass_console", now)
        subscription_matching.upsert_entry(db, game, "ps_plus", now, user_id=user.id)
        db.commit()

        entries = db.query(SubscriptionCatalogEntry).filter_by(game_id=game.id).all()
        assert len(entries) == 2
        assert {e.user_id for e in entries} == {None, user.id}

    def test_two_users_can_each_have_their_own_entry_for_the_same_game(self, db):
        game = make_game(db, steam_appid=1)
        user_a = make_user(db, steam_id="1111", name="A")
        user_b = make_user(db, steam_id="2222", name="B")
        now = datetime.now(timezone.utc)

        subscription_matching.upsert_entry(db, game, "ps_plus", now, user_id=user_a.id)
        subscription_matching.upsert_entry(db, game, "ps_plus", now, user_id=user_b.id)
        db.commit()

        entries = db.query(SubscriptionCatalogEntry).filter_by(game_id=game.id, source="ps_plus").all()
        assert len(entries) == 2
        assert {e.user_id for e in entries} == {user_a.id, user_b.id}


class TestSweepStaleEntries:
    def test_removes_only_global_entries_older_than_the_run(self, db):
        game = make_game(db, steam_appid=1)
        db.add(SubscriptionCatalogEntry(
            game_id=game.id, source="gamepass_console", user_id=None,
            last_seen_at=datetime.now(timezone.utc) - timedelta(days=30),
        ))
        db.commit()

        removed = subscription_matching.sweep_stale_entries(
            db, "gamepass_console", datetime.now(timezone.utc)
        )
        db.commit()

        assert removed == 1
        assert db.query(SubscriptionCatalogEntry).count() == 0

    def test_sweeping_a_global_source_does_not_touch_a_per_user_entry(self, db):
        """A stale global sweep must not delete another user's still-valid
        per-user entry for the same source string."""
        game = make_game(db, steam_appid=1)
        user = make_user(db)
        old = datetime.now(timezone.utc) - timedelta(days=30)
        db.add(SubscriptionCatalogEntry(game_id=game.id, source="ps_plus", user_id=user.id, last_seen_at=old))
        db.commit()

        removed = subscription_matching.sweep_stale_entries(db, "ps_plus", datetime.now(timezone.utc))
        db.commit()

        assert removed == 0
        assert db.query(SubscriptionCatalogEntry).count() == 1

    def test_sweeping_one_user_does_not_touch_another_users_entries(self, db):
        game = make_game(db, steam_appid=1)
        user_a = make_user(db, steam_id="1111", name="A")
        user_b = make_user(db, steam_id="2222", name="B")
        old = datetime.now(timezone.utc) - timedelta(days=30)
        db.add(SubscriptionCatalogEntry(game_id=game.id, source="ps_plus", user_id=user_a.id, last_seen_at=old))
        db.add(SubscriptionCatalogEntry(game_id=game.id, source="ps_plus", user_id=user_b.id, last_seen_at=old))
        db.commit()

        removed = subscription_matching.sweep_stale_entries(
            db, "ps_plus", datetime.now(timezone.utc), user_id=user_a.id
        )
        db.commit()

        assert removed == 1
        remaining = db.query(SubscriptionCatalogEntry).filter_by(game_id=game.id).one()
        assert remaining.user_id == user_b.id
