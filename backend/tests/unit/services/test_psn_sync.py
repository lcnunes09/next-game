"""
Importing a PlayStation library into the schema.

Mirrors test_xbox_sync.py — the interesting cases are where PSN's shape
differs from what Xbox needed: a title matched only by trophy data (no
title_id at all), and PSN's points system (Bronze/Silver/Gold/Platinum)
feeding the same points_earned/points_total columns Xbox's gamerscore does.
"""
from datetime import datetime, timezone

import platforms
from models import Game, GamePlatformRef, User, UserGame, UserGameSource
from services import library_rollup, psn_sync
from services.psn import PSNTitle
from tests.conftest import make_user


def _title(**kwargs) -> PSNTitle:
    base = dict(title_id="PPSA00001_00", name="Bloodborne")
    base.update(kwargs)
    return PSNTitle(**base)


def test_imports_a_title_as_a_library_entry(db):
    user = make_user(db)
    played = datetime(2026, 8, 20, tzinfo=timezone.utc)

    psn_sync.upsert_title(db, user, _title(
        playtime_minutes=2400, last_played=played,
        trophies_unlocked=2, trophies_total=19,
        points_earned=30, points_total=906,
    ))
    db.commit()

    ug = db.query(UserGame).one()
    source = db.query(UserGameSource).one()
    assert ug.game.name == "Bloodborne"
    assert source.platform == platforms.PLAYSTATION
    assert source.playtime_minutes == 2400
    assert source.points_earned == 30
    assert source.points_total == 906


def test_a_trophy_only_title_has_no_platform_ref(db):
    """
    A title with trophy progress but no title_stats match has no title_id at
    all — there is nothing to key a GamePlatformRef on, and none should be
    created rather than one with a garbage empty-string id.
    """
    user = make_user(db)

    psn_sync.upsert_title(db, user, _title(title_id="", name="Crimson Desert", trophies_unlocked=1, trophies_total=10))
    db.commit()

    assert db.query(GamePlatformRef).count() == 0
    assert db.query(UserGame).one().game.name == "Crimson Desert"


def test_a_trophy_only_title_with_a_np_communication_id_gets_a_platform_ref(db):
    """
    Sony's trophy_titles data always carries its own np_communication_id
    (see psn.py's _apply_trophies), even for a title with no title_stats
    match — that's a real, stable id to key a GamePlatformRef on, distinct
    from title_id but just as usable. Without this, every sync re-created a
    brand new Game for the same real trophy-only title, since _find_game had
    no id to look the existing one up by.
    """
    user = make_user(db)

    psn_sync.upsert_title(db, user, _title(
        title_id="", name="Mystic Pillars - Remastered",
        np_communication_id="NPWR30000_00", trophies_unlocked=20, trophies_total=20,
    ))
    db.commit()

    ref = db.query(GamePlatformRef).one()
    assert ref.platform_game_id == "NPWR30000_00"


def test_a_second_sync_of_a_trophy_only_title_finds_the_same_game(db):
    """Re-syncing a trophy-only title must update the existing row via its
    np_communication_id, not spawn a fresh duplicate every time."""
    user = make_user(db)

    psn_sync.upsert_title(db, user, _title(
        title_id="", name="Mystic Pillars - Remastered",
        np_communication_id="NPWR30000_00", trophies_unlocked=10, trophies_total=20,
    ))
    db.commit()

    psn_sync.upsert_title(db, user, _title(
        title_id="", name="Mystic Pillars - Remastered",
        np_communication_id="NPWR30000_00", trophies_unlocked=20, trophies_total=20,
    ))
    db.commit()

    assert db.query(Game).count() == 1
    assert db.query(UserGame).count() == 1
    assert db.query(UserGameSource).one().achievements_unlocked == 20


def test_playtime_none_is_stored_as_none_not_zero(db):
    """None means unknown, not "never played" — a stored 0 would tell the
    recommender the game was never touched."""
    user = make_user(db)

    psn_sync.upsert_title(db, user, _title(playtime_minutes=None, trophies_unlocked=1, trophies_total=5))
    db.commit()

    assert db.query(UserGameSource).one().playtime_minutes is None


def test_persists_psn_tier_counts_in_platform_extra_and_trophy_level_on_account(db):
    from models import PlatformAccount

    user = make_user(db)
    db.add(PlatformAccount(
        user_id=user.id,
        platform=platforms.PLAYSTATION,
        platform_user_id="psn-123",
    ))
    db.commit()

    psn_sync.import_library(
        db,
        user,
        [
            _title(
                np_communication_id="NPWR99_00",
                trophies_unlocked=18,
                trophies_total=36,
                earned_tiers={"bronze": 10, "silver": 5, "gold": 2, "platinum": 1},
                defined_tiers={"bronze": 20, "silver": 10, "gold": 5, "platinum": 1},
            )
        ],
        trophy_level=287,
    )

    source = db.query(UserGameSource).one()
    assert source.platform_extra["np_communication_id"] == "NPWR99_00"
    assert source.platform_extra["earned_tiers"] == {"bronze": 10, "silver": 5, "gold": 2, "platinum": 1}
    assert source.platform_extra["defined_tiers"] == {"bronze": 20, "silver": 10, "gold": 5, "platinum": 1}

    account = db.query(PlatformAccount).filter_by(user_id=user.id, platform=platforms.PLAYSTATION).one()
    assert account.trophy_level == 287


def test_a_second_sync_finds_the_same_game_by_title_id(db):
    """Re-syncing must update the existing row, not create a duplicate."""
    user = make_user(db)
    psn_sync.upsert_title(db, user, _title(playtime_minutes=100))
    db.commit()

    psn_sync.upsert_title(db, user, _title(playtime_minutes=200))
    db.commit()

    assert db.query(Game).count() == 1
    assert db.query(UserGame).count() == 1
    assert db.query(UserGameSource).one().playtime_minutes == 200


def test_a_confirmed_igdb_match_keeps_its_name_on_resync(db):
    """
    Confirmed on a real account: title_stats reports "DEATH STRANDING™" (the
    base game's own name) even for a Director's Cut purchase, because
    Sony's playtime API and IGDB's edition-specific match are two unrelated
    naming sources. Once IGDB has matched a specific edition, PSN's own
    catalog name must not silently override it on every sync.
    """
    from tests.conftest import make_game

    user = make_user(db)
    existing = make_game(db, name="Death Stranding: Director's Cut", igdb_id=152063)
    db.add(GamePlatformRef(game_id=existing.id, platform=platforms.PLAYSTATION, platform_game_id="PPSA00001_00"))
    db.commit()

    psn_sync.upsert_title(db, user, _title(name="DEATH STRANDING™", playtime_minutes=704))
    db.commit()

    assert db.query(Game).one().name == "Death Stranding: Director's Cut"


def test_a_fully_platinumed_game_is_played_not_playing(db):
    """The PSN equivalent of the Xbox plan's concrete check: full completion
    must read as played, not playing."""
    user = make_user(db)
    played = datetime(2026, 8, 20, tzinfo=timezone.utc)

    psn_sync.upsert_title(db, user, _title(
        playtime_minutes=2400, last_played=played,
        trophies_unlocked=19, trophies_total=19,
        points_earned=906, points_total=906,
    ))
    db.commit()

    assert db.query(UserGame).one().status == "played"


class TestConsoleSpecificSources:
    """
    A title's trophy data can report which specific console(s) it was
    played on — real evidence, not a guess (see PSNTitle.consoles' own
    docstring). One UserGameSource per console, not one row collapsing
    both, so a cross-gen title's PS4 and PS5 activity are both visible.
    """

    def test_a_single_console_writes_one_source_with_that_platform(self, db):
        user = make_user(db)

        psn_sync.upsert_title(db, user, _title(consoles=frozenset({platforms.PS5}), playtime_minutes=500))
        db.commit()

        source = db.query(UserGameSource).one()
        assert source.platform == platforms.PS5
        assert source.format == "digital"

    def test_a_cross_gen_title_writes_one_source_per_console(self, db):
        user = make_user(db)

        psn_sync.upsert_title(db, user, _title(
            consoles=frozenset({platforms.PS4, platforms.PS5}), playtime_minutes=1000,
        ))
        db.commit()

        sources = db.query(UserGameSource).all()
        assert {s.platform for s in sources} == {platforms.PS4, platforms.PS5}
        # Both rows describe the same underlying evidence — no reason for
        # one console's row to see different playtime than the other's.
        assert all(s.playtime_minutes == 1000 for s in sources)

    def test_no_console_info_falls_back_to_the_generic_playstation_bucket(self, db):
        """Unchanged behavior for a title trophy data has nothing
        console-specific for — the pre-existing generic path."""
        user = make_user(db)

        psn_sync.upsert_title(db, user, _title(consoles=frozenset()))
        db.commit()


class TestNpCommunicationIdPersistence:
    """np_communication_id is what a per-trophy detail fetch (services/
    achievement_detail.py) needs to call Client.trophies() — platform_
    game_id alone isn't reliable for this, since it holds title_id instead
    whenever both ids are present on a title."""

    def test_np_communication_id_lands_in_platform_extra(self, db):
        user = make_user(db)

        psn_sync.upsert_title(db, user, _title(
            title_id="PPSA00001_00", np_communication_id="NPWR00001_00",
            consoles=frozenset({platforms.PS5}),
        ))
        db.commit()

        source = db.query(UserGameSource).one()
        assert source.platform_game_id == "PPSA00001_00"  # title_id still wins here
        assert source.platform_extra == {"np_communication_id": "NPWR00001_00"}

    def test_no_np_communication_id_leaves_platform_extra_unset(self, db):
        user = make_user(db)

        psn_sync.upsert_title(db, user, _title(title_id="PPSA00001_00", np_communication_id=None))
        db.commit()

        assert db.query(UserGameSource).one().platform_extra is None

        assert db.query(UserGameSource).one().platform == platforms.PLAYSTATION

    def test_a_resync_replaces_a_stale_generic_row_with_the_specific_console(self, db):
        """
        Regression test: a title synced before per-console tracking existed
        left a generic "playstation" row. Once a later sync learns the real
        console, the stale row must be cleaned up — left in place,
        recompute() would sum both rows and double-count playtime.
        """
        user = make_user(db)
        psn_sync.upsert_title(db, user, _title(consoles=frozenset(), playtime_minutes=100))
        db.commit()
        assert db.query(UserGameSource).one().platform == platforms.PLAYSTATION

        psn_sync.upsert_title(db, user, _title(consoles=frozenset({platforms.PS5}), playtime_minutes=100))
        db.commit()

        sources = db.query(UserGameSource).all()
        assert len(sources) == 1
        assert sources[0].platform == platforms.PS5
        assert db.query(UserGame).one().playtime_minutes == 100  # not 200 — no double count

    def test_a_resync_with_still_no_console_info_does_not_touch_the_generic_row(self, db):
        """The stale-row cleanup only fires once a specific console is
        actually learned — a second sync with the same lack of info must
        not delete the only row this title has."""
        user = make_user(db)
        psn_sync.upsert_title(db, user, _title(consoles=frozenset(), playtime_minutes=100))
        db.commit()

        psn_sync.upsert_title(db, user, _title(consoles=frozenset(), playtime_minutes=150))
        db.commit()

        source = db.query(UserGameSource).one()
        assert source.platform == platforms.PLAYSTATION
        assert source.playtime_minutes == 150


class TestHeaderImageFallback:
    """
    IGDB's cover (via enrichment) is preferred when a confident match
    exists; PSN's own image_url only fills a genuine gap, mirroring how
    Xbox's display_image already behaves in xbox_sync.py.
    """

    def test_psns_own_image_fills_a_missing_header(self, db):
        user = make_user(db)

        psn_sync.upsert_title(db, user, _title(image_url="https://psn.example/cover.jpg"))
        db.commit()

        assert db.query(Game).one().header_image == "https://psn.example/cover.jpg"

    def test_an_existing_header_image_is_not_replaced(self, db):
        """Re-syncing must not clobber an image IGDB enrichment already set —
        order of operations (enrich before or after sync) must not matter."""
        user = make_user(db)
        psn_sync.upsert_title(db, user, _title(title_id="1"))
        db.query(Game).one().header_image = "https://images.igdb.com/existing-cover.jpg"
        db.commit()

        psn_sync.upsert_title(db, user, _title(title_id="1", image_url="https://psn.example/cover.jpg"))
        db.commit()

        assert db.query(Game).one().header_image == "https://images.igdb.com/existing-cover.jpg"

    def test_no_psn_image_leaves_header_image_null_not_an_error(self, db):
        user = make_user(db)

        psn_sync.upsert_title(db, user, _title(image_url=None))
        db.commit()

        assert db.query(Game).one().header_image is None


class TestImportLibrary:
    def test_one_bad_title_does_not_abandon_the_rest(self, db, monkeypatch):
        """Same savepoint reasoning as the Xbox import: a failed flush leaves
        the session unusable for every title after it unless isolated."""
        user = make_user(db)
        good_a = _title(title_id="1", name="Good A")
        bad = _title(title_id="2", name="Bad")
        good_b = _title(title_id="3", name="Good B")

        original = psn_sync.upsert_title

        def flaky(db_, user_, title):
            if title.name == "Bad":
                raise RuntimeError("simulated failure")
            return original(db_, user_, title)

        monkeypatch.setattr(psn_sync, "upsert_title", flaky)

        result = psn_sync.import_library(db, user, [good_a, bad, good_b])

        assert result["imported"] == 2
        assert result["failed"] == 1
        assert db.query(Game).count() == 2

    def test_counts_reflect_what_each_title_actually_had(self, db):
        user = make_user(db)
        titles = [
            _title(title_id="1", name="Has Both", playtime_minutes=100, trophies_unlocked=3, trophies_total=10),
            _title(title_id="2", name="Playtime Only", playtime_minutes=50, trophies_total=None),
            _title(title_id="3", name="Trophies Only", playtime_minutes=None, trophies_unlocked=1, trophies_total=5),
        ]

        result = psn_sync.import_library(db, user, titles)

        assert result["imported"] == 3
        assert result["with_playtime"] == 2
        assert result["with_trophies"] == 2

    def test_trophies_total_without_a_matching_unlocked_count_does_not_crash(self, db):
        """
        _apply_trophies always sets both together, but the dataclass doesn't
        enforce that — completion_pct crashed on this exact mismatch before
        it checked trophies_unlocked as well as trophies_total.
        """
        user = make_user(db)
        title = _title(trophies_total=5, trophies_unlocked=None)

        result = psn_sync.import_library(db, user, [title])

        assert result["imported"] == 1
        assert result["failed"] == 0
