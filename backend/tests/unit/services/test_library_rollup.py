"""
upsert_source's format-aware find-or-create behavior.

format is an independent axis from platform (see UserGameSource.format's
own docstring) — the same platform can hold a digital row and a physical
row side by side, and each must update in place on a repeat call rather
than creating duplicates or colliding with the other format.
"""
from models import UserGame, UserGameSource
from services import library_rollup
from tests.conftest import make_game, make_user, make_user_game


def _user_game(db):
    user = make_user(db)
    game = make_game(db)
    return make_user_game(db, user, game)


def test_defaults_to_digital_when_format_is_not_passed(db):
    user_game = _user_game(db)

    library_rollup.upsert_source(db, user_game, "ps5", playtime_minutes=10)

    source = db.query(UserGameSource).one()
    assert source.platform == "ps5"
    assert source.format == "digital"


def test_a_physical_and_digital_copy_on_the_same_platform_are_two_rows(db):
    user_game = _user_game(db)

    library_rollup.upsert_source(db, user_game, "ps4", format="digital", playtime_minutes=5)
    library_rollup.upsert_source(db, user_game, "ps4", format="physical", playtime_minutes=20)

    sources = db.query(UserGameSource).filter(UserGameSource.user_game_id == user_game.id).all()
    assert len(sources) == 2
    by_format = {s.format: s.playtime_minutes for s in sources}
    assert by_format == {"digital": 5, "physical": 20}


def test_a_repeat_call_with_the_same_platform_and_format_updates_in_place(db):
    user_game = _user_game(db)

    library_rollup.upsert_source(db, user_game, "ps5", format="physical", playtime_minutes=5)
    library_rollup.upsert_source(db, user_game, "ps5", format="physical", playtime_minutes=15)

    source = db.query(UserGameSource).filter(UserGameSource.user_game_id == user_game.id).one()
    assert source.playtime_minutes == 15


class TestExternalIdTakesPriorityOverFormat:
    """
    format is only a stand-in dedup key for a manual, ID-less add — real
    evidence from a platform (its own external id for the title) is a
    stronger signal that two calls describe the same real save/achievement
    list, regardless of which format label either one carries. Without
    this, hand-correcting a synced row's format (there being no way for a
    sync itself to know or report physical vs. digital) orphans it from
    its own id: the next sync, still reporting the format it always
    defaults to, would find no row there and create a second one — same
    id, same real progress, counted twice by recompute()'s sum.
    """

    def test_a_sync_updates_the_existing_row_by_id_even_after_its_format_was_hand_corrected(self, db):
        user_game = _user_game(db)

        library_rollup.upsert_source(
            db, user_game, "ps5", platform_game_id="EXTERNAL-1",
            achievements_unlocked=5, achievements_total=20,
        )
        # A manual format correction mutates the row in place — same id,
        # only the format column changes (see api/library.py's
        # update_source_format, which never goes through upsert_source).
        source = db.query(UserGameSource).filter(UserGameSource.user_game_id == user_game.id).one()
        source.format = "physical"
        db.commit()

        library_rollup.upsert_source(
            db, user_game, "ps5", platform_game_id="EXTERNAL-1",
            achievements_unlocked=8, achievements_total=20,
        )

        sources = db.query(UserGameSource).filter(UserGameSource.user_game_id == user_game.id).all()
        assert len(sources) == 1
        assert sources[0].format == "physical"  # the correction survives the sync
        assert sources[0].achievements_unlocked == 8  # the sync's own update lands on it

    def test_recompute_no_longer_doubles_achievements_after_a_format_correction(self, db):
        user_game = _user_game(db)

        library_rollup.upsert_source(
            db, user_game, "ps5", platform_game_id="EXTERNAL-1",
            achievements_unlocked=5, achievements_total=20, completion_pct=25.0,
        )
        source = db.query(UserGameSource).filter(UserGameSource.user_game_id == user_game.id).one()
        source.format = "physical"
        db.commit()

        library_rollup.upsert_source(
            db, user_game, "ps5", platform_game_id="EXTERNAL-1",
            achievements_unlocked=8, achievements_total=20, completion_pct=40.0,
        )
        library_rollup.recompute(db, user_game)

        assert user_game.achievement_count == 20
        assert user_game.achievement_unlocked == 8

    def test_a_new_id_at_an_existing_platform_and_format_slot_updates_that_row(self, db):
        """(user_game_id, platform, format) is itself unique at the database
        level — this slot can only ever hold one row, so a differing id
        found only via the (platform, format) fallback replaces the one
        already there rather than raising or being silently dropped."""
        user_game = _user_game(db)

        library_rollup.upsert_source(db, user_game, "ps5", platform_game_id="EXTERNAL-1", playtime_minutes=5)
        library_rollup.upsert_source(db, user_game, "ps5", platform_game_id="EXTERNAL-2", playtime_minutes=20)

        sources = db.query(UserGameSource).filter(UserGameSource.user_game_id == user_game.id).all()
        assert len(sources) == 1
        assert sources[0].platform_game_id == "EXTERNAL-2"
        assert sources[0].playtime_minutes == 20

    def test_a_repeat_sync_with_the_same_id_updates_in_place_as_before(self, db):
        user_game = _user_game(db)

        library_rollup.upsert_source(db, user_game, "xbox", platform_game_id="EXTERNAL-1", playtime_minutes=5)
        library_rollup.upsert_source(db, user_game, "xbox", platform_game_id="EXTERNAL-1", playtime_minutes=15)

        source = db.query(UserGameSource).filter(UserGameSource.user_game_id == user_game.id).one()
        assert source.playtime_minutes == 15

    def test_an_id_less_manual_add_still_lands_in_its_own_row_alongside_a_synced_one(self, db):
        """The existing physical/digital-as-two-rows behavior is for the
        genuinely ambiguous, ID-less manual case — it must be unchanged
        when no external id is involved at all."""
        user_game = _user_game(db)

        library_rollup.upsert_source(
            db, user_game, "ps5", platform_game_id="EXTERNAL-1", format="digital", playtime_minutes=5,
        )
        library_rollup.upsert_source(db, user_game, "ps5", format="physical", playtime_minutes=20)

        sources = db.query(UserGameSource).filter(UserGameSource.user_game_id == user_game.id).all()
        assert len(sources) == 2
