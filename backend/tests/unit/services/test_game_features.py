"""
Unit tests for game feature extraction service (Phase 0A).
"""

import httpx
import pytest
import respx
from sqlalchemy.orm import Session

from tests.conftest import make_game
from services import game_features
from services.rate_limiter import Lane, RateLimitTimeout
from services.game_features import (
    calculate_popularity_score,
    calculate_sentiment_score,
    extract_steam_tags,
    resolve_steam_appid_by_name,
    fetch_steam_appdetails,
    enrich_game_features,
    real_review_vote_counts,
    _normalize_edition_suffix,
)


@pytest.fixture(autouse=True)
def _no_real_retry_wait(monkeypatch):
    """A retry waits for its backoff; nothing here waits for real."""
    monkeypatch.setattr("services.store_calls._sleep", lambda seconds: None)


class TestRateLimitBuckets:
    """
    extract_steam_tags and resolve_steam_appid_by_name share a host
    (store.steampowered.com serves both storesearch and, via SteamSpy,
    tag data) and must draw from the buckets that host's real limiter
    guards — not from two independently-throttled, uncoordinated call
    sites like before this module existed.
    """

    def test_extract_steam_tags_acquires_the_steamspy_bucket(self, monkeypatch):
        calls = []
        monkeypatch.setattr("services.store_calls.acquire", lambda *a, **k: calls.append((a, k)))
        with respx.mock:
            respx.get("https://steamspy.com/api.php").mock(
                return_value=httpx.Response(200, json={"tags": {"Roguelike": 10}})
            )
            extract_steam_tags(1245620, lane=Lane.INTERACTIVE)

        assert len(calls) == 1
        args, kwargs = calls[0]
        assert args[1] == "steamspy"
        assert kwargs["lane"] is Lane.INTERACTIVE

    def test_resolve_steam_appid_by_name_acquires_the_steam_store_bucket(self, monkeypatch):
        calls = []
        monkeypatch.setattr("services.store_calls.acquire", lambda *a, **k: calls.append((a, k)))
        with respx.mock:
            respx.get("https://store.steampowered.com/api/storesearch").mock(
                return_value=httpx.Response(200, json={"items": []})
            )
            resolve_steam_appid_by_name("Some Game", lane=Lane.INTERACTIVE)

        assert len(calls) == 1
        args, kwargs = calls[0]
        assert args[1] == "steam_store"
        assert kwargs["lane"] is Lane.INTERACTIVE

    def test_extract_steam_tags_reraises_rate_limit_timeout_instead_of_swallowing_it(self, monkeypatch):
        """
        A timeout must NOT be treated the same as "asked SteamSpy, got
        nothing" — enrich_game_features stamps `[]` on that outcome, which
        would permanently mark a merely-rate-limited game as checked.
        """
        def _raise(*a, **k):
            raise RateLimitTimeout("no budget")
        monkeypatch.setattr("services.store_calls.acquire", _raise)

        with pytest.raises(RateLimitTimeout):
            extract_steam_tags(1245620)

    def test_resolve_steam_appid_by_name_reraises_rate_limit_timeout(self, monkeypatch):
        def _raise(*a, **k):
            raise RateLimitTimeout("no budget")
        monkeypatch.setattr("services.store_calls.acquire", _raise)

        with pytest.raises(RateLimitTimeout):
            resolve_steam_appid_by_name("Some Game")

    def test_fetch_steam_appdetails_acquires_the_steam_store_bucket_too(self, monkeypatch):
        """Same host as storesearch above — must draw from the same
        shared bucket, not an independent one."""
        calls = []
        monkeypatch.setattr("services.store_calls.acquire", lambda *a, **k: calls.append((a, k)))
        with respx.mock:
            respx.get("https://store.steampowered.com/api/appdetails").mock(
                return_value=httpx.Response(200, json={"1245620": {"success": False}})
            )
            fetch_steam_appdetails(1245620, lane=Lane.INTERACTIVE)

        assert len(calls) == 1
        args, kwargs = calls[0]
        assert args[1] == "steam_store"
        assert kwargs["lane"] is Lane.INTERACTIVE


class TestExtractSteamTags:
    """extract_steam_tags pulls real community tags (Souls-like, Roguelike,
    Difficult, ...) from SteamSpy — Steam's own appdetails API only exposes
    generic categories/genres with no mechanic/difficulty signal."""

    def test_returns_tags_sorted_by_vote_count(self):
        with respx.mock:
            respx.get("https://steamspy.com/api.php").mock(
                return_value=httpx.Response(200, json={
                    "tags": {"Souls-like": 500, "Difficult": 1200, "Dark Fantasy": 300},
                })
            )
            tags = extract_steam_tags(1245620)
        assert tags == ["Difficult", "Souls-like", "Dark Fantasy"]

    def test_caps_at_twelve_tags(self):
        with respx.mock:
            respx.get("https://steamspy.com/api.php").mock(
                return_value=httpx.Response(200, json={
                    "tags": {f"Tag{i}": 100 - i for i in range(20)},
                })
            )
            tags = extract_steam_tags(1245620)
        assert len(tags) == 12
        assert tags[0] == "Tag0"  # highest vote count first

    def test_returns_none_when_no_tags_present(self):
        with respx.mock:
            respx.get("https://steamspy.com/api.php").mock(
                return_value=httpx.Response(200, json={"tags": []})
            )
            tags = extract_steam_tags(1245620)
        assert tags is None

    def test_a_missing_game_is_none(self):
        with respx.mock:
            respx.get("https://steamspy.com/api.php").mock(return_value=httpx.Response(404))
            tags = extract_steam_tags(1245620)
        assert tags is None

    def test_a_failing_service_is_held_back_not_none(self):
        # None is stored as "checked, no tags"; a failure must leave the game unchecked.
        with respx.mock:
            respx.get("https://steamspy.com/api.php").mock(side_effect=httpx.ConnectError("down"))
            with pytest.raises(RateLimitTimeout):
                extract_steam_tags(1245620)


class TestPopularityScore:
    """Test popularity score calculation."""

    def test_none_review_count_returns_none(self):
        """None means "no input to compute from" — genuinely unknown."""
        assert calculate_popularity_score(None) is None

    def test_zero_review_count_returns_zero(self):
        """0 is a real, known value (zero ratings), not a missing one —
        must return a real 0.0, not None. Regression: returning None here
        made games_needing_steam_features's `popularity_score IS NULL`
        clause treat an igdb_rating_count=0 game as "never attempted"
        forever, since 0.0 could never be computed to clear it — a real
        infinite-loop bug during an early catalog backfill."""
        assert calculate_popularity_score(0) == 0.0

    def test_negative_review_count_returns_zero(self):
        assert calculate_popularity_score(-10) == 0.0

    def test_small_review_count(self):
        score = calculate_popularity_score(100)
        assert score is not None
        assert 0.0 <= score <= 1.0
        assert score < 0.4

    def test_medium_review_count(self):
        score = calculate_popularity_score(10_000)
        assert score is not None
        assert 0.0 <= score <= 1.0
        assert 0.3 < score < 0.8

    def test_large_review_count(self):
        score = calculate_popularity_score(500_000)
        assert score is not None
        assert score == 1.0

    def test_very_large_review_count_capped_at_one(self):
        score = calculate_popularity_score(1_000_000)
        assert score == 1.0


class TestSentimentScore:
    """Test review sentiment score calculation."""

    def test_none_reviews_returns_none(self):
        assert calculate_sentiment_score(None, 100) is None
        assert calculate_sentiment_score(100, None) is None
        assert calculate_sentiment_score(None, None) is None

    def test_zero_total_reviews_returns_none(self):
        assert calculate_sentiment_score(0, 0) is None

    def test_all_positive(self):
        score = calculate_sentiment_score(100, 0)
        assert score == 1.0

    def test_all_negative(self):
        score = calculate_sentiment_score(0, 100)
        assert score == -1.0

    def test_balanced_reviews(self):
        score = calculate_sentiment_score(50, 50)
        assert score == 0.0

    def test_mostly_positive(self):
        score = calculate_sentiment_score(90, 10)
        assert score == pytest.approx(0.80, abs=0.01)

    def test_mostly_negative(self):
        score = calculate_sentiment_score(30, 70)
        assert score == pytest.approx(-0.40, abs=0.01)

    def test_score_range(self):
        score = calculate_sentiment_score(75, 25)
        assert -1.0 <= score <= 1.0


class TestNormalizeEditionSuffix:
    def test_strips_a_colon_edition_suffix(self):
        assert _normalize_edition_suffix("Cyberpunk 2077: Ultimate Edition") == "cyberpunk 2077"

    def test_strips_a_dash_edition_suffix(self):
        assert _normalize_edition_suffix("Death Stranding - Director's Cut") == "death stranding"

    def test_leaves_a_plain_title_unchanged(self):
        assert _normalize_edition_suffix("Elden Ring") == "elden ring"

    def test_does_not_strip_a_colon_subtitle_that_is_not_an_edition(self):
        """The whole reason this is a word-matched regex, not a bare colon
        split — a subtitle like "Nightreign" names a different game."""
        assert _normalize_edition_suffix("Elden Ring: Nightreign") == "elden ring: nightreign"

    def test_recognizes_goty_and_deluxe_and_remastered(self):
        assert _normalize_edition_suffix("Some Game: GOTY Edition") == "some game"
        assert _normalize_edition_suffix("Some Game: Deluxe Edition") == "some game"
        assert _normalize_edition_suffix("Some Game: Remastered") == "some game"


class TestResolveSteamAppidByName:
    """Tag lookup only — never used to imply Steam ownership. Requires an
    exact (case-insensitive) name match to avoid attaching a sequel's or
    demo's tags to the wrong game."""

    def test_returns_appid_for_exact_match(self):
        with respx.mock:
            respx.get("https://store.steampowered.com/api/storesearch").mock(
                return_value=httpx.Response(200, json={
                    "items": [{"name": "ELDEN RING", "id": 1245620}],
                })
            )
            appid = resolve_steam_appid_by_name("ELDEN RING")
        assert appid == 1245620

    def test_finds_a_match_ranked_below_the_top_result(self):
        """Steam's own relevance ranking sometimes puts a sequel above the
        actual title searched for — the real production case: searching
        "Death Stranding" ranks "Death Stranding 2: On the Beach" first,
        with the original further down the results."""
        with respx.mock:
            respx.get("https://store.steampowered.com/api/storesearch").mock(
                return_value=httpx.Response(200, json={
                    "items": [
                        {"name": "Death Stranding 2: On the Beach", "id": 3280350},
                        {"name": "Death Stranding Director's Cut", "id": 1850570},
                    ],
                })
            )
            appid = resolve_steam_appid_by_name("Death Stranding")
        assert appid == 1850570

    def test_match_is_case_insensitive(self):
        with respx.mock:
            respx.get("https://store.steampowered.com/api/storesearch").mock(
                return_value=httpx.Response(200, json={
                    "items": [{"name": "ELDEN RING", "id": 1245620}],
                })
            )
            appid = resolve_steam_appid_by_name("Elden Ring")
        assert appid == 1245620

    def test_rejects_a_near_neighbor_that_is_not_an_exact_match(self):
        with respx.mock:
            respx.get("https://store.steampowered.com/api/storesearch").mock(
                return_value=httpx.Response(200, json={
                    "items": [{"name": "ELDEN RING NIGHTREIGN", "id": 2622380}],
                })
            )
            appid = resolve_steam_appid_by_name("Elden Ring")
        assert appid is None

    def test_matches_when_the_query_has_a_colon_edition_suffix_steam_lacks(self):
        """A console library often names an edition-bundled release e.g.
        "Cyberpunk 2077: Ultimate Edition" while Steam lists the base game
        plainly — the base title should still resolve."""
        with respx.mock:
            respx.get("https://store.steampowered.com/api/storesearch").mock(
                return_value=httpx.Response(200, json={
                    "items": [{"name": "Cyberpunk 2077", "id": 1091500}],
                })
            )
            appid = resolve_steam_appid_by_name("Cyberpunk 2077: Ultimate Edition")
        assert appid == 1091500

    def test_matches_when_steam_has_a_dash_edition_suffix_the_query_lacks(self):
        with respx.mock:
            respx.get("https://store.steampowered.com/api/storesearch").mock(
                return_value=httpx.Response(200, json={
                    "items": [{"name": "Death Stranding - Director's Cut", "id": 1850570}],
                })
            )
            appid = resolve_steam_appid_by_name("Death Stranding")
        assert appid == 1850570

    def test_does_not_treat_a_distinct_subtitle_as_an_edition(self):
        """Elden Ring: Nightreign is a genuinely separate game, not an
        edition of Elden Ring — normalization must not collapse the two."""
        with respx.mock:
            respx.get("https://store.steampowered.com/api/storesearch").mock(
                return_value=httpx.Response(200, json={
                    "items": [{"name": "Elden Ring: Nightreign", "id": 2622380}],
                })
            )
            appid = resolve_steam_appid_by_name("Elden Ring")
        assert appid is None

    def test_returns_none_for_no_results(self):
        with respx.mock:
            respx.get("https://store.steampowered.com/api/storesearch").mock(
                return_value=httpx.Response(200, json={"items": []})
            )
            appid = resolve_steam_appid_by_name("A Game That Doesn't Exist")
        assert appid is None

    def test_a_failing_service_is_held_back_not_none(self):
        with respx.mock:
            respx.get("https://store.steampowered.com/api/storesearch").mock(
                side_effect=httpx.ConnectError("down")
            )
            with pytest.raises(RateLimitTimeout):
                resolve_steam_appid_by_name("Elden Ring")


class TestFetchSteamAppdetails:
    """
    Looks up any Steam app by id via the public storefront, regardless of
    whether the current user owns it — for a game identified by a pasted
    store link but owned on a different platform, where the owned-games
    API (used by resolve_steam_appid_by_name's neighbor, a real Steam
    sync) has nothing to offer at all.
    """

    def test_returns_name_and_header_image_on_success(self):
        with respx.mock:
            respx.get("https://store.steampowered.com/api/appdetails").mock(
                return_value=httpx.Response(200, json={
                    "1245620": {
                        "success": True,
                        "data": {"name": "ELDEN RING", "header_image": "https://x/header.jpg"},
                    },
                })
            )
            details = fetch_steam_appdetails(1245620)
        assert details == {"name": "ELDEN RING", "header_image": "https://x/header.jpg"}

    def test_returns_none_when_steam_reports_success_false(self):
        """A delisted or region-unavailable appid — Steam's own signal
        that there's nothing usable here, not a network failure."""
        with respx.mock:
            respx.get("https://store.steampowered.com/api/appdetails").mock(
                return_value=httpx.Response(200, json={"999999999": {"success": False}})
            )
            details = fetch_steam_appdetails(999999999)
        assert details is None

    def test_returns_none_when_the_appid_key_is_entirely_missing(self):
        with respx.mock:
            respx.get("https://store.steampowered.com/api/appdetails").mock(
                return_value=httpx.Response(200, json={})
            )
            details = fetch_steam_appdetails(1245620)
        assert details is None

    def test_a_failing_service_is_held_back_not_none(self):
        with respx.mock:
            respx.get("https://store.steampowered.com/api/appdetails").mock(
                side_effect=httpx.ConnectError("down")
            )
            with pytest.raises(RateLimitTimeout):
                fetch_steam_appdetails(1245620)

    def test_reraises_rate_limit_timeout_instead_of_swallowing_it(self, monkeypatch):
        monkeypatch.setattr("services.store_calls.acquire", lambda *a, **k: (_ for _ in ()).throw(RateLimitTimeout()))
        with pytest.raises(RateLimitTimeout):
            fetch_steam_appdetails(1245620)


class TestEnrichGameFeatures:
    def test_fetches_tags_for_a_steam_linked_game(self, db: Session):
        game = make_game(db, steam_appid=1245620, name="Elden Ring")
        with respx.mock:
            respx.get("https://steamspy.com/api.php").mock(
                return_value=httpx.Response(200, json={"tags": {"Souls-like": 100, "Difficult": 80}})
            )
            enrich_game_features(game, db)
        assert game.steam_tags == ["Souls-like", "Difficult"]

    def test_resolves_and_persists_tags_for_a_console_only_game(self, db: Session):
        """The bug this guards: a console-only game's tags were being set on
        the in-memory object but never committed, because the function
        returned right after the branch that set them without saving."""
        game = make_game(db, steam_appid=None, name="Elden Ring")
        with respx.mock:
            respx.get("https://store.steampowered.com/api/storesearch").mock(
                return_value=httpx.Response(200, json={
                    "items": [{"name": "Elden Ring", "id": 1245620}],
                })
            )
            respx.get("https://steamspy.com/api.php").mock(
                return_value=httpx.Response(200, json={"tags": {"Souls-like": 100}})
            )
            enrich_game_features(game, db)

        assert game.steam_tags == ["Souls-like"]

        db.expire(game)
        reloaded = db.get(type(game), game.id)
        assert reloaded.steam_tags == ["Souls-like"]

    def test_console_only_game_with_no_steam_match_records_the_attempt(self, db: Session):
        """[] (not None) after a failed lookup — otherwise every future
        enrichment pass retries this exact game forever."""
        game = make_game(db, steam_appid=None, name="Some Xbox Exclusive")
        with respx.mock:
            respx.get("https://store.steampowered.com/api/storesearch").mock(
                return_value=httpx.Response(200, json={"items": []})
            )
            enrich_game_features(game, db)
        assert game.steam_tags == []

    def test_a_steam_linked_game_with_no_steamspy_data_records_the_attempt(self, db: Session):
        game = make_game(db, steam_appid=1245620, name="Some Obscure Game")
        with respx.mock:
            respx.get("https://steamspy.com/api.php").mock(
                return_value=httpx.Response(200, json={"tags": []})
            )
            enrich_game_features(game, db)
        assert game.steam_tags == []

    def test_rate_limit_timeout_leaves_steam_tags_null_instead_of_stamping_failure(
        self, db: Session, monkeypatch
    ):
        """
        A RateLimitTimeout means "didn't even get to ask", not "asked and
        got nothing" — it must not be indistinguishable from the genuine
        no-data case above, or a merely-rate-limited game would be stamped
        [] and never retried.
        """
        game = make_game(db, steam_appid=1245620, name="Elden Ring")

        def _raise(*a, **k):
            raise RateLimitTimeout("no budget")
        monkeypatch.setattr("services.store_calls.acquire", _raise)

        with pytest.raises(RateLimitTimeout):
            enrich_game_features(game, db)

        assert game.steam_tags is None

    def test_does_not_refetch_when_tags_already_present(self, db: Session):
        game = make_game(db, steam_appid=1245620, name="Elden Ring", steam_tags=["Existing"])
        with respx.mock:
            # No mock registered — a call here would raise, proving the
            # function skipped the fetch entirely.
            enrich_game_features(game, db)
        assert game.steam_tags == ["Existing"]

    def test_does_not_retry_a_previously_failed_lookup(self, db: Session):
        """The whole point of recording [] on a failed attempt: a game that
        will never resolve must not be retried on every enrichment pass."""
        game = make_game(db, steam_appid=None, name="Never Resolves", steam_tags=[])
        with respx.mock:
            # No mock registered — a call here would raise, proving the
            # function skipped the lookup entirely.
            enrich_game_features(game, db)
        assert game.steam_tags == []


class TestRealReviewVoteCounts:
    def test_returns_none_when_no_reviews_ingested_yet(self, db: Session):
        assert real_review_vote_counts(db, 1245620) is None

    def test_counts_positive_and_negative_votes(self, db: Session):
        from models import GameReview
        db.add_all([
            GameReview(steam_appid=1245620, game_name="Elden Ring", review_id="1", review_text="great", voted_up=True, source="library"),
            GameReview(steam_appid=1245620, game_name="Elden Ring", review_id="2", review_text="great", voted_up=True, source="library"),
            GameReview(steam_appid=1245620, game_name="Elden Ring", review_id="3", review_text="bad", voted_up=False, source="library"),
        ])
        db.commit()
        assert real_review_vote_counts(db, 1245620) == (2, 1)

    def test_only_counts_reviews_for_the_requested_game(self, db: Session):
        from models import GameReview
        db.add_all([
            GameReview(steam_appid=1245620, game_name="Elden Ring", review_id="1", review_text="great", voted_up=True, source="library"),
            GameReview(steam_appid=570, game_name="Dota 2", review_id="2", review_text="great", voted_up=True, source="library"),
        ])
        db.commit()
        assert real_review_vote_counts(db, 1245620) == (1, 0)


class TestEnrichGameFeaturesSentiment:
    """review_sentiment_score feeds a real ranking boost/penalty
    (rec_strength.py) — it must prefer real Steam review data over the
    IGDB-rating placeholder whenever real reviews exist."""

    def test_prefers_real_review_data_over_the_igdb_proxy(self, db: Session):
        from models import GameReview
        game = make_game(db, steam_appid=1245620, name="Elden Ring", steam_tags=[], igdb_rating=95.0)
        db.add_all([
            GameReview(steam_appid=1245620, game_name="Elden Ring", review_id="1", review_text="great", voted_up=True, source="library"),
            GameReview(steam_appid=1245620, game_name="Elden Ring", review_id="2", review_text="great", voted_up=True, source="library"),
            GameReview(steam_appid=1245620, game_name="Elden Ring", review_id="3", review_text="bad", voted_up=False, source="library"),
        ])
        db.commit()

        enrich_game_features(game, db)

        # 2 positive, 1 negative -> (2/3) - (1/3) = 1/3, not the IGDB proxy (0.9)
        assert game.review_sentiment_score == pytest.approx(1 / 3)

    def test_falls_back_to_the_igdb_proxy_when_no_reviews_exist_yet(self, db: Session):
        game = make_game(db, steam_appid=1245620, name="Elden Ring", steam_tags=[], igdb_rating=90.0)
        enrich_game_features(game, db)
        assert game.review_sentiment_score == pytest.approx((90.0 - 50) / 50)

    def test_real_review_data_overrides_a_previously_stamped_igdb_proxy(self, db: Session):
        """Regression: the old guard only ever set review_sentiment_score
        once (`if game.review_sentiment_score is None`) — once the IGDB
        proxy was stamped on an earlier enrichment pass, real reviews
        arriving later via enrich_reviews_task could never override it."""
        from models import GameReview
        game = make_game(
            db, steam_appid=1245620, name="Elden Ring", steam_tags=[], igdb_rating=20.0,
            review_sentiment_score=(20.0 - 50) / 50,
        )
        db.add(GameReview(
            steam_appid=1245620, game_name="Elden Ring", review_id="1",
            review_text="great", voted_up=True, source="library",
        ))
        db.commit()

        enrich_game_features(game, db)

        assert game.review_sentiment_score == 1.0


class TestDescriptorTags:
    """Store feature categories are stripped BEFORE the slice."""

    def test_store_feature_categories_are_stripped_before_descriptor_slice(self):
        from services.game_features import descriptor_tags

        terraria = [
            "Single-player", "Multi-player", "PvP", "Online PvP", "Co-op", "Online Co-op",
            "Steam Achievements", "Full controller support", "Sandbox", "Survival", "Crafting", "Open World",
        ]
        assert descriptor_tags(terraria) == ["Sandbox", "Survival", "Crafting", "Open World"]

    def test_limit_applies_after_filtering(self):
        from services.game_features import descriptor_tags

        tags = ["Steam Cloud"] + [f"Tag{i}" for i in range(10)]
        assert descriptor_tags(tags, limit=3) == ["Tag0", "Tag1", "Tag2"]

    def test_non_list_input_is_empty(self):
        from services.game_features import descriptor_tags

        assert descriptor_tags(None) == []
        assert descriptor_tags("Sandbox") == []
