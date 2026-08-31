"""
Unit tests for the scheduled-sync target resolution.

The nightly beat job runs with no arguments, so it has to work out whose
library to sync. That answer comes from the signed-in account in the database —
there is no configured SteamID to fall back to, by design.
"""
from models import User, GameReview, Recommendation
from tasks.sync_tasks import resolve_scheduled_steam_id, games_needing_reviews, REVIEWS_PER_GAME_TARGET
from tests.conftest import make_user, make_game, make_user_game


def test_returns_none_when_no_account_exists(db):
    assert resolve_scheduled_steam_id() is None


def test_returns_the_signed_in_account(db):
    make_user(db, steam_id="76561198010384944", name="Player")

    assert resolve_scheduled_steam_id() == "76561198010384944"


def test_returns_the_first_account_when_several_exist(db):
    """Single-user app; if extra rows ever appear, pick deterministically."""
    make_user(db, steam_id="76561198000000001", name="First")
    make_user(db, steam_id="76561198000000002", name="Second")

    assert resolve_scheduled_steam_id() == "76561198000000001"


# Note: sync_library_task itself is not called here — conftest stubs Celery with
# a MagicMock, so the decorated task is not the real function. Its guard is a
# direct branch on resolve_scheduled_steam_id(), covered above.


class TestGamesNeedingReviews:
    """games_needing_reviews: library games first, then recently
    recommended, then general catalog — extracted out of
    enrich_reviews_task specifically so this prioritization is directly
    testable without needing a real Celery/SessionLocal setup."""

    def test_a_library_game_with_no_reviews_is_included(self, db):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        make_user_game(db, user, game, playtime_minutes=60)

        result = games_needing_reviews(db, limit=10)

        assert game.id in {g.id for g in result}

    def test_a_reviews_exhausted_game_is_excluded_even_with_few_reviews(self, db):
        """Steam genuinely has fewer than REVIEWS_PER_GAME_TARGET reviews
        for some real, small/niche owned titles — without this exclusion,
        such a game's count can never reach the target, so it gets
        re-selected by every single future run forever. Confirmed live: a
        backfill spun on the same ~21 such games for hundreds of
        consecutive attempts without ever reaching the rest of the library."""
        from datetime import datetime, timezone

        user = make_user(db)
        game = make_game(db, steam_appid=1)
        make_user_game(db, user, game, playtime_minutes=60)
        db.add(GameReview(steam_appid=1, game_name=game.name, review_id="r1", review_text="Good", voted_up=True))
        game.reviews_exhausted_at = datetime.now(timezone.utc)
        db.commit()

        result = games_needing_reviews(db, limit=10)

        assert game.id not in {g.id for g in result}

    def test_a_game_with_enough_reviews_is_excluded(self, db):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        make_user_game(db, user, game, playtime_minutes=60)
        for i in range(REVIEWS_PER_GAME_TARGET):
            db.add(GameReview(
                steam_appid=1, game_name=game.name, review_id=str(i),
                review_text="Good", voted_up=True,
            ))
        db.commit()

        result = games_needing_reviews(db, limit=10)

        assert game.id not in {g.id for g in result}

    def test_a_game_with_no_steam_appid_is_excluded(self, db):
        user = make_user(db)
        game = make_game(db, steam_appid=None)
        make_user_game(db, user, game, playtime_minutes=60)

        result = games_needing_reviews(db, limit=10)

        assert game.id not in {g.id for g in result}

    def test_library_games_are_prioritized_over_catalog_games(self, db):
        """Confirmed live: at 12 games/hour against a ~10k-game catalog, an
        undifferentiated order left a title the user actually asked about
        with zero reviews weeks after it was added — nothing but ordering
        stood between it and real review coverage."""
        user = make_user(db)
        library_game = make_game(db, steam_appid=1, name="Owned")
        make_user_game(db, user, library_game, playtime_minutes=60)
        catalog_game = make_game(db, steam_appid=2, name="Catalog only")

        result = games_needing_reviews(db, limit=1)

        assert [g.id for g in result] == [library_game.id]

    def test_recommended_games_fill_the_batch_after_library_games(self, db):
        user = make_user(db)
        library_game = make_game(db, steam_appid=1, name="Owned")
        make_user_game(db, user, library_game, playtime_minutes=60)
        recommended_game = make_game(db, steam_appid=2, name="Recommended")
        db.add(Recommendation(user_id=user.id, game_id=recommended_game.id))
        catalog_game = make_game(db, steam_appid=3, name="Catalog only")
        db.commit()

        result = games_needing_reviews(db, limit=2)

        assert {g.id for g in result} == {library_game.id, recommended_game.id}

    def test_catalog_games_fill_whatever_is_left_of_the_batch(self, db):
        user = make_user(db)
        library_game = make_game(db, steam_appid=1, name="Owned")
        make_user_game(db, user, library_game, playtime_minutes=60)
        catalog_game = make_game(db, steam_appid=2, name="Catalog only")

        result = games_needing_reviews(db, limit=2)

        assert {g.id for g in result} == {library_game.id, catalog_game.id}

    def test_a_game_never_appears_twice_across_priority_tiers(self, db):
        """A game that's both owned AND recently recommended must only fill
        one batch slot, from whichever tier finds it first."""
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        make_user_game(db, user, game, playtime_minutes=60)
        db.add(Recommendation(user_id=user.id, game_id=game.id))
        db.commit()

        result = games_needing_reviews(db, limit=10)

        assert [g.id for g in result].count(game.id) == 1
