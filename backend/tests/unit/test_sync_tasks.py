"""
Unit tests for the scheduled-sync target resolution.

The nightly beat job runs with no arguments, so it has to work out whose
library to sync. That answer comes from the signed-in account in the database —
there is no configured SteamID to fall back to, by design.
"""
from models import User, GameReview, Recommendation
from tasks.sync_tasks import (
    resolve_scheduled_steam_id,
    games_needing_reviews,
    games_needing_steam_features,
    games_needing_embeddings,
    REVIEWS_PER_GAME_TARGET,
)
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


class TestGamesNeedingSteamFeatures:
    """games_needing_steam_features: steam_tags, review_sentiment_score, and
    popularity_score are all computed by enrich_game_features in one pass,
    but the original query only ever checked steam_tags — confirmed live,
    10,115/10,290 games had tags set but no review_sentiment_score at all,
    permanently excluded from ever being reconsidered. The sentiment/
    popularity clauses are deliberately narrower than "field is None" —
    they also require the specific input enrich_game_features needs to
    actually resolve it, so a game that can never get a value doesn't spin
    in place every run (the same failure class already fixed once this
    session for review coverage, see reviews_exhausted_at)."""

    def test_a_never_tagged_game_is_included_regardless_of_other_fields(self, db):
        user = make_user(db)
        game = make_game(db, steam_appid=1, steam_tags=None)
        make_user_game(db, user, game, playtime_minutes=60)

        result = games_needing_steam_features(db, limit=10)

        assert game.id in {g.id for g in result}

    def test_a_fully_enriched_game_is_excluded(self, db):
        user = make_user(db)
        game = make_game(
            db, steam_appid=1, steam_tags=["RPG"],
            review_sentiment_score=0.5, popularity_score=0.5,
        )
        make_user_game(db, user, game, playtime_minutes=60)

        result = games_needing_steam_features(db, limit=10)

        assert game.id not in {g.id for g in result}

    def test_a_tagged_game_missing_sentiment_is_included_when_igdb_rating_exists(self, db):
        user = make_user(db)
        game = make_game(
            db, steam_appid=1, steam_tags=["RPG"], igdb_rating=85.0,
            review_sentiment_score=None, popularity_score=0.5,
        )
        make_user_game(db, user, game, playtime_minutes=60)

        result = games_needing_steam_features(db, limit=10)

        assert game.id in {g.id for g in result}

    def test_a_tagged_game_missing_sentiment_is_included_when_real_reviews_exist(self, db):
        """Even with no IGDB rating, real ingested reviews are enough to
        compute sentiment — enrich_game_features prefers them over the
        IGDB-rating proxy anyway."""
        user = make_user(db)
        game = make_game(
            db, steam_appid=1, steam_tags=["RPG"], igdb_rating=None,
            review_sentiment_score=None, popularity_score=0.5,
        )
        make_user_game(db, user, game, playtime_minutes=60)
        db.add(GameReview(steam_appid=1, game_name=game.name, review_id="r1", review_text="Good", voted_up=True))
        db.commit()

        result = games_needing_steam_features(db, limit=10)

        assert game.id in {g.id for g in result}

    def test_a_tagged_game_missing_sentiment_with_no_path_to_it_is_excluded(self, db):
        """No IGDB rating and no ingested reviews — sentiment can never be
        computed right now. Re-selecting this game every run would burn
        the whole hourly batch on it forever instead of reaching games
        that could actually resolve, exactly the bug reviews_exhausted_at
        fixed for review coverage."""
        user = make_user(db)
        game = make_game(
            db, steam_appid=1, steam_tags=["RPG"], igdb_rating=None,
            review_sentiment_score=None, popularity_score=0.5,
        )
        make_user_game(db, user, game, playtime_minutes=60)

        result = games_needing_steam_features(db, limit=10)

        assert game.id not in {g.id for g in result}

    def test_a_console_only_game_missing_sentiment_is_excluded(self, db):
        """No steam_appid means enrich_game_features can never compute
        sentiment for this row at all (it returns early) — including it
        here would spin forever."""
        user = make_user(db)
        game = make_game(
            db, steam_appid=None, steam_tags=["RPG"], igdb_rating=85.0,
            review_sentiment_score=None, popularity_score=0.5,
        )
        make_user_game(db, user, game, playtime_minutes=60)

        result = games_needing_steam_features(db, limit=10)

        assert game.id not in {g.id for g in result}

    def test_a_tagged_game_missing_popularity_is_included_when_rating_count_exists(self, db):
        user = make_user(db)
        game = make_game(
            db, steam_appid=1, steam_tags=["RPG"], igdb_rating_count=500,
            review_sentiment_score=0.5, popularity_score=None,
        )
        make_user_game(db, user, game, playtime_minutes=60)

        result = games_needing_steam_features(db, limit=10)

        assert game.id in {g.id for g in result}

    def test_a_tagged_game_missing_popularity_with_no_rating_count_is_excluded(self, db):
        user = make_user(db)
        game = make_game(
            db, steam_appid=1, steam_tags=["RPG"], igdb_rating_count=None,
            review_sentiment_score=0.5, popularity_score=None,
        )
        make_user_game(db, user, game, playtime_minutes=60)

        result = games_needing_steam_features(db, limit=10)

        assert game.id not in {g.id for g in result}

    def test_a_console_only_game_missing_popularity_is_excluded(self, db):
        """Same reasoning as the sentiment guard above: enrich_game_features
        never touches popularity_score for a game with no steam_appid (it
        returns early). Without this guard, such a game satisfies this
        clause forever and keeps re-winning the query's limit — confirmed
        live, 9,814 of 9,959 untagged catalog games have no steam_appid
        but do have an igdb_rating_count, so this crowds out real progress
        on the actual backlog, not a rare corner case."""
        user = make_user(db)
        game = make_game(
            db, steam_appid=None, steam_tags=["RPG"], igdb_rating_count=500,
            review_sentiment_score=0.5, popularity_score=None,
        )
        make_user_game(db, user, game, playtime_minutes=60)

        result = games_needing_steam_features(db, limit=10)

        assert game.id not in {g.id for g in result}

    def test_library_games_are_prioritized_over_catalog_games(self, db):
        user = make_user(db)
        library_game = make_game(db, steam_appid=1, name="Owned", steam_tags=None)
        make_user_game(db, user, library_game, playtime_minutes=60)
        make_game(db, steam_appid=2, name="Catalog only", steam_tags=None)

        result = games_needing_steam_features(db, limit=1)

        assert [g.id for g in result] == [library_game.id]

    def test_catalog_games_fill_whatever_is_left_of_the_batch(self, db):
        user = make_user(db)
        library_game = make_game(db, steam_appid=1, name="Owned", steam_tags=None)
        make_user_game(db, user, library_game, playtime_minutes=60)
        catalog_game = make_game(db, steam_appid=2, name="Catalog only", steam_tags=None)

        result = games_needing_steam_features(db, limit=2)

        assert {g.id for g in result} == {library_game.id, catalog_game.id}

    def test_catalog_game_without_a_steam_appid_is_still_included(self, db):
        """Confirmed live: of 9,993 catalog games, only 34 had a steam_appid
        at all — the catalog tier used to require one, which meant the
        other 9,959 (the entire point of a catalog tag backfill) could
        never be selected, forever, regardless of how many times this task
        ran. enrich_game_features' name-resolution fallback (the same one
        the library tier already relies on for console-only entries) needs
        this game to actually reach it.

        steam_tags is deliberately left unspecified here rather than
        passed as `steam_tags=None` — SQLite's JSON polyfill for the
        ARRAY column under test serializes an explicitly-assigned Python
        None as the JSON literal "null", not SQL NULL, so `Game.steam_
        tags.is_(None)` doesn't reliably match an explicit assignment;
        leaving the column untouched (its real default) avoids that
        test-harness-only quirk (confirmed fine against real Postgres)
        without weakening what this test actually proves."""
        user = make_user(db)
        library_game = make_game(db, steam_appid=1, name="Owned", steam_tags=["RPG"])
        make_user_game(db, user, library_game, playtime_minutes=60)
        catalog_no_appid = make_game(db, steam_appid=None, name="Catalog, no Steam link")

        result = games_needing_steam_features(db, limit=10)

        assert catalog_no_appid.id in {g.id for g in result}

    def test_catalog_games_require_igdb_enrichment(self, db):
        user = make_user(db)
        library_game = make_game(db, steam_appid=1, name="Owned", steam_tags=None)
        make_user_game(db, user, library_game, playtime_minutes=60)
        not_igdb_enriched = make_game(
            db, steam_appid=2, name="Catalog only", steam_tags=None, igdb_enriched_at=None,
        )

        result = games_needing_steam_features(db, limit=2)

        assert not_igdb_enriched.id not in {g.id for g in result}


class TestGamesNeedingEmbeddings:
    """games_needing_embeddings: library games first, then recently
    recommended, then general catalog. The catalog tier is new — this
    task's docstring claimed a "then catalog" priority from the start,
    but nothing ever queried past library+recommended, so a catalog
    game with no library/recommendation link never got a persisted
    embedding at all unless/until it was recommended to a user first."""

    def test_a_library_game_missing_an_embedding_is_included(self, db):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        make_user_game(db, user, game, playtime_minutes=60)

        result = games_needing_embeddings(db, limit=10)

        assert game.id in {g.id for g in result["library"]}

    def test_a_game_with_an_embedding_already_is_excluded_everywhere(self, db):
        from datetime import datetime, timezone

        user = make_user(db)
        game = make_game(
            db, steam_appid=1, metadata_embedding=b"\x00" * 4,
            metadata_embedded_at=datetime.now(timezone.utc),
        )
        make_user_game(db, user, game, playtime_minutes=60)

        result = games_needing_embeddings(db, limit=10)

        all_ids = {g.id for tier in result.values() for g in tier}
        assert game.id not in all_ids

    def test_a_game_with_a_failed_but_attempted_embedding_is_excluded(self, db):
        """Confirmed live: enrich_game_embedding returning False (insufficient
        metadata) with no marker set meant games_needing_embeddings' filter
        on metadata_embedding alone kept re-selecting the exact same
        unresolvable games every run, forever — 1.7M+ re-processed with
        only 151 genuinely new embeddings in one real backfill attempt.
        metadata_embedded_at is now set on failure too, and this is what
        the query filters on."""
        from datetime import datetime, timezone

        user = make_user(db)
        game = make_game(
            db, steam_appid=1, metadata_embedding=None,
            metadata_embedded_at=datetime.now(timezone.utc),
        )
        make_user_game(db, user, game, playtime_minutes=60)

        result = games_needing_embeddings(db, limit=10)

        all_ids = {g.id for tier in result.values() for g in tier}
        assert game.id not in all_ids

    def test_a_recommended_game_fills_the_batch_after_library(self, db):
        user = make_user(db)
        library_game = make_game(db, steam_appid=1, name="Owned")
        make_user_game(db, user, library_game, playtime_minutes=60)
        recommended_game = make_game(db, steam_appid=2, name="Recommended")
        db.add(Recommendation(user_id=user.id, game_id=recommended_game.id))
        db.commit()

        result = games_needing_embeddings(db, limit=2)

        assert library_game.id in {g.id for g in result["library"]}
        assert recommended_game.id in {g.id for g in result["recommended"]}

    def test_a_catalog_game_with_no_library_or_recommendation_link_is_still_included(self, db):
        """The actual gap this fixes: previously, only library+recommended
        games were ever queried, so a plain catalog game could sit at
        metadata_embedding=None forever unless a user happened to be
        recommended it first."""
        catalog_game = make_game(db, steam_appid=1, name="Catalog only")

        result = games_needing_embeddings(db, limit=10)

        assert catalog_game.id in {g.id for g in result["catalog"]}

    def test_catalog_games_require_igdb_enrichment(self, db):
        not_igdb_enriched = make_game(db, steam_appid=1, name="Unenriched", igdb_enriched_at=None)

        result = games_needing_embeddings(db, limit=10)

        assert not_igdb_enriched.id not in {g.id for g in result["catalog"]}

    def test_a_game_never_appears_twice_across_tiers(self, db):
        """A game that's both owned AND recently recommended must only
        fill one tier's slot, from whichever tier finds it first."""
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        make_user_game(db, user, game, playtime_minutes=60)
        db.add(Recommendation(user_id=user.id, game_id=game.id))
        db.commit()

        result = games_needing_embeddings(db, limit=10)

        all_ids = [g.id for tier in result.values() for g in tier]
        assert all_ids.count(game.id) == 1

    def test_catalog_tier_excludes_ids_already_selected_by_earlier_tiers(self, db):
        """Without excluding already-picked ids, an unfiltered catalog
        query could re-select the same library game a second time
        instead of reaching a genuinely new catalog one — the same bug
        class games_needing_steam_features' catalog tier already guards
        against."""
        user = make_user(db)
        library_game = make_game(db, steam_appid=1, name="Owned")
        make_user_game(db, user, library_game, playtime_minutes=60)
        catalog_game = make_game(db, steam_appid=2, name="Catalog only")

        result = games_needing_embeddings(db, limit=2)

        assert {g.id for g in result["library"]} == {library_game.id}
        assert {g.id for g in result["catalog"]} == {catalog_game.id}

    def test_limit_is_respected_across_all_tiers_combined(self, db):
        user = make_user(db)
        library_game = make_game(db, steam_appid=1, name="Owned")
        make_user_game(db, user, library_game, playtime_minutes=60)
        for i in range(5):
            make_game(db, steam_appid=100 + i, name=f"Catalog {i}")

        result = games_needing_embeddings(db, limit=3)

        total = sum(len(tier) for tier in result.values())
        assert total == 3
