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


class TestBuildNormalisedIndex:
    def test_indexes_every_existing_game_by_normalised_name(self, db):
        make_game(db, steam_appid=1, name="Hades")
        make_game(db, steam_appid=2, name="Hades II")
        index = subscription_matching.build_normalised_index(db)
        assert set(index.keys()) >= {"hades", "hades ii"}

    def test_two_games_sharing_a_normalised_name_do_not_crash_the_index(self, db):
        """A rare pre-existing duplicate must not raise — first one found wins,
        the same "good enough" tolerance the rest of this module already has."""
        make_game(db, steam_appid=1, name="Cocoon")
        make_game(db, steam_appid=2, name="COCOON")
        index = subscription_matching.build_normalised_index(db)
        assert "cocoon" in index


class TestFindOrCreateGame:
    def test_creates_a_new_game_when_no_match_exists(self, db):
        index = subscription_matching.build_normalised_index(db)
        game = subscription_matching.find_or_create_game(db, "A Brand New Title", index)
        db.commit()
        assert game.id is not None
        assert game.name == "A Brand New Title"
        assert db.query(Game).filter_by(name="A Brand New Title").count() == 1

    def test_matches_an_existing_game_case_insensitively(self, db):
        existing = make_game(db, steam_appid=999, name="Baldur's Gate 3")
        index = subscription_matching.build_normalised_index(db)
        found = subscription_matching.find_or_create_game(db, "baldur's gate 3", index)
        assert found.id == existing.id
        assert db.query(Game).filter(Game.name.ilike("baldur's gate 3")).count() == 1

    def test_matches_despite_a_catalog_edition_suffix_the_owned_copy_lacks(self, db):
        """The real bug: Microsoft's Game Pass catalog names almost always
        carry an edition suffix ("Avowed Standard Edition") the user's owned
        Xbox library entry never does ("Avowed") — a plain exact match missed
        this, silently creating a duplicate, never-owned Game row instead."""
        existing = make_game(db, steam_appid=None, name="Avowed")
        index = subscription_matching.build_normalised_index(db)
        found = subscription_matching.find_or_create_game(db, "Avowed Standard Edition", index)
        assert found.id == existing.id
        assert db.query(Game).filter(Game.name == "Avowed Standard Edition").count() == 0

    def test_matches_despite_trademark_symbols(self, db):
        existing = make_game(db, steam_appid=None, name="LEGO Star Wars: The Skywalker Saga")
        index = subscription_matching.build_normalised_index(db)
        found = subscription_matching.find_or_create_game(
            db, "LEGO® Star Wars™: The Skywalker Saga", index
        )
        assert found.id == existing.id

    def test_a_newly_created_game_is_added_to_the_index_so_the_same_run_does_not_duplicate_it(self, db):
        """Two catalog ids can resolve to the same title within one sync run
        (a bundle and its base game) — the second lookup must reuse the row
        the first lookup just created, not create a second one."""
        index = subscription_matching.build_normalised_index(db)
        first = subscription_matching.find_or_create_game(db, "Some New Game", index)
        db.commit()
        second = subscription_matching.find_or_create_game(db, "some new game", index)
        assert first.id == second.id
        assert db.query(Game).filter(Game.name.ilike("some new game")).count() == 1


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
