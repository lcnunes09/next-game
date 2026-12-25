"""
Unit tests for recommender/hybrid.py

Tests cover:
- get_seed_game_ids: playtime threshold, high-rating inclusion, fallback logic
- get_candidate_game_ids: backlog selection, hidden exclusion, paused/abandoned inclusion
- generate_recommendations: content results, IGDB fallback, empty states
- save_recommendations: persistence, idempotency (replaces previous recs)
"""
from datetime import datetime, timedelta, timezone

import pytest
from unittest.mock import patch, MagicMock
from sqlalchemy.orm import Session

import subscriptions
from tests.conftest import make_user, make_game, make_user_game, make_recommendation_delivered
from recommender.hybrid import (
    get_seed_game_ids,
    get_candidate_game_ids,
    get_discover_candidate_game_ids,
    get_subscription_candidate_game_ids,
    get_new_releases_candidate_game_ids,
    get_upcoming_releases_candidate_game_ids,
    generate_discover_recommendations,
    generate_new_releases_recommendations,
    generate_upcoming_releases_recommendations,
    UPCOMING_RELEASES_DELIVERY_CONTEXT,
    generate_recommendations,
    get_continue_playing_recommendations,
    save_recommendations,
    replace_disliked_recommendation,
    retrain_models,
    score_wishlist_discover_games,
    build_user_profile_dict,
    blend_semantic_similarity,
    most_similar_seed_games_blended,
    _theme_jaccard,
    _repeat_delivery_penalties,
    _ROTATION_PENALTY_PER_REPEAT_UNVIEWED,
    _ROTATION_PENALTY_CAP_UNVIEWED,
    _wishlist_pseudo_games,
    _would_recommend_by_game,
    _ranker_is_discriminating,
    _hybrid_score,
    _global_mean_igdb_rating,
    quality_prior_score,
    RankingWeights,
    _ROTATION_PENALTY_PER_REPEAT,
    _ROTATION_PENALTY_CAP,
    WISHLIST_IMPLICIT_SCORE,
    MIN_PLAYTIME_SEED,
    HIGH_RATING_THRESHOLD,
    CONTINUE_PLAYING_MIN_STALENESS_DAYS,
    RANKER_MIN_DISCRIMINATION_STD,
    RANKER_MIN_DISCRIMINATION_POOL,
    SCORING_POOL_SIZE,
    get_seed_weights,
    _best_matching_seed_content_scores,
    MIN_SEED_WEIGHT,
    _evaluate_ranker_candidate,
    EVAL_GATE_MIN_SAMPLES,
    EVAL_GATE_REGRESSION_TOLERANCE,
    EVAL_GATE_MIN_TEST_FOR_REGRESSION,
    EVAL_GATE_PREVIOUS_MAX_AGE_DAYS,
    _previous_accepted_ndcg,
    classify_comparison_strength,
    WEAK_COMPARISON_JACCARD_MAX,
    _top_similar_seed_and_strength,
    _owned_game_names,
    _is_edition_of_an_owned_game,
    _is_same_underlying_game,
    _normalize_for_name_match,
    _dedupe_editions,
    candidate_embedding_for,
    _diversity_badge_for,
    _semantic_similarity_for,
)
from models import RankerEvalRun


class TestRankerIsDiscriminating:
    """The saturated ranker's real predict_proba spread measured ±0.003
    for every candidate — this is the gate that catches that failure
    mode instead of trusting any model file on disk."""

    def test_saturated_predictions_are_not_discriminating(self):
        predictions = [0.961, 0.958, 0.963, 0.960, 0.959, 0.962]
        assert _ranker_is_discriminating(predictions) is False

    def test_genuinely_spread_predictions_are_discriminating(self):
        predictions = [0.1, 0.9, 0.3, 0.7, 0.5, 0.85]
        assert _ranker_is_discriminating(predictions) is True

    def test_pool_smaller_than_minimum_is_never_trusted(self):
        # Genuinely spread, but too few points to mean anything.
        predictions = [0.1, 0.9]
        assert len(predictions) < RANKER_MIN_DISCRIMINATION_POOL
        assert _ranker_is_discriminating(predictions) is False

    def test_empty_predictions_are_not_discriminating(self):
        assert _ranker_is_discriminating([]) is False

    def test_std_just_above_threshold_passes(self):
        import numpy as np

        predictions = [0.4, 0.4, 0.6, 0.6, 0.5]
        assert float(np.std(predictions)) > RANKER_MIN_DISCRIMINATION_STD
        assert _ranker_is_discriminating(predictions, min_pool=5) is True

    def test_std_just_below_threshold_fails(self):
        import numpy as np

        predictions = [0.48, 0.49, 0.5, 0.51, 0.52]
        assert float(np.std(predictions)) < RANKER_MIN_DISCRIMINATION_STD
        assert _ranker_is_discriminating(predictions, min_pool=5) is False


class TestHybridScore:
    """_hybrid_score always sums all 4 terms now — using_learned_ranker no
    longer bypasses quality/novelty via an early return (the old
    behavior: no ranker meant content_score alone)."""

    def test_full_four_term_blend(self):
        weights = RankingWeights(content=0.60, learned=0.0, quality=0.30, novelty=0.10)
        score = _hybrid_score(weights, content_score=0.8, learned_score=0.99, quality_score=0.5, novelty_score=0.2)
        assert score == pytest.approx(0.60 * 0.8 + 0.0 * 0.99 + 0.30 * 0.5 + 0.10 * 0.2)

    def test_zero_learned_weight_makes_learned_score_irrelevant(self):
        weights = RankingWeights(content=0.60, learned=0.0, quality=0.30, novelty=0.10)
        low_learned = _hybrid_score(weights, content_score=0.5, learned_score=0.0, quality_score=0.5, novelty_score=0.5)
        high_learned = _hybrid_score(weights, content_score=0.5, learned_score=1.0, quality_score=0.5, novelty_score=0.5)
        assert low_learned == high_learned

    def test_nonzero_learned_weight_still_contributes(self):
        weights = RankingWeights(content=0.40, learned=0.50, quality=0.0, novelty=0.10)
        low_learned = _hybrid_score(weights, content_score=0.5, learned_score=0.0, quality_score=0.5, novelty_score=0.5)
        high_learned = _hybrid_score(weights, content_score=0.5, learned_score=1.0, quality_score=0.5, novelty_score=0.5)
        assert high_learned > low_learned


class TestQualityPriorScore:
    def test_high_vote_count_rating_dominates_over_the_prior(self, db: Session):
        """A well-validated rating (thousands of votes) should land close
        to its own value, not get pulled toward the catalog mean."""
        game = make_game(db, steam_appid=1, igdb_rating=85.0, igdb_rating_count=5000)
        score = quality_prior_score(game, user_avg_playtime_hours=None, global_mean_rating=65.0)
        # rating_component should be very close to 0.85 (heavily shrunk toward
        # itself, barely toward the 0.65 prior) — sentiment/length both
        # default to the 0.5 neutral midpoint with no data.
        expected_rating_component = (5000 * 85.0 + 50 * 65.0) / (5000 + 50) / 100.0
        assert expected_rating_component == pytest.approx(0.848, abs=0.005)
        assert score == pytest.approx((expected_rating_component + 0.5 + 0.5) / 3.0)

    def test_low_vote_count_rating_is_pulled_toward_the_global_mean(self, db: Session):
        """A 100/100 rating from 3 votes must not outrank a broadly-
        validated 85/100 — this is the whole point of the shrinkage."""
        few_votes = make_game(db, steam_appid=1, igdb_rating=100.0, igdb_rating_count=3)
        many_votes = make_game(db, steam_appid=2, igdb_rating=85.0, igdb_rating_count=5000)

        few_votes_score = quality_prior_score(few_votes, None, global_mean_rating=65.0)
        many_votes_score = quality_prior_score(many_votes, None, global_mean_rating=65.0)
        assert many_votes_score > few_votes_score

    def test_no_rating_falls_back_to_the_global_mean(self, db: Session):
        game = make_game(db, steam_appid=1, igdb_rating=None, igdb_rating_count=0)
        score = quality_prior_score(game, None, global_mean_rating=70.0)
        assert score == pytest.approx((0.70 + 0.5 + 0.5) / 3.0)

    def test_positive_sentiment_raises_the_score(self, db: Session):
        base = make_game(db, steam_appid=1, igdb_rating=None, igdb_rating_count=0, review_sentiment_score=-0.8)
        low = quality_prior_score(base, None, global_mean_rating=65.0)
        base.review_sentiment_score = 0.8
        high = quality_prior_score(base, None, global_mean_rating=65.0)
        assert high > low

    def test_length_fit_within_thirty_percent_gets_full_credit(self, db: Session):
        game = make_game(db, steam_appid=1, igdb_rating=None, igdb_rating_count=0, hltb_main=20.0)
        score = quality_prior_score(game, user_avg_playtime_hours=18.0, global_mean_rating=65.0)
        rating_component = 0.65
        assert score == pytest.approx((rating_component + 0.5 + 1.0) / 3.0)

    def test_length_wildly_off_gets_no_credit(self, db: Session):
        game = make_game(db, steam_appid=1, igdb_rating=None, igdb_rating_count=0, hltb_main=100.0)
        score = quality_prior_score(game, user_avg_playtime_hours=5.0, global_mean_rating=65.0)
        rating_component = 0.65
        assert score == pytest.approx((rating_component + 0.5 + 0.0) / 3.0)


class TestScoringPoolSize:
    """Was n*3 (60 for n=20) — everything after that cutoff never entered
    scoring at all, regardless of how good a match it might have been.
    SCORING_POOL_SIZE decouples the retrieval depth from n."""

    def test_content_model_call_uses_scoring_pool_size_not_n_times_three(self, db: Session):
        user = make_user(db)
        seed = make_game(db, steam_appid=1)
        make_user_game(db, user, seed, playtime_minutes=MIN_PLAYTIME_SEED + 30)
        backlog = make_game(db, steam_appid=2)
        make_user_game(db, user, backlog, playtime_minutes=0)

        with patch("recommender.hybrid.recommend_content", return_value=[]) as mock_recommend:
            generate_recommendations(user, db, n=5)

        assert mock_recommend.call_args.kwargs["n"] == SCORING_POOL_SIZE

    def test_igdb_fallback_pool_is_not_truncated_to_n_times_three(self, db: Session):
        """20 backlog candidates, requesting only n=5 — the old n*3=15 cap
        would have silently dropped the 5 lowest-rated games from ever
        being scored. With content/quality/novelty all mocked to a fixed
        value, only igdb_rating differentiates them, so requesting all 20
        back (n=20) proves every one of them reached the scoring loop,
        not just the top 15 by rating."""
        user = make_user(db)
        seed = make_game(db, steam_appid=1)
        make_user_game(db, user, seed, playtime_minutes=MIN_PLAYTIME_SEED + 30)

        for i in range(20):
            g = make_game(db, steam_appid=100 + i, igdb_rating=float(i + 1))
            make_user_game(db, user, g, playtime_minutes=0)

        with (
            patch("recommender.hybrid.recommend_content", return_value=[]),
            patch("recommender.hybrid.load_ranker_model", return_value=(None, [], {}, None)),
            patch("recommender.hybrid._semantic_similarity_for", return_value=None),
        ):
            results = generate_recommendations(user, db, n=20)

        assert len(results) == 20
        assert {r["steam_appid"] for r in results} == {100 + i for i in range(20)}


class TestGetSeedWeights:
    def test_favorite_high_playtime_outweighs_a_game_barely_over_the_seed_threshold(self, db: Session):
        user = make_user(db)
        loved = make_game(db, steam_appid=1, name="Loved")
        barely = make_game(db, steam_appid=2, name="Barely Qualifying")
        make_user_game(db, user, loved, playtime_minutes=3000, is_favorite=True, personal_rating=10)
        make_user_game(db, user, barely, playtime_minutes=MIN_PLAYTIME_SEED)

        weights = get_seed_weights(user, db, {loved.id, barely.id})
        assert weights[loved.id] > weights[barely.id]

    def test_weight_never_drops_below_the_floor(self, db: Session):
        """A game that only qualified as a seed via the high-rating branch
        (playtime>0 but abandoned) can produce a low/negative implicit_score
        — it must still retain SOME representation in the taste centroid,
        not vanish or invert the weighted mean."""
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        make_user_game(db, user, game, playtime_minutes=5, personal_rating=HIGH_RATING_THRESHOLD, status="abandoned")

        with patch("recommender.hybrid.blend_taste_signal", return_value=-3.0):
            weights = get_seed_weights(user, db, {game.id})
        assert weights[game.id] == MIN_SEED_WEIGHT

    def test_empty_seed_ids_returns_empty_dict(self, db: Session):
        user = make_user(db)
        assert get_seed_weights(user, db, set()) == {}

    def test_only_covers_the_requested_seed_ids(self, db: Session):
        user = make_user(db)
        seed = make_game(db, steam_appid=1)
        other = make_game(db, steam_appid=2)
        make_user_game(db, user, seed, playtime_minutes=200)
        make_user_game(db, user, other, playtime_minutes=200)

        weights = get_seed_weights(user, db, {seed.id})
        assert set(weights.keys()) == {seed.id}


class TestBestMatchingSeedContentScores:
    def test_blends_tfidf_similarity_with_theme_jaccard(self, db: Session):
        candidate = make_game(db, steam_appid=1, name="Candidate", genres=["Action"], themes=["Fantasy", "Horror"])
        seed = make_game(db, steam_appid=2, name="Seed", genres=["Action"], themes=["Fantasy"])

        with patch("recommender.hybrid.batch_best_seed_similarity", return_value={candidate.id: (seed.id, 0.9)}):
            scores = _best_matching_seed_content_scores([candidate], [seed.id], {seed.id: seed})

        theme_jaccard = 1 / 2  # {Fantasy} shared / {Fantasy, Horror} union
        assert scores[candidate.id] == pytest.approx(0.6 * 0.9 + 0.4 * theme_jaccard)

    def test_falls_back_to_raw_similarity_when_seed_missing(self, db: Session):
        candidate = make_game(db, steam_appid=1)
        with patch("recommender.hybrid.batch_best_seed_similarity", return_value={candidate.id: (99999, 0.7)}):
            scores = _best_matching_seed_content_scores([candidate], [99999], {})
        assert scores[candidate.id] == 0.7

    def test_empty_when_no_batch_result(self, db: Session):
        candidate = make_game(db, steam_appid=1)
        with patch("recommender.hybrid.batch_best_seed_similarity", return_value={}):
            scores = _best_matching_seed_content_scores([candidate], [], {})
        assert scores == {}


class TestGlobalMeanIgdbRating:
    def test_averages_rated_games_only(self, db: Session):
        make_game(db, steam_appid=1, igdb_rating=80.0)
        make_game(db, steam_appid=2, igdb_rating=60.0)
        make_game(db, steam_appid=3, igdb_rating=None)
        assert _global_mean_igdb_rating(db) == pytest.approx(70.0)

    def test_falls_back_to_a_neutral_midpoint_when_no_ratings_exist(self, db: Session):
        make_game(db, steam_appid=1, igdb_rating=None)
        assert _global_mean_igdb_rating(db) == 65.0


class TestBuildUserProfileDict:
    def test_achievement_score_is_divided_to_the_0_1_scale(self, db: Session):
        """UserGame.achievement_score is a 0-100 percentage (see
        library_rollup.recompute and compute_auto_status's own `== 100.0`
        check) — calculate_implicit_score's achievement_progress is
        documented as 0-1. Passing the raw 0-100 value would make the
        "nearly completed" +2.0 bonus fire for almost every game, since
        0.8 on a 0-100 scale is almost never NOT exceeded."""
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game, playtime_minutes=60)
        ug.achievement_score = 45.0  # 45% complete
        db.commit()

        with patch(
            "recommender.hybrid.calculate_implicit_score", return_value=0.0
        ) as spy:
            build_user_profile_dict(user, db)

        assert spy.call_args.kwargs["achievement_progress"] == pytest.approx(0.45)

    def test_played_games_by_weight_carries_the_real_game_and_its_taste_weight(self, db: Session):
        """Additive for services/taste_profile.py's example-driven Play
        History display — lets it trace a top genre/theme back to the
        real games behind it instead of showing a bare number. Purely
        additive: the tuples were already built for the taste-embedding
        text above and are only newly returned here, not newly
        computed."""
        user = make_user(db)
        game = make_game(db, steam_appid=1, name="Hollow Knight", genres=["Metroidvania"])
        make_user_game(db, user, game, playtime_minutes=600)

        profile = build_user_profile_dict(user, db)

        assert "played_games_by_weight" in profile
        entries = profile["played_games_by_weight"]
        assert len(entries) == 1
        weight, returned_game = entries[0]
        assert isinstance(weight, float)
        assert returned_game.name == "Hollow Knight"
        assert returned_game.genres == ["Metroidvania"]

    def test_feedback_signals_are_included_in_the_inference_profile(self, db: Session):
        """feedback_genre_prefs/liked_developers/disliked_developers must
        be computed inside build_user_profile_dict too, not only inside
        retrain_models — the profile builder every real recommendation
        request uses. Without this, a like/dislike's four learned-ranker
        features are structurally always 0.0 at scoring time regardless
        of what the model learned."""
        from models import RecommendationFeedback

        user = make_user(db)
        liked_game = make_game(db, steam_appid=1, genres=["Action"])
        liked_game.developer = "Bombservice"
        make_user_game(db, user, liked_game, playtime_minutes=60)
        db.add(RecommendationFeedback(user_id=user.id, game_id=liked_game.id, feedback_type="like"))
        db.commit()

        profile = build_user_profile_dict(user, db)

        assert profile["feedback_genre_prefs"].get("Action") == 1.0
        assert "Bombservice" in profile["liked_developers"]

    def test_taste_description_is_included_in_the_embedded_text(self, db: Session):
        """taste_description is written by the settings UI and, before
        this, read back by nothing else in the backend — not the
        recommender, not the explanation prompt. This is the first thing
        that actually reads it."""
        from models import UserProfile

        user = make_user(db)
        game = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, game, playtime_minutes=60)
        db.add(UserProfile(user_id=user.id, taste_description="cozy slow-paced farming sims"))
        db.commit()

        with patch("recommender.hybrid.embed_text", return_value=[0.0]) as spy:
            build_user_profile_dict(user, db)

        embedded_text = spy.call_args.args[0]
        assert "cozy slow-paced farming sims" in embedded_text

    def test_top_played_game_description_snippets_are_included(self, db: Session):
        """Mirrors game_embeddings.build_game_metadata_text's own
        composition (genres+themes+tags+~200-char description) on the
        user side — previously the user embedding was bag-of-genre/theme-
        words only, an asymmetric input space compared to what a
        candidate game's own embedding is built from."""
        user = make_user(db)
        game = make_game(db, steam_appid=1, genres=["Action"])
        game.description = "A sprawling open-world adventure about a lone wanderer."
        make_user_game(db, user, game, playtime_minutes=600)
        db.commit()

        with patch("recommender.hybrid.embed_text", return_value=[0.0]) as spy:
            build_user_profile_dict(user, db)

        embedded_text = spy.call_args.args[0]
        assert "A sprawling open-world adventure about a lone wanderer." in embedded_text

    def test_description_snippet_is_truncated_to_200_chars(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1, genres=["Action"])
        game.description = "x" * 500
        make_user_game(db, user, game, playtime_minutes=600)
        db.commit()

        with patch("recommender.hybrid.embed_text", return_value=[0.0]) as spy:
            build_user_profile_dict(user, db)

        embedded_text = spy.call_args.args[0]
        assert "x" * 201 not in embedded_text
        assert "x" * 200 in embedded_text

    def test_no_taste_description_or_played_game_descriptions_does_not_crash(self, db: Session):
        """Genres/themes alone must still produce a valid embedding call —
        this is all additive, not a hard requirement."""
        user = make_user(db)
        game = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, game, playtime_minutes=60)

        with patch("recommender.hybrid.embed_text", return_value=[0.0]) as spy:
            build_user_profile_dict(user, db)

        spy.assert_called_once()


class TestWishlistPseudoGames:
    """Wishlisted-but-unplayed games blend into genre_prefs/theme_prefs as
    a modest positive signal — never into played_games itself, and never
    into the playcounts/playtimes/themes_played that drive diversity
    novelty scoring (a wanted game isn't a played one)."""

    def test_an_unplayed_wishlisted_game_contributes_its_genres(self, db: Session):
        from models import UserWishlist

        user = make_user(db)
        game = make_game(db, steam_appid=1, genres=["Puzzle"], themes=["Relaxing"])
        db.add(UserWishlist(user_id=user.id, game_id=game.id))
        db.commit()

        pseudo = _wishlist_pseudo_games(user, db, played_game_ids=set())
        assert len(pseudo) == 1
        assert pseudo[0]["genres"] == ["Puzzle"]
        assert pseudo[0]["implicit_score"] == WISHLIST_IMPLICIT_SCORE

    def test_a_wishlisted_and_already_played_game_is_skipped(self, db: Session):
        """Its real implicit_score (from calculate_implicit_score) already
        counts via played_games — adding it again here would double-weight
        that one game's genres relative to every other played game."""
        from models import UserWishlist

        user = make_user(db)
        game = make_game(db, steam_appid=1, genres=["Puzzle"])
        make_user_game(db, user, game, playtime_minutes=600)
        db.add(UserWishlist(user_id=user.id, game_id=game.id))
        db.commit()

        pseudo = _wishlist_pseudo_games(user, db, played_game_ids={game.id})
        assert pseudo == []

    def test_build_user_profile_dict_reflects_wishlist_genres_with_no_play_history(self, db: Session):
        from models import UserWishlist

        user = make_user(db)
        game = make_game(db, steam_appid=1, genres=["Puzzle"], themes=["Relaxing"])
        db.add(UserWishlist(user_id=user.id, game_id=game.id))
        db.commit()

        profile = build_user_profile_dict(user, db)
        assert profile["genre_prefs"]["Puzzle"] == WISHLIST_IMPLICIT_SCORE
        assert profile["theme_prefs"]["Relaxing"] == WISHLIST_IMPLICIT_SCORE

    def test_build_user_profile_dict_playcounts_and_playtime_ignore_wishlist(self, db: Session):
        """The exact fields diversity-novelty scoring reads must stay
        play-history-only, unaffected by a wishlist entry with no playtime."""
        from models import UserWishlist

        user = make_user(db)
        played = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, played, playtime_minutes=120)
        wished = make_game(db, steam_appid=2, genres=["Puzzle"], themes=["Relaxing"])
        db.add(UserWishlist(user_id=user.id, game_id=wished.id))
        db.commit()

        profile = build_user_profile_dict(user, db)
        assert profile["total_played_games"] == 1
        assert "Puzzle" not in profile["genre_playcounts"]
        assert "Relaxing" not in profile["themes_played"]
        assert profile["total_playtime"] == 2.0  # 120 min, wishlist contributes 0


class TestWouldRecommendByGame:
    """A written review's would_recommend feeds calculate_implicit_score
    as a distinct signal from personal_rating."""

    def test_maps_game_id_to_would_recommend(self, db: Session):
        from models import UserReview

        user = make_user(db)
        game = make_game(db, steam_appid=1)
        db.add(UserReview(user_id=user.id, game_id=game.id, review_text="Loved it", would_recommend=True))
        db.commit()

        assert _would_recommend_by_game(user, db) == {game.id: True}

    def test_a_review_with_no_recommend_opinion_is_omitted(self, db: Session):
        """would_recommend is optional on a review — None means "no opinion
        given", not "would not recommend", and must not be conflated with
        an explicit False (which does lower the score)."""
        from models import UserReview

        user = make_user(db)
        game = make_game(db, steam_appid=1)
        db.add(UserReview(user_id=user.id, game_id=game.id, review_text="Mixed feelings", would_recommend=None))
        db.commit()

        assert _would_recommend_by_game(user, db) == {}

    def test_build_user_profile_dict_reflects_a_positive_review(self, db: Session):
        """genre_prefs for a single-game genre should match
        calculate_implicit_score's own output for that exact would_recommend
        value — confirming the review actually flows through, not just that
        _would_recommend_by_game itself works in isolation."""
        from models import UserReview
        from recommender.features import calculate_implicit_score

        user = make_user(db)
        game = make_game(db, steam_appid=1, genres=["Metroidvania"])
        make_user_game(db, user, game, playtime_minutes=120, status="played")
        db.add(UserReview(user_id=user.id, game_id=game.id, review_text="Great!", would_recommend=True))
        db.commit()

        profile = build_user_profile_dict(user, db)

        expected = calculate_implicit_score(
            playtime_minutes=120, is_favorite=False, personal_rating=None,
            status="played", achievement_progress=0.0, would_recommend=True,
        )
        assert profile["genre_prefs"]["Metroidvania"] == pytest.approx(expected)


class TestBlendSemanticSimilarity:
    def test_none_passes_content_score_through_unchanged(self):
        assert blend_semantic_similarity(0.42, None) == 0.42

    def test_blends_at_the_documented_70_30_split(self):
        assert blend_semantic_similarity(0.5, 0.9) == pytest.approx(0.7 * 0.5 + 0.3 * 0.9)


class TestMostSimilarSeedGamesBlended:
    """most_similar_seed_games_blended: same "which seed game is this
    candidate most like" question as content_model.most_similar_seed_games,
    but blended with semantic embedding similarity — pure genre/theme tag
    overlap can rank a shallow match above a deeper thematic one, exactly
    the real case behind this: recommending Stellar Blade ranked God of War
    (3/3 matching genre tokens) above NieR:Automata (2/3, but the far
    closer real premise/theme match) under TF-IDF alone."""

    def test_reorders_using_semantic_similarity_when_it_disagrees_with_tfidf(self, db: Session):
        import numpy as np

        candidate = make_game(db, steam_appid=1, name="Stellar Blade")
        god_of_war = make_game(db, steam_appid=2, name="God of War")
        nier = make_game(db, steam_appid=3, name="NieR:Automata")

        # TF-IDF alone ranks God of War first (higher raw tag overlap).
        with (
            patch(
                "recommender.content_model.most_similar_seed_games",
                return_value=[(god_of_war.id, 0.6), (nier.id, 0.4)],
            ),
            patch("recommender.hybrid.get_game_embedding", side_effect=lambda g: {
                candidate.id: np.array([1.0, 0.0]),
                god_of_war.id: np.array([0.0, 1.0]),   # orthogonal — no real semantic match
                nier.id: np.array([1.0, 0.0]),          # identical — strong semantic match
            }.get(g.id)),
        ):
            result = most_similar_seed_games_blended(
                db, candidate.id, [god_of_war.id, nier.id], top_n=2,
            )

        assert result[0][0] == nier.id

    def test_prefers_a_richer_theme_overlap_when_blended_scores_are_close(self, db: Session):
        """Real genre/theme data (Grim Dawn vs Terraria/Stardew Valley),
        close TF-IDF/semantic scores mocked to reproduce a near-tie
        (0.663 vs 0.66) — theme overlap should still surface Terraria as
        the far closer real match despite the near-tie blended score."""
        import numpy as np

        candidate = make_game(
            db, steam_appid=1, name="Grim Dawn",
            genres=["Role-playing (RPG)", "Hack and slash/Beat 'em up", "Adventure", "Indie"],
            themes=["Action", "Fantasy", "Horror", "Open world"],
        )
        terraria = make_game(
            db, steam_appid=2, name="Terraria",
            genres=["Platform", "Role-playing (RPG)", "Simulator", "Strategy", "Adventure", "Indie"],
            themes=["Action", "Fantasy", "Science fiction", "Horror", "Survival", "Sandbox", "Open world"],
        )
        stardew = make_game(
            db, steam_appid=3, name="Stardew Valley",
            genres=["Role-playing (RPG)", "Simulator", "Strategy", "Adventure", "Indie"],
            themes=["Fantasy", "Business", "Sandbox", "Romance"],
        )

        with (
            patch(
                "recommender.content_model.most_similar_seed_games",
                return_value=[(terraria.id, 0.66), (stardew.id, 0.663)],
            ),
            patch("recommender.hybrid.get_game_embedding", side_effect=lambda g: {
                candidate.id: np.array([1.0, 0.0]),
                terraria.id: np.array([1.0, 0.0]),
                stardew.id: np.array([1.0, 0.0]),
            }.get(g.id)),
        ):
            result = most_similar_seed_games_blended(
                db, candidate.id, [terraria.id, stardew.id], top_n=2,
            )

        assert result[0][0] == terraria.id

    def test_falls_back_to_pure_tfidf_when_the_candidate_has_no_embedding(self, db: Session):
        candidate = make_game(db, steam_appid=1, name="Stellar Blade")
        god_of_war = make_game(db, steam_appid=2, name="God of War")

        with (
            patch(
                "recommender.content_model.most_similar_seed_games",
                return_value=[(god_of_war.id, 0.6)],
            ),
            patch("recommender.hybrid.get_game_embedding", return_value=None),
            patch("recommender.hybrid.embed_game_metadata", return_value=None),
        ):
            result = most_similar_seed_games_blended(db, candidate.id, [god_of_war.id], top_n=2)

        assert result == [(god_of_war.id, 0.6)]

    def test_returns_empty_when_tfidf_has_no_candidates(self, db: Session):
        candidate = make_game(db, steam_appid=1)

        with patch("recommender.content_model.most_similar_seed_games", return_value=[]):
            result = most_similar_seed_games_blended(db, candidate.id, [999], top_n=2)

        assert result == []

    def test_widens_the_tfidf_pool_before_blending(self, db: Session):
        """A strong semantic match ranked just outside pure-TF-IDF's own
        top_n must still get a chance to surface once blended in."""
        candidate = make_game(db, steam_appid=1)

        with patch(
            "recommender.content_model.most_similar_seed_games",
            return_value=[],
        ) as mock_tfidf:
            most_similar_seed_games_blended(db, candidate.id, [1, 2, 3], top_n=2)

        assert mock_tfidf.call_args[1]["top_n"] == 6

    def test_never_cites_the_candidates_own_base_game_as_a_similar_game(self, db: Session):
        """An explanation must never cite the player's own owned game as a
        'similar' comparison when it's actually the same underlying
        release under a different Game row/igdb_id with no version_parent
        link — that's a self-reference, not a real comparison, even when
        it's the strongest (or only) TF-IDF match."""
        owned_base_game = make_game(db, steam_appid=1, name="Ghost of Yōtei")
        candidate = make_game(db, steam_appid=None, name="Ghost of Yotei: Complete Edition")

        with patch(
            "recommender.content_model.most_similar_seed_games",
            return_value=[(owned_base_game.id, 0.9)],
        ):
            result = most_similar_seed_games_blended(
                db, candidate.id, [owned_base_game.id], top_n=2,
            )

        assert result == []

    def test_excludes_the_self_reference_but_keeps_a_genuinely_different_seed(self, db: Session):
        import numpy as np

        owned_base_game = make_game(db, steam_appid=1, name="Ghost of Yōtei")
        genuinely_similar = make_game(db, steam_appid=2, name="Sekiro: Shadows Die Twice")
        candidate = make_game(db, steam_appid=None, name="Ghost of Yotei: Complete Edition")

        with (
            patch(
                "recommender.content_model.most_similar_seed_games",
                return_value=[(owned_base_game.id, 0.9), (genuinely_similar.id, 0.5)],
            ),
            patch("recommender.hybrid.get_game_embedding", return_value=None),
            patch("recommender.hybrid.embed_game_metadata", return_value=None),
        ):
            result = most_similar_seed_games_blended(
                db, candidate.id, [owned_base_game.id, genuinely_similar.id], top_n=2,
            )

        assert result == [(genuinely_similar.id, 0.5)]


class TestThemeJaccard:
    """This ratio cleanly separates a genuinely similar game from one
    that only shares a couple of the catalog's most generic themes, in
    cases where the blended TF-IDF/semantic score alone does not — see
    _theme_jaccard's own docstring for the numeric bands."""

    def test_identical_themes_score_1(self, db: Session):
        a = make_game(db, steam_appid=1, themes=["Action", "Fantasy"])
        b = make_game(db, steam_appid=2, themes=["Action", "Fantasy"])
        assert _theme_jaccard(a, b) == 1.0

    def test_disjoint_themes_score_0(self, db: Session):
        a = make_game(db, steam_appid=1, themes=["Action", "Fantasy"])
        b = make_game(db, steam_appid=2, themes=["Business", "Romance"])
        assert _theme_jaccard(a, b) == 0.0

    def test_no_themes_at_all_scores_0(self, db: Session):
        # make_game's own `themes or ["Fantasy"]` default means passing an
        # empty list still yields a real theme — set it directly instead.
        a = make_game(db, steam_appid=1)
        b = make_game(db, steam_appid=2)
        a.themes = []
        b.themes = []
        assert _theme_jaccard(a, b) == 0.0

    def test_ranks_the_full_theme_overlap_above_the_partial_one(self, db: Session):
        dragon_age = make_game(db, steam_appid=1, themes=["Action", "Fantasy"])
        monster_hunter = make_game(db, steam_appid=2, themes=["Action", "Fantasy"])
        undertale = make_game(db, steam_appid=3, themes=["Fantasy", "Horror", "Comedy", "Drama"])
        assert _theme_jaccard(dragon_age, monster_hunter) > _theme_jaccard(dragon_age, undertale)


class TestClassifyComparisonStrength:
    def test_strong_at_or_above_the_threshold(self, db: Session):
        a = make_game(db, steam_appid=1, themes=["Action", "Fantasy"])
        b = make_game(db, steam_appid=2, themes=["Action", "Fantasy"])
        assert _theme_jaccard(a, b) == 1.0
        assert classify_comparison_strength(a, b) == "strong"

    def test_exactly_at_the_boundary_is_strong(self, db: Session):
        """1 shared theme out of a 4-theme union = 0.25, exactly
        WEAK_COMPARISON_JACCARD_MAX — >= means the boundary itself counts
        as strong, not weak."""
        a = make_game(db, steam_appid=1, themes=["Fantasy", "Action", "Sci-fi"])
        b = make_game(db, steam_appid=2, themes=["Fantasy", "Horror"])
        assert _theme_jaccard(a, b) == pytest.approx(WEAK_COMPARISON_JACCARD_MAX)
        assert classify_comparison_strength(a, b) == "strong"

    def test_below_the_threshold_is_weak(self, db: Session):
        a = make_game(db, steam_appid=1, themes=["Fantasy", "Action", "Sci-fi"])
        b = make_game(db, steam_appid=2, themes=["Fantasy", "Horror", "Comedy", "Drama"])
        jaccard = _theme_jaccard(a, b)
        assert jaccard < WEAK_COMPARISON_JACCARD_MAX
        assert classify_comparison_strength(a, b) == "weak"

    def test_no_themes_on_the_candidate_is_ungrounded_not_weak(self, db: Session):
        """A missing-data case (IGDB enrichment gap), not a bad-match
        case — must not be blamed on the ranker as "weak"."""
        a = make_game(db, steam_appid=1)
        b = make_game(db, steam_appid=2, themes=["Fantasy"])
        a.themes = []
        assert classify_comparison_strength(a, b) == "ungrounded"

    def test_no_themes_on_the_seed_is_ungrounded_not_weak(self, db: Session):
        a = make_game(db, steam_appid=1, themes=["Fantasy"])
        b = make_game(db, steam_appid=2)
        b.themes = []
        assert classify_comparison_strength(a, b) == "ungrounded"

    def test_no_themes_on_either_is_ungrounded(self, db: Session):
        a = make_game(db, steam_appid=1)
        b = make_game(db, steam_appid=2)
        a.themes = []
        b.themes = []
        assert classify_comparison_strength(a, b) == "ungrounded"


class TestGetSeedGameIds:
    def test_games_above_playtime_threshold_are_seeds(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        make_user_game(db, user, game, playtime_minutes=MIN_PLAYTIME_SEED)
        seeds = get_seed_game_ids(user, db)
        assert game.id in seeds

    def test_games_below_playtime_threshold_not_included(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=2)
        make_user_game(db, user, game, playtime_minutes=MIN_PLAYTIME_SEED - 1)
        # Only include as fallback if no other seeds exist — so let's add another played game
        played_game = make_game(db, steam_appid=3)
        make_user_game(db, user, played_game, playtime_minutes=MIN_PLAYTIME_SEED + 100)
        seeds = get_seed_game_ids(user, db)
        assert game.id not in seeds

    def test_highly_rated_abandoned_game_is_a_seed(self, db: Session):
        """The docstring's own example: "SCUM: abandoned but rated 7" —
        real playtime happened before the player set it aside, so it's
        still a genuine taste signal."""
        user = make_user(db)
        rated_game = make_game(db, steam_appid=4)
        make_user_game(
            db, user, rated_game, playtime_minutes=120,
            status="abandoned", personal_rating=HIGH_RATING_THRESHOLD,
        )
        seeds = get_seed_game_ids(user, db)
        assert rated_game.id in seeds

    def test_highly_rated_unplayed_backlog_game_is_not_a_seed(self, db: Session):
        """A 0-playtime backlog game rated highly must not become a seed:
        get_candidate_game_ids excludes every seed from candidates, so
        with no playtime filter here, rating a backlog game would make it
        permanently unrecommendable instead of just informing taste."""
        user = make_user(db)
        rated_game = make_game(db, steam_appid=4)
        make_user_game(db, user, rated_game, playtime_minutes=0, personal_rating=HIGH_RATING_THRESHOLD)
        seeds = get_seed_game_ids(user, db)
        assert rated_game.id not in seeds

    def test_low_rated_game_not_a_seed(self, db: Session):
        user = make_user(db)
        low_game = make_game(db, steam_appid=5)
        # Also add a high-playtime game so the fallback doesn't kick in
        high_game = make_game(db, steam_appid=6)
        make_user_game(db, user, low_game, playtime_minutes=0, personal_rating=HIGH_RATING_THRESHOLD - 1)
        make_user_game(db, user, high_game, playtime_minutes=MIN_PLAYTIME_SEED + 60)
        seeds = get_seed_game_ids(user, db)
        assert low_game.id not in seeds

    def test_fallback_includes_any_played_game_when_no_seeds(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=7)
        # 1 minute playtime — below threshold, but fallback kicks in
        make_user_game(db, user, game, playtime_minutes=1)
        seeds = get_seed_game_ids(user, db)
        assert game.id in seeds

    def test_returns_empty_list_when_no_played_games(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=8)
        make_user_game(db, user, game, playtime_minutes=0)
        seeds = get_seed_game_ids(user, db)
        assert seeds == []

    def test_hidden_played_game_excluded_from_seeds(self, db: Session):
        user = make_user(db)
        visible = make_game(db, steam_appid=801)
        hidden = make_game(db, steam_appid=802)
        make_user_game(db, user, visible, playtime_minutes=MIN_PLAYTIME_SEED + 10)
        make_user_game(db, user, hidden, playtime_minutes=MIN_PLAYTIME_SEED + 500, hidden=True)
        seeds = get_seed_game_ids(user, db)
        assert visible.id in seeds
        assert hidden.id not in seeds

    def test_hidden_high_rated_game_excluded_from_seeds(self, db: Session):
        user = make_user(db)
        anchor = make_game(db, steam_appid=810)
        rated_hidden = make_game(db, steam_appid=811)
        make_user_game(db, user, anchor, playtime_minutes=MIN_PLAYTIME_SEED + 1)
        make_user_game(
            db,
            user,
            rated_hidden,
            playtime_minutes=0,
            personal_rating=HIGH_RATING_THRESHOLD,
            hidden=True,
        )
        seeds = get_seed_game_ids(user, db)
        assert rated_hidden.id not in seeds

    def test_fallback_excludes_hidden_when_only_hidden_has_playtime(self, db: Session):
        user = make_user(db)
        g = make_game(db, steam_appid=820)
        make_user_game(db, user, g, playtime_minutes=5, hidden=True)
        seeds = get_seed_game_ids(user, db)
        assert seeds == []

    def test_a_well_played_game_beyond_the_old_30_cap_is_still_a_seed(self, db: Session):
        """A low seed cap can silently exclude a strong genre/theme match
        by playtime rank alone, well outside the top of the list, letting
        a much weaker match win the "most similar" comparison by default.
        40 games here, all above the threshold — every single one must be
        a seed, not just the top 30."""
        user = make_user(db)
        games = []
        for i in range(40):
            game = make_game(db, steam_appid=100 + i)
            make_user_game(db, user, game, playtime_minutes=MIN_PLAYTIME_SEED + i)
            games.append(game)
        seeds = get_seed_game_ids(user, db)
        assert set(seeds) == {g.id for g in games}

    def test_seed_pool_still_has_a_sane_upper_bound(self, db: Session):
        """Removing the old undersized cap doesn't mean no cap at all —
        MAX_SEED_GAMES keeps this from growing unbounded for an
        exceptionally large library."""
        from recommender.hybrid import MAX_SEED_GAMES

        user = make_user(db)
        for i in range(MAX_SEED_GAMES + 20):
            game = make_game(db, steam_appid=1000 + i)
            make_user_game(db, user, game, playtime_minutes=MIN_PLAYTIME_SEED + i)
        seeds = get_seed_game_ids(user, db)
        assert len(seeds) == MAX_SEED_GAMES


class TestGetCandidateGameIds:
    def test_zero_playtime_games_are_candidates(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        make_user_game(db, user, game, playtime_minutes=0)
        candidates = get_candidate_game_ids(user, db, seed_ids=set())
        assert game.id in candidates

    def test_hidden_games_excluded_from_candidates(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=2)
        make_user_game(db, user, game, playtime_minutes=0, hidden=True)
        candidates = get_candidate_game_ids(user, db, seed_ids=set())
        assert game.id not in candidates

    def test_played_games_not_candidates(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=3)
        make_user_game(db, user, game, playtime_minutes=600, status="played")
        candidates = get_candidate_game_ids(user, db, seed_ids=set())
        # Has playtime > 0, so NOT in zero-playtime query
        assert game.id not in candidates

    def test_paused_game_is_never_a_candidate(self, db: Session):
        """My Library recommendations are unplayed backlog only (0 hours) —
        a paused game almost always carries real playtime, and belongs in
        Continue Playing instead (status in "playing"/"paused" there), not
        re-suggested as if it were something new to try."""
        user = make_user(db)
        game = make_game(db, steam_appid=4)
        make_user_game(db, user, game, playtime_minutes=60, status="paused")
        candidates = get_candidate_game_ids(user, db, seed_ids=set())
        assert game.id not in candidates

    def test_abandoned_game_is_never_a_candidate(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=6)
        make_user_game(db, user, game, playtime_minutes=30, status="abandoned")
        candidates = get_candidate_game_ids(user, db, seed_ids=set())
        assert game.id not in candidates

    def test_a_zero_hour_game_that_is_already_a_seed_is_not_a_candidate(self, db: Session):
        """A 0-hour game can become a seed via a high personal_rating alone
        (get_seed_game_ids's rated_rows path has no playtime requirement) —
        it shouldn't then also show up as a "new to try" candidate."""
        user = make_user(db)
        game = make_game(db, steam_appid=8)
        make_user_game(db, user, game, playtime_minutes=0, status="backlog")
        candidates = get_candidate_game_ids(user, db, seed_ids={game.id})
        assert game.id not in candidates

    def test_disliked_game_is_never_a_candidate(self, db: Session):
        """The UI says "Disliked. We'll recommend less like this" — a
        disliked game must be filtered from every candidate pool, or it
        can reappear in the very next batch unchanged."""
        from models import RecommendationFeedback

        user = make_user(db)
        game = make_game(db, steam_appid=9)
        make_user_game(db, user, game, playtime_minutes=0, status="backlog")
        db.add(RecommendationFeedback(user_id=user.id, game_id=game.id, feedback_type="dislike"))
        db.commit()

        candidates = get_candidate_game_ids(user, db, seed_ids=set())
        assert game.id not in candidates

    def test_dismissed_game_is_never_a_candidate(self, db: Session):
        """Dismiss must be filtered from every candidate pool, including
        the library backlog pool — not just discover/subscription — or a
        dismissed game keeps re-persisting into "My Library"
        recommendations."""
        from models import RecommendationFeedback

        user = make_user(db)
        game = make_game(db, steam_appid=10)
        make_user_game(db, user, game, playtime_minutes=0, status="backlog")
        db.add(RecommendationFeedback(user_id=user.id, game_id=game.id, feedback_type="dismiss"))
        db.commit()

        candidates = get_candidate_game_ids(user, db, seed_ids=set())
        assert game.id not in candidates

    def test_zero_playtime_playing_game_not_a_candidate(self, db: Session):
        """A PSN trophy-only sync artifact can have status="playing" with
        playtime_minutes=0 (achievements unlocked but no tracked playtime) —
        it's actively engaged, not untouched backlog, so it shouldn't be
        suggested as something new to try. It belongs in Continue Playing
        once real playtime/last_played data exists, not here."""
        user = make_user(db)
        game = make_game(db, steam_appid=7)
        make_user_game(db, user, game, playtime_minutes=0, status="playing")
        candidates = get_candidate_game_ids(user, db, seed_ids=set())
        assert game.id not in candidates


class TestGenerateRecommendations:
    def test_returns_empty_when_no_seeds(self, db: Session):
        user = make_user(db)
        results = generate_recommendations(user, db)
        assert results == []

    def test_returns_empty_when_no_candidates(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        # All games played — no backlog
        make_user_game(db, user, game, playtime_minutes=600)
        results = generate_recommendations(user, db)
        assert results == []

    def test_igdb_fallback_when_content_model_unavailable(self, db: Session):
        user = make_user(db)
        seed_game = make_game(db, steam_appid=1, genres=["Action"])
        backlog_game = make_game(db, steam_appid=2, genres=["RPG"], igdb_rating=88.0)
        make_user_game(db, user, seed_game, playtime_minutes=MIN_PLAYTIME_SEED + 30)
        make_user_game(db, user, backlog_game, playtime_minutes=0)

        # Patch recommend_content to return empty (simulates no trained
        # content model) and load_ranker_model to return None (simulates no
        # trained learned ranker — explicit, not just "whatever happens to be
        # on disk," since a real dev-container run can leave a real model
        # file behind and change this test's expected fallback score).
        # Also neutralize semantic blending and quality_prior_score — this
        # test is about the IGDB fallback CONTENT score specifically, not
        # the full 4-term blend (that's TestHybridScore's job).
        with (
            patch("recommender.hybrid.recommend_content", return_value=[]),
            patch("recommender.hybrid.load_ranker_model", return_value=(None, [], {}, None)),
            patch("recommender.hybrid._semantic_similarity_for", return_value=None),
            patch("recommender.hybrid.quality_prior_score", return_value=0.0),
        ):
            results = generate_recommendations(user, db)

        assert len(results) == 1
        assert results[0]["steam_appid"] == 2
        assert results[0]["content_score"] == round(88.0 / 100, 4)
        # weights: content=0.60, learned=0.0, quality=0.30 (mocked to 0.0),
        # novelty=0.10 * (1 - popularity_score=0.5 default) = 0.05.
        assert results[0]["score"] == round(0.60 * 0.88 + 0.10 * 0.5, 4)

    def test_a_real_zero_popularity_score_is_not_treated_as_unset(self, db: Session):
        """Regression: `game.popularity_score or 0.5` collapsed a real,
        legitimately-zero popularity_score (e.g. calculate_popularity_score
        for igdb_rating_count=0 — see its own docstring) down to the same
        0.5 neutral fallback as a genuinely-never-enriched (None) game,
        silently losing the maximally-novel signal a 0.0 actually carries."""
        user = make_user(db)
        seed_game = make_game(db, steam_appid=1, genres=["Action"])
        backlog_game = make_game(db, steam_appid=2, genres=["RPG"], igdb_rating=88.0)
        backlog_game.popularity_score = 0.0
        db.commit()
        make_user_game(db, user, seed_game, playtime_minutes=MIN_PLAYTIME_SEED + 30)
        make_user_game(db, user, backlog_game, playtime_minutes=0)

        with (
            patch("recommender.hybrid.recommend_content", return_value=[]),
            patch("recommender.hybrid.load_ranker_model", return_value=(None, [], {}, None)),
            patch("recommender.hybrid._semantic_similarity_for", return_value=None),
            patch("recommender.hybrid.quality_prior_score", return_value=0.0),
        ):
            results = generate_recommendations(user, db)

        assert len(results) == 1
        # novelty = 1 - popularity_score = 1 - 0.0 = 1.0, not the 0.5
        # fallback's 1 - 0.5 = 0.5.
        assert results[0]["novelty_score"] == 1.0

    def test_result_shape_matches_expected_fields(self, db: Session):
        user = make_user(db)
        seed_game = make_game(db, steam_appid=1)
        backlog_game = make_game(db, steam_appid=2, igdb_rating=75.0)
        make_user_game(db, user, seed_game, playtime_minutes=MIN_PLAYTIME_SEED + 30)
        make_user_game(db, user, backlog_game, playtime_minutes=0)

        with patch("recommender.hybrid.recommend_content", return_value=[]):
            results = generate_recommendations(user, db)

        assert len(results) >= 1
        rec = results[0]
        assert "game_id" in rec
        assert "steam_appid" in rec
        assert "name" in rec
        assert "score" in rec
        assert "als_score" in rec
        assert "content_score" in rec

    def test_n_limit_respected(self, db: Session):
        user = make_user(db)
        seed = make_game(db, steam_appid=1)
        make_user_game(db, user, seed, playtime_minutes=MIN_PLAYTIME_SEED + 30)

        # Create 10 backlog candidates — enough to exceed the n=3 limit
        for i in range(10):
            g = make_game(db, steam_appid=100 + i, igdb_rating=float(50 + i))
            make_user_game(db, user, g, playtime_minutes=0)

        with patch("recommender.hybrid.recommend_content", return_value=[]):
            results = generate_recommendations(user, db, n=3)

        # Must return exactly 3, not just "at most 3" (we have 10 candidates)
        assert len(results) == 3

    def test_repeatedly_delivered_ignored_game_ranks_below_an_equal_scoring_fresh_one(self, db: Session):
        """The end-to-end reason _repeat_delivery_penalties exists: two
        candidates tied on every score component must stop tying once one
        of them has been shown repeatedly and never liked — otherwise
        refreshing returns the identical order forever."""
        user = make_user(db)
        seed = make_game(db, steam_appid=1)
        make_user_game(db, user, seed, playtime_minutes=MIN_PLAYTIME_SEED + 30)

        stale = make_game(db, steam_appid=2)
        fresh = make_game(db, steam_appid=3)
        make_user_game(db, user, stale, playtime_minutes=0)
        make_user_game(db, user, fresh, playtime_minutes=0)

        for _ in range(3):
            make_recommendation_delivered(db, user, stale)

        with (
            patch(
                "recommender.hybrid.recommend_content",
                return_value=[(stale.id, 0.8), (fresh.id, 0.8)],
            ),
            patch("recommender.hybrid.load_ranker_model", return_value=(None, [], {}, None)),
        ):
            results = generate_recommendations(user, db, n=2)

        result_ids = [r["game_id"] for r in results]
        assert result_ids.index(fresh.id) < result_ids.index(stale.id)


class TestCandidateEmbeddingMemoization:
    """candidate_embedding_for is called independently from the scoring
    loop and diversity-badge assignment for the same candidate within one
    request (see _generate_ranked_recommendations / score_wishlist_
    discover_games) — an optional per-request cache dict avoids
    recomputing the same game's embedding twice."""

    def test_returns_the_cached_value_without_recomputing(self, db: Session):
        game = make_game(db, steam_appid=1)
        cache = {game.id: "cached-embedding"}

        with patch("recommender.hybrid.get_game_embedding") as mock_get_embedding:
            result = candidate_embedding_for(game, cache)

        assert result == "cached-embedding"
        mock_get_embedding.assert_not_called()

    def test_a_cache_miss_computes_and_stores_the_result(self, db: Session):
        game = make_game(db, steam_appid=1)
        cache: dict = {}

        with patch("recommender.hybrid.get_game_embedding", return_value="fresh-embedding") as mock_get_embedding:
            result = candidate_embedding_for(game, cache)

        assert result == "fresh-embedding"
        assert cache[game.id] == "fresh-embedding"
        mock_get_embedding.assert_called_once()

    def test_a_cached_none_result_is_not_recomputed(self, db: Session):
        """A candidate with no embedding at all (get_game_embedding and
        embed_game_metadata both return None) must still be memoized as
        None, not treated as an absent cache key and recomputed forever."""
        game = make_game(db, steam_appid=1)
        cache: dict = {}

        with (
            patch("recommender.hybrid.get_game_embedding", return_value=None) as mock_get_embedding,
            patch("recommender.hybrid.embed_game_metadata", return_value=None) as mock_embed,
        ):
            candidate_embedding_for(game, cache)
            candidate_embedding_for(game, cache)

        assert cache[game.id] is None
        mock_get_embedding.assert_called_once()
        mock_embed.assert_called_once()

    def test_without_a_cache_every_call_recomputes(self, db: Session):
        game = make_game(db, steam_appid=1)

        with patch("recommender.hybrid.get_game_embedding", return_value="e") as mock_get_embedding:
            candidate_embedding_for(game)
            candidate_embedding_for(game)

        assert mock_get_embedding.call_count == 2

    def test_generate_recommendations_computes_each_candidates_embedding_only_once(self, db: Session):
        """End-to-end: the scoring loop (semantic similarity) and the
        diversity-badge loop both run over every candidate that makes the
        final batch — without the shared cache this would be 2 calls per
        candidate, not 1."""
        user = make_user(db)
        seed = make_game(db, steam_appid=1)
        make_user_game(db, user, seed, playtime_minutes=MIN_PLAYTIME_SEED + 30)

        backlog_a = make_game(db, steam_appid=101, igdb_rating=80.0)
        backlog_b = make_game(db, steam_appid=102, igdb_rating=75.0)
        make_user_game(db, user, backlog_a, playtime_minutes=0)
        make_user_game(db, user, backlog_b, playtime_minutes=0)

        with (
            patch("recommender.hybrid.recommend_content", return_value=[]),
            patch("recommender.hybrid.get_game_embedding", return_value=None) as mock_get_embedding,
            patch("recommender.hybrid.embed_game_metadata", return_value=None),
        ):
            results = generate_recommendations(user, db, n=10)

        assert len(results) == 2
        assert mock_get_embedding.call_count == 2


class TestGetContinuePlayingRecommendations:
    """
    Resurfaces "playing" or "paused" games the user has quietly stopped
    touching — started, matches their taste, then let it sit. Distinct
    from generate_recommendations, which only draws from unplayed backlog
    (0 hours) and never looks back at what's already been started.
    """

    def test_returns_empty_when_no_playing_games(self, db: Session):
        user = make_user(db)
        results = get_continue_playing_recommendations(user, db)
        assert results == []

    def test_excludes_recently_played_games(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game, playtime_minutes=300, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=CONTINUE_PLAYING_MIN_STALENESS_DAYS - 1)
        db.commit()

        results = get_continue_playing_recommendations(user, db)
        assert results == []

    def test_excludes_games_with_no_last_played(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        make_user_game(db, user, game, playtime_minutes=300, status="playing")
        # last_played left unset — no signal to judge staleness from.

        results = get_continue_playing_recommendations(user, db)
        assert results == []

    def test_includes_stale_playing_game(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game, playtime_minutes=300, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()

        results = get_continue_playing_recommendations(user, db)
        assert len(results) == 1
        assert results[0]["game_id"] == game.id
        assert results[0]["days_since_played"] == 60

    def test_includes_status_and_completion_fields(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game, playtime_minutes=300, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        ug.achievement_count = 50
        ug.achievement_unlocked = 47
        db.commit()

        results = get_continue_playing_recommendations(user, db)
        assert results[0]["status"] == "playing"
        assert results[0]["achievement_count"] == 50
        assert results[0]["achievement_unlocked"] == 47
        assert results[0]["completion_percent"] == 94
        assert results[0]["completion_kind"] == "achievements"
        assert results[0]["completion_tier"] == "edge_of_done"

    def test_hltb_fallback_when_no_achievements(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1, hltb_main=15.0)
        ug = make_user_game(db, user, game, playtime_minutes=int(15 * 0.8 * 60), status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()

        results = get_continue_playing_recommendations(user, db)
        assert results[0]["completion_kind"] == "hltb"
        assert results[0]["completion_tier"] == "deep"
        assert results[0]["hltb_progress_ratio"] == 0.8

    def test_unknown_completion_when_no_signal_at_all(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1, hltb_main=None)
        ug = make_user_game(db, user, game, playtime_minutes=300, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()

        results = get_continue_playing_recommendations(user, db)
        assert results[0]["completion_kind"] == "unknown"
        assert results[0]["completion_percent"] is None

    def test_has_dlc_reflects_igdb_dlc_ids(self, db: Session):
        user = make_user(db)
        with_dlc = make_game(db, steam_appid=1, igdb_dlc_ids=[111, 222])
        ug = make_user_game(db, user, with_dlc, playtime_minutes=300, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()

        results = get_continue_playing_recommendations(user, db)
        assert results[0]["has_dlc"] is True

    def test_has_dlc_false_when_no_igdb_dlc_ids(self, db: Session):
        user = make_user(db)
        no_dlc = make_game(db, steam_appid=1, igdb_dlc_ids=None)
        ug = make_user_game(db, user, no_dlc, playtime_minutes=300, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()

        results = get_continue_playing_recommendations(user, db)
        assert results[0]["has_dlc"] is False

    def test_multi_source_game_does_not_report_a_summed_total(self, db: Session):
        """A game owned on two platforms must never state a total that's
        the sum of both platforms' own achievement lists."""
        from models import UserGameSource

        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game, playtime_minutes=300, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        ug.achievement_count = 102
        ug.achievement_unlocked = 57
        db.add(UserGameSource(
            user_game_id=ug.id, platform="steam", platform_game_id="1",
            achievements_total=51, achievements_unlocked=47,
        ))
        db.commit()

        results = get_continue_playing_recommendations(user, db)
        assert results[0]["achievement_count"] == 51
        assert results[0]["achievement_unlocked"] == 47

    def test_excludes_non_started_statuses(self, db: Session):
        user = make_user(db)
        backlog_game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, backlog_game, playtime_minutes=300, status="backlog")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()

        results = get_continue_playing_recommendations(user, db)
        assert results == []

    def test_includes_stale_paused_game(self, db: Session):
        """A game the player deliberately paused still belongs here, not
        under My Library — it's not something new to try, it's something
        already started that could be picked back up."""
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game, playtime_minutes=300, status="paused")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()

        results = get_continue_playing_recommendations(user, db)
        assert len(results) == 1
        assert results[0]["game_id"] == game.id

    def test_excludes_hidden_games(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game, playtime_minutes=300, status="playing", hidden=True)
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()

        results = get_continue_playing_recommendations(user, db)
        assert results == []

    def test_candidate_excluded_from_its_own_taste_fit_comparison(self, db: Session):
        """Without self-exclusion, a "playing" game (itself a seed, per
        get_seed_game_ids' playtime threshold) would be compared against a
        seed set that includes itself, trivially inflating its own fit."""
        user = make_user(db)
        game = make_game(db, steam_appid=1, genres=["Action"], themes=["Fantasy"])
        other_seed = make_game(db, steam_appid=2, genres=["Puzzle"], themes=["Comedy"])
        ug = make_user_game(db, user, game, playtime_minutes=MIN_PLAYTIME_SEED + 30, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        make_user_game(db, user, other_seed, playtime_minutes=MIN_PLAYTIME_SEED + 30, status="played")
        db.commit()

        with patch("recommender.hybrid.similarity_scores_for_ids", return_value={}) as mock_sim:
            get_continue_playing_recommendations(user, db)
            mock_sim.assert_called_once()
            called_seed_ids, called_target_ids = mock_sim.call_args[0]
            assert game.id not in called_seed_ids
            assert other_seed.id in called_seed_ids
            assert called_target_ids == [game.id]

    def test_n_limit_respected(self, db: Session):
        user = make_user(db)
        for i in range(5):
            g = make_game(db, steam_appid=100 + i)
            ug = make_user_game(db, user, g, playtime_minutes=300, status="playing")
            ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()

        results = get_continue_playing_recommendations(user, db, n=2)
        assert len(results) == 2

    def test_higher_staleness_ranks_first_when_taste_fit_tied(self, db: Session):
        user = make_user(db)
        stale_game = make_game(db, steam_appid=1)
        less_stale_game = make_game(db, steam_appid=2)
        ug_stale = make_user_game(db, user, stale_game, playtime_minutes=300, status="playing")
        ug_stale.last_played = datetime.now(timezone.utc) - timedelta(days=180)
        ug_less_stale = make_user_game(db, user, less_stale_game, playtime_minutes=300, status="playing")
        ug_less_stale.last_played = datetime.now(timezone.utc) - timedelta(days=CONTINUE_PLAYING_MIN_STALENESS_DAYS)
        db.commit()

        results = get_continue_playing_recommendations(user, db)
        result_ids = [r["game_id"] for r in results]
        assert result_ids.index(stale_game.id) < result_ids.index(less_stale_game.id)

    # ── See specs/enhanced-recommendations.md Phase 7 Round 3: investment-
    # led ranking, reserved slots, rotation, MMR ─────────────────────────

    def _stale(self, db, user, game, *, playtime=300, days=60, unlocked=None, total=None, **ug_kwargs):
        ug = make_user_game(db, user, game, playtime_minutes=playtime, status="playing", **ug_kwargs)
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=days)
        if total is not None:
            ug.achievement_count = total
            ug.achievement_unlocked = unlocked
        db.commit()
        return ug

    def test_midway_outranks_early_at_equal_taste_and_staleness(self, db: Session):
        user = make_user(db)
        early = make_game(db, steam_appid=1, name="Early")
        midway = make_game(db, steam_appid=2, name="Midway")
        self._stale(db, user, early, unlocked=1, total=10)
        self._stale(db, user, midway, unlocked=6, total=10)

        with patch("recommender.hybrid.similarity_scores_for_ids", return_value={}):
            results = get_continue_playing_recommendations(user, db)
        assert [r["game_id"] for r in results] == [midway.id, early.id]
        assert results[0]["investment_score"] > results[1]["investment_score"]

    def test_favorite_flips_a_tie(self, db: Session):
        user = make_user(db)
        plain = make_game(db, steam_appid=1, name="Plain")
        fav = make_game(db, steam_appid=2, name="Fav")
        self._stale(db, user, plain, unlocked=6, total=10)
        self._stale(db, user, fav, unlocked=6, total=10, is_favorite=True)

        with patch("recommender.hybrid.similarity_scores_for_ids", return_value={}):
            results = get_continue_playing_recommendations(user, db)
        assert results[0]["game_id"] == fav.id

    def test_low_personal_rating_ranks_lower(self, db: Session):
        user = make_user(db)
        liked = make_game(db, steam_appid=1, name="Liked")
        disliked = make_game(db, steam_appid=2, name="Disliked")
        self._stale(db, user, liked, unlocked=6, total=10)
        self._stale(db, user, disliked, unlocked=6, total=10, personal_rating=3)

        with patch("recommender.hybrid.similarity_scores_for_ids", return_value={}):
            results = get_continue_playing_recommendations(user, db)
        assert [r["game_id"] for r in results] == [liked.id, disliked.id]

    def test_finished_game_is_never_nudged(self, db: Session):
        user = make_user(db)
        done = make_game(db, steam_appid=1, name="Done")
        self._stale(db, user, done, unlocked=10, total=10)

        results = get_continue_playing_recommendations(user, db)
        assert results == []

    def test_staleness_still_separates_games_untouched_over_a_year(self, db: Session):
        """The old exp(-days/60) rounded to 3dp was a flat 1.000 past ~15
        months — the exact reason the lane was a pure taste_fit sort."""
        user = make_user(db)
        a = make_game(db, steam_appid=1)
        b = make_game(db, steam_appid=2)
        self._stale(db, user, a, days=457)
        self._stale(db, user, b, days=900)

        results = get_continue_playing_recommendations(user, db)
        by_id = {r["game_id"]: r for r in results}
        assert by_id[b.id]["staleness_score"] > by_id[a.id]["staleness_score"]
        assert by_id[a.id]["staleness_score"] < 1.0

    def test_barely_started_games_get_a_reserved_minority_of_slots(self, db: Session):
        from recommender.hybrid import CONTINUE_PLAYING_BARELY_STARTED_SLOTS

        user = make_user(db)
        for i in range(10):
            self._stale(db, user, make_game(db, steam_appid=100 + i), playtime=300)
        for i in range(10):
            self._stale(db, user, make_game(db, steam_appid=200 + i), playtime=30)

        with patch("recommender.hybrid.similarity_scores_for_ids", return_value={}):
            results = get_continue_playing_recommendations(user, db, n=10)
        flags = [r["barely_started"] for r in results]
        assert len(results) == 10
        assert flags.count(True) == CONTINUE_PLAYING_BARELY_STARTED_SLOTS
        # In-progress first, barely-started at the tail.
        assert flags == [False] * (10 - CONTINUE_PLAYING_BARELY_STARTED_SLOTS) + [True] * CONTINUE_PLAYING_BARELY_STARTED_SLOTS

    def test_in_progress_tops_up_when_few_barely_started_games_exist(self, db: Session):
        user = make_user(db)
        for i in range(10):
            self._stale(db, user, make_game(db, steam_appid=100 + i), playtime=300)
        for i in range(2):
            self._stale(db, user, make_game(db, steam_appid=200 + i), playtime=30)

        with patch("recommender.hybrid.similarity_scores_for_ids", return_value={}):
            results = get_continue_playing_recommendations(user, db, n=10)
        flags = [r["barely_started"] for r in results]
        assert flags.count(True) == 2
        assert flags.count(False) == 8

    def test_barely_started_tops_up_when_few_in_progress_games_exist(self, db: Session):
        user = make_user(db)
        for i in range(2):
            self._stale(db, user, make_game(db, steam_appid=100 + i), playtime=300)
        for i in range(10):
            self._stale(db, user, make_game(db, steam_appid=200 + i), playtime=30)

        with patch("recommender.hybrid.similarity_scores_for_ids", return_value={}):
            results = get_continue_playing_recommendations(user, db, n=10)
        flags = [r["barely_started"] for r in results]
        assert flags.count(False) == 2
        assert flags.count(True) == 8

    def test_repeat_delivery_penalties_applied_against_the_lanes_own_context(self, db: Session):
        from recommender.hybrid import CONTINUE_PLAYING_CONTEXT

        user = make_user(db)
        shown_a_lot = make_game(db, steam_appid=1, name="Shown A Lot")
        fresh = make_game(db, steam_appid=2, name="Fresh")
        self._stale(db, user, shown_a_lot, unlocked=6, total=10)
        self._stale(db, user, fresh, unlocked=6, total=10)

        with (
            patch("recommender.hybrid.similarity_scores_for_ids", return_value={}),
            patch("recommender.hybrid._repeat_delivery_penalties", return_value={shown_a_lot.id: 0.5}) as mock_pen,
        ):
            results = get_continue_playing_recommendations(user, db)

        assert mock_pen.call_args.kwargs["context"] == CONTINUE_PLAYING_CONTEXT
        assert [r["game_id"] for r in results] == [fresh.id, shown_a_lot.id]

    def test_mmr_reranks_with_theme_and_tag_keys(self, db: Session):
        from recommender.hybrid import CONTINUE_PLAYING_MMR_LAMBDA, CONTINUE_PLAYING_GENRE_CAP_RATIO

        user = make_user(db)
        for i in range(3):
            self._stale(db, user, make_game(db, steam_appid=100 + i), playtime=300)

        def passthrough(rows, **kwargs):
            return rows[: kwargs["top_k"]]

        with (
            patch("recommender.hybrid.similarity_scores_for_ids", return_value={}),
            patch("recommender.hybrid.mmr_rerank", side_effect=passthrough) as mock_mmr,
        ):
            results = get_continue_playing_recommendations(user, db)

        assert len(results) == 3
        kwargs = mock_mmr.call_args.kwargs
        assert kwargs["theme_key"] == "themes"
        assert kwargs["tags_key"] == "steam_tags"
        assert kwargs["lambda_param"] == CONTINUE_PLAYING_MMR_LAMBDA
        assert kwargs["genre_cap_ratio"] == CONTINUE_PLAYING_GENRE_CAP_RATIO

    def test_rows_expose_ranking_terms_and_hide_mmr_inputs(self, db: Session):
        user = make_user(db)
        self._stale(db, user, make_game(db, steam_appid=1), unlocked=6, total=10)

        results = get_continue_playing_recommendations(user, db)
        row = results[0]
        assert 0.0 <= row["investment_score"] <= 1.0
        assert 0.0 <= row["quality_score"] <= 1.0
        assert row["barely_started"] is False
        for mmr_only in ("genres", "themes", "steam_tags"):
            assert mmr_only not in row


class TestContinuePlayingRankingHelpers:
    def test_investment_ladder_prefers_more_progress(self):
        from recommender.hybrid import _continue_playing_investment

        tiers = ["edge_of_done", "deep", "midway", "past_main_story", "early", None]
        scores = [_continue_playing_investment(t, False, None) for t in tiers]
        assert scores == sorted(scores, reverse=True)
        assert scores[-1] > 0.0

    def test_favorite_and_rating_bonuses_and_penalty(self):
        from recommender.hybrid import (
            _continue_playing_investment, CONTINUE_PLAYING_FAVORITE_BONUS,
            CONTINUE_PLAYING_RATED_BONUS, CONTINUE_PLAYING_LOW_RATING_PENALTY,
        )

        base = _continue_playing_investment("midway", False, None)
        assert _continue_playing_investment("midway", True, None) == pytest.approx(base + CONTINUE_PLAYING_FAVORITE_BONUS)
        assert _continue_playing_investment("midway", False, 8) == pytest.approx(base + CONTINUE_PLAYING_RATED_BONUS)
        assert _continue_playing_investment("midway", False, 3) == pytest.approx(base - CONTINUE_PLAYING_LOW_RATING_PENALTY)
        # A favorite at the top of the ladder clamps at 1.0, never above.
        assert _continue_playing_investment("edge_of_done", True, 10) == 1.0

    def test_staleness_is_log_scale_monotonic_and_saturates_at_two_years(self):
        from recommender.hybrid import _continue_playing_staleness, CONTINUE_PLAYING_MIN_STALENESS_DAYS

        floor = _continue_playing_staleness(CONTINUE_PLAYING_MIN_STALENESS_DAYS)
        assert 0.0 < floor < 0.2
        assert _continue_playing_staleness(180) < _continue_playing_staleness(365) < _continue_playing_staleness(457) < _continue_playing_staleness(700)
        assert _continue_playing_staleness(730) == 1.0
        assert _continue_playing_staleness(5000) == 1.0

    def test_barely_started_needs_low_playtime_and_no_real_progress(self):
        from recommender.hybrid import _is_barely_started

        assert _is_barely_started(30, "early") is True
        assert _is_barely_started(30, None) is True
        assert _is_barely_started(300, "early") is False
        # Console title: 0 tracked minutes but real trophy progress.
        assert _is_barely_started(0, "midway") is False


class TestRepeatDeliveryPenalties:
    """
    A small decaying score penalty for games delivered repeatedly across the
    user's last few batches without a subsequent like — so refreshing feels
    alive instead of returning the identical list every time.
    """

    def test_no_deliveries_returns_empty(self, db: Session):
        user = make_user(db)
        assert _repeat_delivery_penalties(user.id, db) == {}

    def test_single_delivery_gets_no_penalty(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        make_recommendation_delivered(db, user, game)
        assert _repeat_delivery_penalties(user.id, db) == {}

    def test_repeated_delivery_with_no_view_data_gets_the_steeper_unviewed_penalty(self, db: Session):
        """No RecommendationViewed/Interacted rows at all — confirmed zero
        views, not just "no data yet" — the steepest of the two tiers."""
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        for _ in range(3):
            make_recommendation_delivered(db, user, game)

        penalties = _repeat_delivery_penalties(user.id, db)
        assert penalties[game.id] == pytest.approx(_ROTATION_PENALTY_PER_REPEAT_UNVIEWED * 2)

    def test_unviewed_penalty_is_capped(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        for _ in range(50):
            make_recommendation_delivered(db, user, game)

        penalties = _repeat_delivery_penalties(user.id, db)
        assert penalties[game.id] == _ROTATION_PENALTY_CAP_UNVIEWED

    def test_repeated_delivery_with_at_least_one_view_gets_the_baseline_penalty(self, db: Session):
        """Viewed at least once across the lookback window — was actually
        looked at, so it gets the gentler baseline treatment, not the
        steeper unviewed-repeat penalty."""
        from models import RecommendationViewed

        user = make_user(db)
        game = make_game(db, steam_appid=1)
        delivered_rows = [make_recommendation_delivered(db, user, game) for _ in range(3)]
        db.add(RecommendationViewed(delivered_id=delivered_rows[0].id))
        db.commit()

        penalties = _repeat_delivery_penalties(user.id, db)
        assert penalties[game.id] == pytest.approx(_ROTATION_PENALTY_PER_REPEAT * 2)

    def test_interacted_game_is_never_penalized(self, db: Session):
        """A real click/save is as strong a "keep showing me this" signal as
        a like — clears the penalty the same way, even with zero views."""
        from models import RecommendationInteracted

        user = make_user(db)
        game = make_game(db, steam_appid=1)
        delivered_rows = [make_recommendation_delivered(db, user, game) for _ in range(5)]
        db.add(RecommendationInteracted(delivered_id=delivered_rows[0].id, interaction_type="click"))
        db.commit()

        assert _repeat_delivery_penalties(user.id, db) == {}

    def test_liked_game_is_never_penalized(self, db: Session):
        from models import RecommendationFeedback

        user = make_user(db)
        game = make_game(db, steam_appid=1)
        for _ in range(5):
            make_recommendation_delivered(db, user, game)
        db.add(RecommendationFeedback(user_id=user.id, game_id=game.id, feedback_type="like"))
        db.commit()

        assert _repeat_delivery_penalties(user.id, db) == {}

    def test_deliveries_outside_lookback_window_are_ignored(self, db: Session):
        from datetime import datetime, timedelta, timezone

        user = make_user(db)
        old_game = make_game(db, steam_appid=1)
        for _ in range(2):
            old_delivery = make_recommendation_delivered(db, user, old_game)
            old_delivery.delivered_at = datetime.now(timezone.utc) - timedelta(days=30)
        db.commit()

        # 5 more recent, distinct batches that don't include old_game — fills
        # the lookback window entirely with batches that predate old_game's.
        for i in range(5):
            filler_game = make_game(db, steam_appid=100 + i)
            make_recommendation_delivered(db, user, filler_game)

        penalties = _repeat_delivery_penalties(user.id, db)
        assert old_game.id not in penalties

    # ── Per-lane rotation windows (RecommendationDelivered.context) ───────

    def test_context_rows_are_invisible_to_the_default_stream(self, db: Session):
        """Continue Playing writes its own context — those rows must not
        crowd library/discover/new-releases out of their 5-batch window."""
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        for _ in range(3):
            make_recommendation_delivered(db, user, game, context="continue_playing")

        assert _repeat_delivery_penalties(user.id, db) == {}

    def test_default_stream_rows_are_invisible_to_a_context(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        for _ in range(3):
            make_recommendation_delivered(db, user, game)

        assert _repeat_delivery_penalties(user.id, db, context="continue_playing") == {}

    def test_penalized_within_its_own_context(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        for _ in range(3):
            make_recommendation_delivered(db, user, game, context="continue_playing")

        penalties = _repeat_delivery_penalties(user.id, db, context="continue_playing")
        assert penalties[game.id] == pytest.approx(_ROTATION_PENALTY_PER_REPEAT_UNVIEWED * 2)

    def test_lookback_window_is_per_context(self, db: Session):
        """Five newer batches from the OTHER lane must not evict this
        lane's own history from its window."""
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        for _ in range(2):
            make_recommendation_delivered(db, user, game, context="continue_playing")
        for i in range(5):
            make_recommendation_delivered(db, user, make_game(db, steam_appid=100 + i))

        penalties = _repeat_delivery_penalties(user.id, db, context="continue_playing")
        assert game.id in penalties


class TestSaveRecommendations:
    def test_saves_recommendations_to_db(self, db: Session):
        from models import Recommendation
        user = make_user(db)
        game = make_game(db, steam_appid=300)

        recs = [{
            "game_id": game.id,
            "steam_appid": 300,
            "name": "Test Game",
            "header_image": None,
            "score": 0.85,
            "als_score": 0.0,
            "content_score": 0.85,
        }]

        save_recommendations(user, db, recs)
        saved = db.query(Recommendation).filter(Recommendation.user_id == user.id).all()
        assert len(saved) == 1
        assert saved[0].steam_appid == 300
        assert abs(saved[0].score - 0.85) < 0.001

    def test_replaces_previous_recommendations(self, db: Session):
        from models import Recommendation
        user = make_user(db)
        game1 = make_game(db, steam_appid=301)
        game2 = make_game(db, steam_appid=302)

        first_recs = [{"game_id": game1.id, "steam_appid": 301, "name": "Old Game", "header_image": None, "score": 0.7, "als_score": 0.0, "content_score": 0.7}]
        save_recommendations(user, db, first_recs)

        second_recs = [{"game_id": game2.id, "steam_appid": 302, "name": "New Game", "header_image": None, "score": 0.9, "als_score": 0.0, "content_score": 0.9}]
        save_recommendations(user, db, second_recs)

        saved = db.query(Recommendation).filter(Recommendation.user_id == user.id).all()
        assert len(saved) == 1
        assert saved[0].steam_appid == 302

    def test_saves_a_recommendation_for_a_game_with_no_steam_appid(self, db: Session):
        """Xbox and PSN games have no Steam appid at all — a recommendation
        for one of those used to violate a NOT NULL constraint on
        steam_appid and roll back the entire batch (not just this row)."""
        from models import Recommendation
        user = make_user(db)
        game = make_game(db, steam_appid=None, name="An Xbox Exclusive")

        recs = [{
            "game_id": game.id,
            "steam_appid": None,
            "name": "An Xbox Exclusive",
            "header_image": None,
            "score": 0.6,
            "als_score": 0.0,
            "content_score": 0.6,
        }]

        save_recommendations(user, db, recs)
        saved = db.query(Recommendation).filter(Recommendation.user_id == user.id).all()
        assert len(saved) == 1
        assert saved[0].steam_appid is None
        assert saved[0].game_id == game.id

    def test_attributes_a_null_appid_recommendation_to_the_right_game(self, db: Session):
        """Regression: save_recommendations used to re-look-up the Game row
        by `Game.steam_appid == rec["steam_appid"]`, which for None becomes
        an `IS NULL` filter — matching *some* null-appid game, not
        necessarily the one the recommendation was generated for. It must
        use the game_id already carried on the rec instead."""
        from models import Recommendation
        user = make_user(db)
        decoy = make_game(db, steam_appid=None, name="A Different Null-Appid Game")
        target = make_game(db, steam_appid=None, name="The Actual Recommended Game")

        recs = [{
            "game_id": target.id,
            "steam_appid": None,
            "name": target.name,
            "header_image": None,
            "score": 0.6,
            "als_score": 0.0,
            "content_score": 0.6,
        }]

        save_recommendations(user, db, recs)
        saved = db.query(Recommendation).filter(Recommendation.user_id == user.id).one()
        assert saved.game_id == target.id
        assert saved.game_id != decoy.id

    def test_persists_comparison_strength_and_top_similar_game(self, db: Session):
        from models import Recommendation

        user = make_user(db)
        seed = make_game(db, steam_appid=1, themes=["Fantasy", "Action"], name="Seed")
        make_user_game(db, user, seed, playtime_minutes=MIN_PLAYTIME_SEED + 30)
        candidate = make_game(db, steam_appid=2, themes=["Fantasy", "Action"], name="Candidate")

        recs = [{
            "game_id": candidate.id, "steam_appid": 2, "name": "Candidate", "header_image": None,
            "score": 0.8, "als_score": 0.0, "content_score": 0.8,
        }]

        with patch("recommender.hybrid.most_similar_seed_games_blended", return_value=[(seed.id, 0.9)]):
            save_recommendations(user, db, recs)

        saved = db.query(Recommendation).filter(Recommendation.user_id == user.id).one()
        assert saved.top_similar_game_id == seed.id
        # Identical themes -> Jaccard 1.0 -> strong.
        assert saved.comparison_strength == "strong"

    def test_no_seed_games_leaves_comparison_fields_null(self, db: Session):
        """No played games at all — nothing to compare against, so this
        must not crash or fabricate a comparison."""
        from models import Recommendation

        user = make_user(db)
        candidate = make_game(db, steam_appid=1, name="Candidate")
        recs = [{
            "game_id": candidate.id, "steam_appid": 1, "name": "Candidate", "header_image": None,
            "score": 0.8, "als_score": 0.0, "content_score": 0.8,
        }]

        save_recommendations(user, db, recs)

        saved = db.query(Recommendation).filter(Recommendation.user_id == user.id).one()
        assert saved.top_similar_game_id is None
        assert saved.comparison_strength is None


class TestReplaceDislikedRecommendation:
    """give_feedback (api/recommendations.py) calls this after writing a
    dislike/dismiss RecommendationFeedback row — these tests assume that
    row already exists, matching the real call order."""

    def test_returns_none_when_no_persisted_recommendation_for_game(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        assert replace_disliked_recommendation(user, db, game.id) is None

    def test_removes_the_disliked_row_and_backfills_with_a_fresh_candidate(self, db: Session):
        from models import Recommendation, RecommendationFeedback
        user = make_user(db)
        seed = make_game(db, steam_appid=1)
        make_user_game(db, user, seed, playtime_minutes=MIN_PLAYTIME_SEED + 30)

        disliked = make_game(db, steam_appid=2)
        replacement = make_game(db, steam_appid=3)
        make_user_game(db, user, disliked, playtime_minutes=0)
        make_user_game(db, user, replacement, playtime_minutes=0)

        save_recommendations(user, db, [{
            "game_id": disliked.id, "steam_appid": 2, "name": "Disliked",
            "header_image": None, "score": 0.5, "als_score": 0.0, "content_score": 0.5,
        }])
        batch_id = db.query(Recommendation).filter(Recommendation.user_id == user.id).one().generation_batch_id

        db.add(RecommendationFeedback(user_id=user.id, game_id=disliked.id, feedback_type="dislike"))
        db.commit()

        with patch("recommender.hybrid.recommend_content", return_value=[]):
            result = replace_disliked_recommendation(user, db, disliked.id)

        assert result is not None
        assert result["game_id"] == replacement.id

        saved = db.query(Recommendation).filter(Recommendation.user_id == user.id).all()
        assert len(saved) == 1
        assert saved[0].game_id == replacement.id
        # Same batch — a rotation/dedup pass looking at this batch's id
        # must not see this as a brand-new delivery.
        assert saved[0].generation_batch_id == batch_id

    def test_returns_none_when_candidate_pool_is_exhausted(self, db: Session):
        from models import Recommendation, RecommendationFeedback
        user = make_user(db)
        seed = make_game(db, steam_appid=1)
        make_user_game(db, user, seed, playtime_minutes=MIN_PLAYTIME_SEED + 30)

        disliked = make_game(db, steam_appid=2)
        make_user_game(db, user, disliked, playtime_minutes=0)

        save_recommendations(user, db, [{
            "game_id": disliked.id, "steam_appid": 2, "name": "Disliked",
            "header_image": None, "score": 0.5, "als_score": 0.0, "content_score": 0.5,
        }])
        db.add(RecommendationFeedback(user_id=user.id, game_id=disliked.id, feedback_type="dislike"))
        db.commit()

        with patch("recommender.hybrid.recommend_content", return_value=[]):
            result = replace_disliked_recommendation(user, db, disliked.id)

        assert result is None
        # The disliked row is still gone even though nothing could
        # backfill it — better an honestly-shorter list than a stale one.
        assert db.query(Recommendation).filter(Recommendation.user_id == user.id).all() == []

    def test_replacement_gets_a_comparison_strength_classification(self, db: Session):
        """The replacement row deserves the same comparison-strength
        classification (see specs/enhanced-recommendations.md Phase 4)
        as any row save_recommendations persists
        — otherwise a live-replaced rec would silently never contribute
        to the weak-comparison rate."""
        from models import Recommendation, RecommendationFeedback

        user = make_user(db)
        seed = make_game(db, steam_appid=1, themes=["Fantasy", "Action"])
        make_user_game(db, user, seed, playtime_minutes=MIN_PLAYTIME_SEED + 30)

        disliked = make_game(db, steam_appid=2)
        replacement = make_game(db, steam_appid=3, themes=["Fantasy", "Action"])
        make_user_game(db, user, disliked, playtime_minutes=0)
        make_user_game(db, user, replacement, playtime_minutes=0)

        save_recommendations(user, db, [{
            "game_id": disliked.id, "steam_appid": 2, "name": "Disliked",
            "header_image": None, "score": 0.5, "als_score": 0.0, "content_score": 0.5,
        }])
        db.add(RecommendationFeedback(user_id=user.id, game_id=disliked.id, feedback_type="dislike"))
        db.commit()

        with (
            patch("recommender.hybrid.recommend_content", return_value=[]),
            patch("recommender.hybrid.most_similar_seed_games_blended", return_value=[(seed.id, 0.9)]),
        ):
            replace_disliked_recommendation(user, db, disliked.id)

        saved = db.query(Recommendation).filter(Recommendation.user_id == user.id).one()
        assert saved.game_id == replacement.id
        assert saved.top_similar_game_id == seed.id
        assert saved.comparison_strength == "strong"

    def test_does_not_reintroduce_a_game_already_in_the_batch(self, db: Session):
        """Without excluding the rest of the current batch's game_ids, the
        replacement pass could re-pick a game already recommended
        elsewhere in the same list — a duplicate card."""
        from models import Recommendation, RecommendationFeedback
        user = make_user(db)
        seed = make_game(db, steam_appid=1)
        make_user_game(db, user, seed, playtime_minutes=MIN_PLAYTIME_SEED + 30)

        disliked = make_game(db, steam_appid=2)
        already_in_batch = make_game(db, steam_appid=3, igdb_rating=95.0)
        replacement = make_game(db, steam_appid=4, igdb_rating=50.0)
        make_user_game(db, user, disliked, playtime_minutes=0)
        make_user_game(db, user, already_in_batch, playtime_minutes=0)
        make_user_game(db, user, replacement, playtime_minutes=0)

        save_recommendations(user, db, [
            {"game_id": disliked.id, "steam_appid": 2, "name": "Disliked", "header_image": None, "score": 0.5, "als_score": 0.0, "content_score": 0.5},
            {"game_id": already_in_batch.id, "steam_appid": 3, "name": "Already In Batch", "header_image": None, "score": 0.9, "als_score": 0.0, "content_score": 0.9},
        ])
        db.add(RecommendationFeedback(user_id=user.id, game_id=disliked.id, feedback_type="dislike"))
        db.commit()

        with patch("recommender.hybrid.recommend_content", return_value=[]):
            result = replace_disliked_recommendation(user, db, disliked.id)

        # already_in_batch would score higher on IGDB fallback content —
        # it must still be skipped since it's already in the list.
        assert result is not None
        assert result["game_id"] == replacement.id

        saved_ids = {r.game_id for r in db.query(Recommendation).filter(Recommendation.user_id == user.id).all()}
        assert saved_ids == {already_in_batch.id, replacement.id}


class TestRetrainModels:
    def test_logs_warning_when_no_igdb_enriched_games(self, db: Session):
        from unittest.mock import patch
        with patch("recommender.hybrid.train_content_model") as mock_train:
            retrain_models(db)
        mock_train.assert_not_called()

    def test_trains_content_model_when_igdb_games_exist(self, db: Session):
        from unittest.mock import patch, MagicMock
        make_game(db, steam_appid=1)

        mock_vectorizer = MagicMock()
        mock_matrix = MagicMock()
        mock_meta = [{"id": 1}]

        with (
            patch("recommender.hybrid.train_content_model", return_value=(mock_vectorizer, mock_matrix, mock_meta)),
            patch("recommender.hybrid.save_content_model"),
        ):
            retrain_models(db)

    def test_includes_steam_tags_in_content_model_training_data(self, db: Session):
        """steam_tags carries real mechanic/difficulty signal (Souls-like,
        Roguelike) genres/themes alone don't — must reach the TF-IDF model."""
        from unittest.mock import patch, MagicMock
        make_game(db, steam_appid=1, steam_tags=["Souls-like", "Difficult"])

        with (
            patch("recommender.hybrid.train_content_model", return_value=(MagicMock(), MagicMock(), [])) as mock_train,
            patch("recommender.hybrid.save_content_model"),
        ):
            retrain_models(db)

        games_data = mock_train.call_args[0][0]
        assert games_data[0]["steam_tags"] == ["Souls-like", "Difficult"]

    def test_trains_als_model_when_enough_interactions(self, db: Session):
        from unittest.mock import patch, MagicMock
        user = make_user(db)
        for i in range(6):
            game = make_game(db, steam_appid=200 + i)
            make_user_game(db, user, game, playtime_minutes=60 * (i + 1))

        mock_als = MagicMock()
        mock_meta = {}
        mock_matrix = MagicMock()

        with (
            patch("recommender.hybrid.train_content_model", return_value=(MagicMock(), MagicMock(), [])),
            patch("recommender.hybrid.save_content_model"),
            patch("recommender.hybrid.train_als", return_value=(mock_als, mock_meta, mock_matrix)),
            patch("recommender.hybrid.save_als_model"),
        ):
            retrain_models(db)

    def test_handles_als_failure_gracefully(self, db: Session):
        from unittest.mock import patch
        user = make_user(db)
        for i in range(6):
            game = make_game(db, steam_appid=300 + i)
            make_user_game(db, user, game, playtime_minutes=60)

        with (
            patch("recommender.hybrid.train_content_model", return_value=(MagicMock(), MagicMock(), [])),
            patch("recommender.hybrid.save_content_model"),
            patch("recommender.hybrid.train_als", side_effect=RuntimeError("ALS failed")),
        ):
            retrain_models(db)

    def test_played_games_data_carries_a_real_implicit_score(self, db: Session):
        """Regression: this loop used to build played_games_data with a
        "playtime_minutes" key, but extract_user_genre_preferences reads
        "implicit_score" (`game.get("implicit_score", 0)`) — every genre
        the learned ranker trained on landed at a flat 0.0, regardless of
        how much a game was actually played/favorited/rated."""
        from unittest.mock import patch, MagicMock
        from recommender.features import extract_user_genre_preferences as real_extract

        user = make_user(db)
        game = make_game(db, steam_appid=1, genres=["RPG"])
        make_user_game(db, user, game, playtime_minutes=600, is_favorite=True, personal_rating=9, status="played")

        with (
            patch("recommender.hybrid.train_content_model", return_value=(MagicMock(), MagicMock(), [])),
            patch("recommender.hybrid.save_content_model"),
            patch("recommender.hybrid.extract_user_genre_preferences", wraps=real_extract) as mock_extract,
        ):
            retrain_models(db)

        # The FIRST call is the global genre_prefs computation over every
        # played game — later calls are per-example leave-one-out
        # recomputations (see TestLabelLeakage below), which deliberately
        # EXCLUDE a game from its own aggregate and would be empty here
        # with only one played game.
        played_games_data = mock_extract.call_args_list[0][0][0]
        rpg_entries = [g for g in played_games_data if "RPG" in g["genres"]]
        assert rpg_entries
        assert rpg_entries[0]["implicit_score"] > 0

    def test_a_dismissed_zero_playtime_game_produces_no_training_example(self, db: Session):
        """A dismissed (e.g. duplicate/wrong-edition), 0-playtime game
        must not fall through to the playtime<60 branch and become a
        negative training LABEL — extract_feedback_genre_preferences'
        own documented rule is that dismiss carries no taste signal and
        must not be treated as a dislike. It must be skipped entirely,
        the same as a 0-playtime game with no feedback at all — so with 4
        other real played games, exactly 4 examples must reach the
        ranker, not 5."""
        from models import RecommendationFeedback

        user = make_user(db)
        for i in range(4):
            g = make_game(db, steam_appid=100 + i, name=f"Played {i}")
            make_user_game(db, user, g, playtime_minutes=120, status="played")

        dismissed = make_game(db, steam_appid=1, name="Dismissed")
        make_user_game(db, user, dismissed, playtime_minutes=0, status="backlog")
        db.add(RecommendationFeedback(user_id=user.id, game_id=dismissed.id, feedback_type="dismiss"))
        db.commit()

        captured = {}

        def fake_train(training_examples):
            captured["examples"] = training_examples
            return None, [], {}, None

        with (
            patch("recommender.hybrid.train_content_model", return_value=(MagicMock(), MagicMock(), [])),
            patch("recommender.hybrid.save_content_model"),
            patch("recommender.logistic_ranker.train_logistic_ranker", side_effect=fake_train),
        ):
            retrain_models(db)

        assert len(captured["examples"]) == 4


class TestLabelLeakage:
    """genre_prefs/theme_prefs used to be computed once from ALL played
    games and reused unchanged as every training example's own features —
    a game's own genres/implicit_score leaked into its own label's input
    with no leave-one-out exclusion."""

    def test_a_games_own_genre_prefs_exclude_its_own_contribution(self, db: Session):
        from unittest.mock import patch
        from recommender.features import extract_user_genre_preferences as real_extract

        user = make_user(db)
        strong = make_game(db, steam_appid=1, genres=["RPG"], name="Strong Signal")
        weak = make_game(db, steam_appid=2, genres=["RPG"], name="Weak Signal")
        # Different playtime -> different implicit_score. If leave-one-out
        # works, each game's OWN genre_prefs["RPG"] is computed from the
        # OTHER game alone, so the two calls must differ from each other —
        # without the fix there's exactly one shared global call instead.
        make_user_game(db, user, strong, playtime_minutes=6000, status="played")
        make_user_game(db, user, weak, playtime_minutes=30, status="backlog")

        captured: list[tuple[int, float]] = []

        def wrapped_extract(played_games):
            result = real_extract(played_games)
            captured.append((len(played_games), result.get("RPG")))
            return result

        with (
            patch("recommender.hybrid.train_content_model", return_value=(MagicMock(), MagicMock(), [])),
            patch("recommender.hybrid.save_content_model"),
            patch("recommender.hybrid.extract_user_genre_preferences", side_effect=wrapped_extract),
        ):
            retrain_models(db)

        # Call 0: the global computation over both games. Calls 1-2: the
        # per-example leave-one-out recomputation for each labeled game
        # (both have playtime >= 30, so both trigger one).
        assert len(captured) == 3
        assert captured[0][0] == 2
        loo_calls = captured[1:]
        assert all(n == 1 for n, _ in loo_calls)
        assert loo_calls[0][1] != loo_calls[1][1]

    def test_a_zero_playtime_labeled_game_never_triggers_leave_one_out(self, db: Session):
        """A game with playtime < 30 never reached played_games_data in the
        first place — nothing to leave out, so recomputing for it would be
        pure wasted work. Only games that actually contributed get a
        leave-one-out call."""
        from unittest.mock import patch
        from models import RecommendationFeedback
        from recommender.features import extract_user_genre_preferences as real_extract

        user = make_user(db)
        played = make_game(db, steam_appid=1, genres=["RPG"], name="Played")
        make_user_game(db, user, played, playtime_minutes=200, status="played")

        disliked_unplayed = make_game(db, steam_appid=2, genres=["Puzzle"], name="Disliked Unplayed")
        make_user_game(db, user, disliked_unplayed, playtime_minutes=0, status="backlog")
        db.add(RecommendationFeedback(user_id=user.id, game_id=disliked_unplayed.id, feedback_type="dislike"))
        db.commit()

        call_count = {"n": 0}

        def wrapped_extract(played_games):
            call_count["n"] += 1
            return real_extract(played_games)

        with (
            patch("recommender.hybrid.train_content_model", return_value=(MagicMock(), MagicMock(), [])),
            patch("recommender.hybrid.save_content_model"),
            patch("recommender.hybrid.extract_user_genre_preferences", side_effect=wrapped_extract),
        ):
            retrain_models(db)

        # 1 global call + 1 leave-one-out call for "played" only —
        # disliked_unplayed never contributed to played_games_data, so it
        # never triggers a leave-one-out recomputation.
        assert call_count["n"] == 2


class TestEvalGate:
    """A freshly trained ranker must beat a trivial genre_match-only
    baseline, and must not regress vs. the previous accepted model beyond
    tolerance, on held-out nDCG@10 before it's trusted enough to persist."""

    def test_skips_the_gate_below_the_minimum_sample_size(self):
        training_examples = [
            {"features": {"genre_match": 0.5}, "label": i % 2}
            for i in range(EVAL_GATE_MIN_SAMPLES - 1)
        ]
        passed, details = _evaluate_ranker_candidate(training_examples)
        assert passed is True
        assert details["outcome"] == "skipped_insufficient_data"

    def test_skips_the_gate_when_every_label_is_the_same_class(self):
        """Single-class overall means the train split is trivially
        single-class too, regardless of how the shuffle lands —
        train_logistic_ranker can't even fit on that."""
        training_examples = [
            {"features": {"genre_match": i / 10}, "label": 1}
            for i in range(EVAL_GATE_MIN_SAMPLES)
        ]
        passed, details = _evaluate_ranker_candidate(training_examples)
        assert passed is True
        assert details["outcome"] == "skipped_degenerate_split"

    def test_passes_when_the_candidate_model_learns_a_real_pattern(self):
        """genre_match is pure noise (constant); a second feature
        (popularity) cleanly determines the label — a real logistic
        regression should learn that and beat the noisy genre_match-only
        baseline. 40 examples (not 20): with seed 42's actual shuffle, a
        20-example 80/20 split happens to put an all-one-class test split
        — interleaving + doubling guarantees both labels land in test."""
        training_examples = [
            {
                "features": {"genre_match": 0.5, "popularity": 0.9 if (i % 20) < 10 else 0.1},
                "label": 1 if (i % 20) < 10 else 0,
            }
            for i in range(40)
        ]
        passed, details = _evaluate_ranker_candidate(training_examples)
        assert passed is True
        assert details["outcome"] == "accepted"
        assert details["candidate_ndcg_10"] >= details["baseline_ndcg_10"]
        assert details["candidate_mrr"] is not None
        # Regression: calculate_ndcg/calculate_mrr return numpy floats, and
        # psycopg2 can't bind those into a real Postgres column (confirmed
        # live — SQLite's test driver is permissive enough to hide this).
        assert type(details["candidate_ndcg_10"]) is float
        assert type(details["baseline_ndcg_10"]) is float
        assert type(details["candidate_mrr"]) is float

    def test_fails_when_the_candidate_is_worse_than_the_baseline(self):
        """genre_match alone cleanly separates the classes (baseline should
        rank well); the candidate model is mocked to predict the exact
        OPPOSITE order — deliberately worse than the baseline, regardless
        of which examples the random split puts in the test set. 40
        examples (not 20) for the same reason as the test above — a plain
        20-example split's test half happens to land single-class with
        seed 42."""
        training_examples = [
            {"features": {"genre_match": 1.0 - (i % 20) * 0.05}, "label": 1 if (i % 20) < 10 else 0}
            for i in range(40)
        ]

        def fake_predict_scores(model, feature_names, candidates, scaler=None):
            return [
                {"game_id": c["game_id"], "learned_score": 1.0 - c["features"]["genre_match"]}
                for c in candidates
            ]

        with (
            patch(
                "recommender.logistic_ranker.train_logistic_ranker",
                return_value=(MagicMock(), ["genre_match"], {}, MagicMock()),
            ),
            patch("recommender.logistic_ranker.predict_scores", side_effect=fake_predict_scores),
        ):
            passed, details = _evaluate_ranker_candidate(training_examples)

        assert passed is False
        assert details["outcome"] == "rejected_baseline"
        assert details["candidate_ndcg_10"] < details["baseline_ndcg_10"]

    def test_rejects_a_candidate_that_regresses_beyond_tolerance(self):
        """Beats the trivial baseline (so it would have passed under the
        old rule) but is more than EVAL_GATE_REGRESSION_TOLERANCE below a
        real previous_ndcg passed in."""
        training_examples = [
            {
                "features": {"genre_match": 0.5, "popularity": 0.9 if (i % 20) < 10 else 0.1},
                "label": 1 if (i % 20) < 10 else 0,
            }
            for i in range(40)
        ]
        passed_no_previous, details_no_previous = _evaluate_ranker_candidate(training_examples)
        assert passed_no_previous is True  # sanity: beats baseline on its own

        impossibly_high_previous = details_no_previous["candidate_ndcg_10"] + 1.0
        passed, details = _evaluate_ranker_candidate(training_examples, previous_ndcg=impossibly_high_previous)

        assert passed is False
        assert details["outcome"] == "rejected_regression"
        assert details["previous_ndcg_10"] == impossibly_high_previous

    def test_accepts_a_small_regression_within_tolerance(self):
        training_examples = [
            {
                "features": {"genre_match": 0.5, "popularity": 0.9 if (i % 20) < 10 else 0.1},
                "label": 1 if (i % 20) < 10 else 0,
            }
            for i in range(40)
        ]
        _, baseline_details = _evaluate_ranker_candidate(training_examples)
        just_within_tolerance = baseline_details["candidate_ndcg_10"] + EVAL_GATE_REGRESSION_TOLERANCE - 0.001

        passed, details = _evaluate_ranker_candidate(training_examples, previous_ndcg=just_within_tolerance)

        assert passed is True
        assert details["outcome"] == "accepted"

    def test_skips_the_regression_check_below_the_minimum_test_size(self):
        """EVAL_GATE_MIN_TEST_FOR_REGRESSION guards against trusting a
        cross-split comparison on a tiny held-out set — the baseline check
        still applies, only the regression comparison is skipped."""
        training_examples = [
            {"features": {"genre_match": 0.5, "popularity": 0.9}, "label": 1}
            for _ in range(9)
        ] + [
            {"features": {"genre_match": 0.5, "popularity": 0.1}, "label": 0}
        ]
        # 10 examples, 80/20 split -> n_test=2, below EVAL_GATE_MIN_TEST_FOR_REGRESSION.
        passed, details = _evaluate_ranker_candidate(training_examples, previous_ndcg=999.0)

        assert details["n_test"] < EVAL_GATE_MIN_TEST_FOR_REGRESSION
        # An impossibly high previous_ndcg would fail the regression check
        # if it ran — it must NOT have run, so this must not be rejected
        # for that reason.
        assert details["outcome"] != "rejected_regression"


class TestPreviousAcceptedNdcg:
    def test_returns_none_when_no_eval_runs_exist(self, db: Session):
        user = make_user(db)
        assert _previous_accepted_ndcg(user, db) is None

    def test_returns_the_most_recent_accepted_runs_ndcg(self, db: Session):
        user = make_user(db)
        db.add(RankerEvalRun(user_id=user.id, outcome="rejected_baseline", candidate_ndcg_10=0.1))
        db.add(RankerEvalRun(user_id=user.id, outcome="accepted", candidate_ndcg_10=0.7))
        db.add(RankerEvalRun(user_id=user.id, outcome="accepted", candidate_ndcg_10=0.9))
        db.commit()

        assert _previous_accepted_ndcg(user, db) == 0.9

    def test_ignores_a_stale_run_older_than_the_max_age(self, db: Session):
        user = make_user(db)
        stale = RankerEvalRun(user_id=user.id, outcome="accepted", candidate_ndcg_10=0.9)
        db.add(stale)
        db.commit()
        db.refresh(stale)
        stale.created_at = datetime.now(timezone.utc) - timedelta(days=EVAL_GATE_PREVIOUS_MAX_AGE_DAYS + 1)
        db.commit()

        assert _previous_accepted_ndcg(user, db) is None

    def test_ignores_other_users_runs(self, db: Session):
        user = make_user(db)
        other = make_user(db, steam_id="99999999", name="Someone Else")
        db.add(RankerEvalRun(user_id=other.id, outcome="accepted", candidate_ndcg_10=0.9))
        db.commit()

        assert _previous_accepted_ndcg(user, db) is None


class TestRetrainModelsEvalGateWiring:
    def _make_four_labeled_examples(self, db):
        user = make_user(db)
        for i in range(2):
            g = make_game(db, steam_appid=100 + i, name=f"Liked {i}")
            make_user_game(db, user, g, playtime_minutes=200, status="played")
        for i in range(2):
            g = make_game(db, steam_appid=200 + i, name=f"Abandoned {i}")
            make_user_game(db, user, g, playtime_minutes=45, status="abandoned")
        return user

    def test_does_not_save_the_model_when_the_eval_gate_fails(self, db: Session):
        self._make_four_labeled_examples(db)

        with (
            patch("recommender.hybrid.train_content_model", return_value=(MagicMock(), MagicMock(), [])),
            patch("recommender.hybrid.save_content_model"),
            patch("recommender.hybrid._evaluate_ranker_candidate", return_value=(False, {"outcome": "rejected_baseline"})),
            patch("recommender.logistic_ranker.save_ranker_model") as mock_save,
        ):
            retrain_models(db)

        mock_save.assert_not_called()

    def test_saves_the_model_when_the_eval_gate_passes(self, db: Session):
        self._make_four_labeled_examples(db)

        with (
            patch("recommender.hybrid.train_content_model", return_value=(MagicMock(), MagicMock(), [])),
            patch("recommender.hybrid.save_content_model"),
            patch("recommender.hybrid._evaluate_ranker_candidate", return_value=(True, {"outcome": "accepted"})),
            patch("recommender.logistic_ranker.save_ranker_model") as mock_save,
        ):
            retrain_models(db)

        mock_save.assert_called_once()

    def test_records_a_ranker_eval_run_with_the_given_trigger(self, db: Session):
        user = self._make_four_labeled_examples(db)

        with (
            patch("recommender.hybrid.train_content_model", return_value=(MagicMock(), MagicMock(), [])),
            patch("recommender.hybrid.save_content_model"),
            patch(
                "recommender.hybrid._evaluate_ranker_candidate",
                return_value=(True, {"outcome": "accepted", "n_samples": 4, "candidate_ndcg_10": 0.8}),
            ),
            patch("recommender.logistic_ranker.save_ranker_model"),
        ):
            retrain_models(db, trigger="feedback_signal")

        run = db.query(RankerEvalRun).filter(RankerEvalRun.user_id == user.id).one()
        assert run.outcome == "accepted"
        assert run.trigger == "feedback_signal"
        assert run.candidate_ndcg_10 == 0.8

    def test_records_a_run_even_when_the_gate_rejects(self, db: Session):
        """The whole point of RankerEvalRun is a history of EVERY attempt,
        not just accepted ones — a rejected candidate must still leave a
        row behind."""
        user = self._make_four_labeled_examples(db)

        with (
            patch("recommender.hybrid.train_content_model", return_value=(MagicMock(), MagicMock(), [])),
            patch("recommender.hybrid.save_content_model"),
            patch(
                "recommender.hybrid._evaluate_ranker_candidate",
                return_value=(False, {"outcome": "rejected_regression", "n_samples": 4}),
            ),
            patch("recommender.logistic_ranker.save_ranker_model"),
        ):
            retrain_models(db)

        run = db.query(RankerEvalRun).filter(RankerEvalRun.user_id == user.id).one()
        assert run.outcome == "rejected_regression"

    def test_passes_the_previous_accepted_ndcg_into_the_gate(self, db: Session):
        user = self._make_four_labeled_examples(db)
        db.add(RankerEvalRun(user_id=user.id, outcome="accepted", candidate_ndcg_10=0.42))
        db.commit()

        with (
            patch("recommender.hybrid.train_content_model", return_value=(MagicMock(), MagicMock(), [])),
            patch("recommender.hybrid.save_content_model"),
            patch(
                "recommender.hybrid._evaluate_ranker_candidate",
                return_value=(True, {"outcome": "accepted"}),
            ) as mock_gate,
            patch("recommender.logistic_ranker.save_ranker_model"),
        ):
            retrain_models(db)

        assert mock_gate.call_args.kwargs["previous_ndcg"] == 0.42


class TestColdStartWeakNegatives:
    """
    An account with no dislikes, no abandons, and no low ratings produces
    zero negative training examples — train_logistic_ranker refuses
    single-class data outright, so the ranker never trains and every
    recommendation silently falls back to raw content similarity forever.
    retrain_models should borrow the account's own bottom-quartile-
    playtime played games as weak negatives in exactly that situation,
    and stay out of the way the moment real negative signal exists.
    """

    def _played_games(self, db, user, count, base_appid, playtimes=None):
        games = []
        for i in range(count):
            game = make_game(db, steam_appid=base_appid + i, name=f"Played {i}")
            playtime = playtimes[i] if playtimes else 120
            make_user_game(db, user, game, playtime_minutes=playtime, status="played")
            games.append(game)
        return games

    def test_synthesizes_weak_negatives_when_all_signal_is_positive(self, db: Session):
        from unittest.mock import patch

        user = make_user(db)
        # 8 played games, ascending playtime — bottom 2 (quartile) become
        # weak negatives once no real negative exists anywhere.
        self._played_games(db, user, 8, base_appid=400, playtimes=[i * 60 + 60 for i in range(8)])

        captured = {}

        def fake_train(training_examples):
            captured["examples"] = training_examples
            return None, [], {}, None

        with (
            patch("recommender.hybrid.train_content_model", return_value=(MagicMock(), MagicMock(), [])),
            patch("recommender.hybrid.save_content_model"),
            patch("recommender.logistic_ranker.train_logistic_ranker", side_effect=fake_train),
        ):
            retrain_models(db)

        labels = [ex["label"] for ex in captured["examples"]]
        assert labels.count(0) == 2  # 8 // 4
        assert labels.count(1) == 6

    def test_does_not_synthesize_when_a_real_negative_already_exists(self, db: Session):
        from unittest.mock import patch

        user = make_user(db)
        self._played_games(db, user, 8, base_appid=500, playtimes=[i * 60 + 60 for i in range(8)])
        # One genuine negative: an abandoned game.
        abandoned = make_game(db, steam_appid=599, name="Abandoned")
        make_user_game(db, user, abandoned, playtime_minutes=30, status="abandoned")

        captured = {}

        def fake_train(training_examples):
            captured["examples"] = training_examples
            return None, [], {}, None

        with (
            patch("recommender.hybrid.train_content_model", return_value=(MagicMock(), MagicMock(), [])),
            patch("recommender.hybrid.save_content_model"),
            patch("recommender.logistic_ranker.train_logistic_ranker", side_effect=fake_train),
        ):
            retrain_models(db)

        labels = [ex["label"] for ex in captured["examples"]]
        # Only the one real negative — the 8 played games stay positive,
        # since weak-negative synthesis must not fire once real signal exists.
        assert labels.count(0) == 1
        assert labels.count(1) == 8

    def test_does_not_synthesize_with_too_few_played_games(self, db: Session):
        from unittest.mock import patch

        user = make_user(db)
        # Only 4 played games — quartile of 1 is below the >=2 activation floor.
        self._played_games(db, user, 4, base_appid=600)

        captured = {}

        def fake_train(training_examples):
            captured["examples"] = training_examples
            return None, [], {}, None

        with (
            patch("recommender.hybrid.train_content_model", return_value=(MagicMock(), MagicMock(), [])),
            patch("recommender.hybrid.save_content_model"),
            patch("recommender.logistic_ranker.train_logistic_ranker", side_effect=fake_train),
        ):
            retrain_models(db)

        labels = [ex["label"] for ex in captured["examples"]]
        assert labels.count(0) == 0
        assert labels.count(1) == 4


class TestIsEditionOfAnOwnedGame:
    """IGDB does not always connect a base game and its own edition via
    version_parent — the id-based exclusion has nothing to match on in
    that case, so this name-based fallback exists to catch it."""

    def test_catches_a_colon_separated_edition(self):
        assert _is_edition_of_an_owned_game(
            "Ghost of Tsushima: Director's Cut", {"ghost of tsushima"}
        ) is True

    def test_catches_a_dash_separated_edition(self):
        assert _is_edition_of_an_owned_game(
            "Mass Effect - Legendary Edition", {"mass effect"}
        ) is True

    def test_catches_a_parenthetical_suffix(self):
        assert _is_edition_of_an_owned_game(
            "Resident Evil 4 (2023)", {"resident evil 4"}
        ) is True

    def test_is_case_insensitive(self):
        assert _is_edition_of_an_owned_game(
            "GHOST OF TSUSHIMA: DIRECTOR'S CUT", {"ghost of tsushima"}
        ) is True

    def test_catches_a_bare_space_edition_marker_word(self):
        """IGDB can append a marketing word with a bare space, no
        colon/dash/paren separator, after a base title."""
        assert _is_edition_of_an_owned_game(
            "Crimson Desert Enhanced", {"crimson desert"}
        ) is True

    def test_catches_a_bare_space_multi_word_edition_phrase(self):
        assert _is_edition_of_an_owned_game(
            "Cyberpunk 2077 Ultimate Edition", {"cyberpunk 2077"}
        ) is True

    def test_does_not_flag_a_different_word_sharing_a_marker_prefix(self):
        """'Enhancement' is not 'Enhanced' — the phrase match is a whole-
        word/phrase prefix of the suffix, not a raw substring."""
        assert _is_edition_of_an_owned_game(
            "Crimson Desert Enhancement Pack", {"crimson desert"}
        ) is False

    def test_catches_a_diacritic_mismatched_edition(self):
        """A diacritic mismatch between an owned game and an unowned
        edition (macron ō vs. plain o) — a plain .lower() prefix match
        misses this entirely since they're different Unicode characters,
        even though it's the same game."""
        assert _is_edition_of_an_owned_game(
            "Ghost of Yotei: Complete Edition", {_normalize_for_name_match("Ghost of Yōtei")}
        ) is True

    def test_does_not_flag_a_genuine_sequel_sharing_a_prefix(self):
        """Bare space is deliberately not a separator — otherwise owning
        "Doom" would wrongly exclude the genuinely different "Doom Eternal"."""
        assert _is_edition_of_an_owned_game("Doom Eternal", {"doom"}) is False

    def test_does_not_flag_an_unrelated_game(self):
        assert _is_edition_of_an_owned_game("Elden Ring", {"ghost of tsushima"}) is False

    def test_exact_name_match_is_not_treated_as_an_edition_of_itself(self):
        """An exact-name duplicate is the id-based exclusion's job, not this
        heuristic's — it shouldn't self-flag."""
        assert _is_edition_of_an_owned_game("Ghost of Tsushima", {"ghost of tsushima"}) is False

    def test_handles_no_owned_names(self):
        assert _is_edition_of_an_owned_game("Ghost of Tsushima: Director's Cut", set()) is False

    def test_handles_no_candidate_name(self):
        assert _is_edition_of_an_owned_game(None, {"ghost of tsushima"}) is False


class TestOwnedGameNames:
    def test_returns_lowercased_names_of_owned_games(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1, name="Ghost of Tsushima")
        make_user_game(db, user, game, playtime_minutes=100)
        assert _owned_game_names(user, db) == {"ghost of tsushima"}

    def test_strips_diacritics(self, db: Session):
        """IGDB can store a game with the accented spelling — normalized
        here so a plain-'o' edition listing can still match it as the
        same game."""
        user = make_user(db)
        game = make_game(db, steam_appid=1, name="Ghost of Yōtei")
        make_user_game(db, user, game, playtime_minutes=100)
        assert _owned_game_names(user, db) == {"ghost of yotei"}

    def test_empty_when_nothing_owned(self, db: Session):
        user = make_user(db)
        assert _owned_game_names(user, db) == set()


class TestNormalizeForNameMatch:
    def test_strips_diacritics_and_lowercases(self):
        assert _normalize_for_name_match("Ghost of Yōtei") == "ghost of yotei"

    def test_leaves_a_plain_ascii_name_unchanged_besides_case(self):
        assert _normalize_for_name_match("God of War") == "god of war"

    def test_strips_surrounding_whitespace(self):
        assert _normalize_for_name_match("  Elden Ring  ") == "elden ring"


class TestIsSameUnderlyingGame:
    """Used to keep a 'why you'd like this' explanation from citing a
    candidate's own base game (or a sibling edition) as if it were a
    genuinely different, similar game."""

    def test_true_when_version_parent_links_them(self, db: Session):
        base = make_game(db, steam_appid=1, igdb_id=11208, name="NieR:Automata")
        edition = make_game(
            db, steam_appid=None, igdb_id=113345, name="NieR:Automata - YoRHa Edition",
            igdb_version_parent=11208,
        )
        assert _is_same_underlying_game(base, edition) is True
        assert _is_same_underlying_game(edition, base) is True

    def test_true_for_an_edition_name_with_no_version_parent_link(self, db: Session):
        """No version_parent connects them at all — only the name does."""
        owned = make_game(db, steam_appid=1, igdb_id=317627, name="Ghost of Yōtei")
        candidate = make_game(
            db, steam_appid=None, igdb_id=413275, name="Ghost of Yotei: Complete Edition",
        )
        assert _is_same_underlying_game(owned, candidate) is True
        assert _is_same_underlying_game(candidate, owned) is True

    def test_false_for_an_unrelated_game(self, db: Session):
        a = make_game(db, steam_appid=1, igdb_id=1, name="Elden Ring")
        b = make_game(db, steam_appid=2, igdb_id=2, name="Ghost of Tsushima")
        assert _is_same_underlying_game(a, b) is False

    def test_false_for_a_genuine_sequel(self, db: Session):
        god_of_war = make_game(db, steam_appid=1, igdb_id=25076, name="God of War")
        ragnarok = make_game(db, steam_appid=2, igdb_id=119171, name="God of War Ragnarök")
        assert _is_same_underlying_game(god_of_war, ragnarok) is False


class TestDedupeEditions:
    def _games_by_id(self, *games):
        return {g.id: g for g in games}

    def test_keeps_only_the_first_occurrence_of_a_canonical_id(self, db: Session):
        base = make_game(db, steam_appid=1, igdb_id=11208, name="NieR:Automata")
        edition = make_game(
            db, steam_appid=None, igdb_id=113345, name="NieR:Automata - YoRHa Edition",
            igdb_version_parent=11208,
        )
        scored = [(base.id, 0.9), (edition.id, 0.8)]
        deduped = _dedupe_editions(scored, self._games_by_id(base, edition))
        assert deduped == [(base.id, 0.9)]

    def test_dedupes_an_exact_name_duplicate_with_no_version_parent_link(self, db: Session):
        """IGDB can list the exact same release twice under two different
        igdb_ids with no version_parent connecting them — the canonical-id
        check alone has nothing to unify them on, so a second pass on
        exact normalized name is needed."""
        first = make_game(db, steam_appid=None, igdb_id=125633, name="Crimson Desert Enhanced")
        second = make_game(db, steam_appid=None, igdb_id=414979, name="Crimson Desert Enhanced")
        scored = [(first.id, 0.9), (second.id, 0.85)]
        deduped = _dedupe_editions(scored, self._games_by_id(first, second))
        assert deduped == [(first.id, 0.9)]

    def test_name_dedup_is_diacritic_insensitive(self, db: Session):
        first = make_game(db, steam_appid=None, igdb_id=1, name="Ghost of Yōtei")
        second = make_game(db, steam_appid=None, igdb_id=2, name="Ghost of Yotei")
        scored = [(first.id, 0.9), (second.id, 0.85)]
        deduped = _dedupe_editions(scored, self._games_by_id(first, second))
        assert deduped == [(first.id, 0.9)]

    def test_does_not_dedupe_two_genuinely_different_games(self, db: Session):
        a = make_game(db, steam_appid=1, igdb_id=1, name="Elden Ring")
        b = make_game(db, steam_appid=2, igdb_id=2, name="Ghost of Tsushima")
        scored = [(a.id, 0.9), (b.id, 0.8)]
        deduped = _dedupe_editions(scored, self._games_by_id(a, b))
        assert deduped == [(a.id, 0.9), (b.id, 0.8)]


class TestGetDiscoverCandidateGameIds:
    def test_returns_only_games_not_in_user_library(self, db: Session):
        user = make_user(db)
        in_library = make_game(db, steam_appid=1, igdb_rating=90.0)
        make_user_game(db, user, in_library, playtime_minutes=0)
        catalog_only = make_game(db, steam_appid=None, igdb_id=99999, name="Catalog Game", igdb_rating=85.0)
        candidates = get_discover_candidate_game_ids(user, db)
        assert in_library.id not in candidates
        assert catalog_only.id in candidates

    def test_returns_empty_when_all_games_in_library(self, db: Session):
        user = make_user(db)
        g = make_game(db, steam_appid=1)
        make_user_game(db, user, g, playtime_minutes=0)
        candidates = get_discover_candidate_game_ids(user, db)
        assert candidates == set()

    def test_excludes_disliked_catalog_games(self, db: Session):
        from models import RecommendationFeedback

        user = make_user(db)
        catalog = make_game(db, steam_appid=None, igdb_id=77777, name="Disliked Catalog", igdb_rating=85.0)
        db.add(RecommendationFeedback(user_id=user.id, game_id=catalog.id, feedback_type="dislike"))
        db.commit()
        candidates = get_discover_candidate_game_ids(user, db)
        assert catalog.id not in candidates

    def test_excludes_wishlisted_catalog_games(self, db: Session):
        from models import UserWishlist

        user = make_user(db)
        seed = make_game(db, steam_appid=1, igdb_rating=90.0)
        make_user_game(db, user, seed, playtime_minutes=60)
        catalog = make_game(db, steam_appid=None, igdb_id=88888, name="Wishlisted Catalog", igdb_rating=88.0)
        db.add(UserWishlist(user_id=user.id, game_id=catalog.id))
        db.commit()
        candidates = get_discover_candidate_game_ids(user, db)
        assert catalog.id not in candidates

    def test_excludes_a_sibling_edition_of_an_owned_game(self, db: Session):
        """Owning "NieR:Automata - YoRHa Edition" (igdb_version_parent
        pointing at the base game's igdb_id) must keep "Become as Gods
        Edition" (same version_parent, different Game row/igdb_id) out of
        discover — they're the same underlying game, not two different ones."""
        owned_edition = make_game(
            db, steam_appid=1, igdb_id=113345, name="NieR:Automata - YoRHa Edition",
            igdb_version_parent=11208,
        )
        user = make_user(db)
        make_user_game(db, user, owned_edition, playtime_minutes=6000)
        other_edition = make_game(
            db, steam_appid=None, igdb_id=103294, name="NieR: Automata - Become as Gods Edition",
            igdb_version_parent=11208, igdb_rating=90.0,
        )
        candidates = get_discover_candidate_game_ids(user, db)
        assert other_edition.id not in candidates

    def test_excludes_the_base_game_when_an_edition_is_owned(self, db: Session):
        """Same relationship, reversed direction: owning an edition whose
        version_parent IS the base game's igdb_id must also exclude the
        base game itself from discover."""
        owned_edition = make_game(
            db, steam_appid=1, igdb_id=113345, name="NieR:Automata - YoRHa Edition",
            igdb_version_parent=11208,
        )
        user = make_user(db)
        make_user_game(db, user, owned_edition, playtime_minutes=6000)
        base_game = make_game(
            db, steam_appid=None, igdb_id=11208, name="NieR:Automata", igdb_rating=90.0,
        )
        candidates = get_discover_candidate_game_ids(user, db)
        assert base_game.id not in candidates

    def test_does_not_exclude_a_genuinely_different_sequel(self, db: Session):
        """A sequel has no version_parent pointing at the earlier game —
        must never be conflated with an edition. Owning "God of War" must
        not suppress "God of War Ragnarök" from discover."""
        god_of_war = make_game(db, steam_appid=1, igdb_id=25076, name="God of War")
        user = make_user(db)
        make_user_game(db, user, god_of_war, playtime_minutes=3000)
        ragnarok = make_game(
            db, steam_appid=None, igdb_id=119171, name="God of War Ragnarök", igdb_rating=95.0,
        )
        candidates = get_discover_candidate_game_ids(user, db)
        assert ragnarok.id in candidates

    def test_excludes_an_edition_igdb_leaves_unlinked_by_version_parent(self, db: Session):
        """An owned game and its own edition can have no version_parent
        connecting them in IGDB's own data — the id-based exclusion in
        get_discover_candidate_game_ids has nothing to match on, so
        _owned_game_names/_is_edition_of_an_owned_game is what actually
        has to catch this."""
        owned = make_game(
            db, steam_appid=1, igdb_id=75235, name="Ghost of Tsushima",
            igdb_version_parent=None,
        )
        user = make_user(db)
        make_user_game(db, user, owned, playtime_minutes=6000)
        directors_cut = make_game(
            db, steam_appid=None, igdb_id=153700, name="Ghost of Tsushima: Director's Cut",
            igdb_version_parent=None, igdb_rating=95.0,
        )
        candidates = get_discover_candidate_game_ids(user, db)
        assert directors_cut.id not in candidates

    def test_excludes_an_exact_name_duplicate_igdb_lists_under_a_different_id(self, db: Session):
        """An owned game and a catalog-side duplicate of the SAME title
        under a different igdb_id, with no version_parent connecting
        them — neither the id-based exclusion nor
        _is_edition_of_an_owned_game (which deliberately skips an
        exact-name match) catches this on its own."""
        owned = make_game(db, steam_appid=1, igdb_id=125633, name="Crimson Desert Enhanced")
        user = make_user(db)
        make_user_game(db, user, owned, playtime_minutes=120)
        duplicate = make_game(
            db, steam_appid=None, igdb_id=414979, name="Crimson Desert Enhanced", igdb_rating=90.0,
        )
        candidates = get_discover_candidate_game_ids(user, db)
        assert duplicate.id not in candidates


class TestGetSubscriptionCandidateGameIds:
    def _profile(self, db, user, **overrides):
        from models import UserProfile
        profile = UserProfile(user_id=user.id, **overrides)
        db.add(profile)
        db.commit()
        return profile

    def test_no_profile_returns_no_candidates(self, db: Session):
        user = make_user(db)
        assert get_subscription_candidate_game_ids(user, db) == set()

    def test_no_subscriptions_enabled_returns_no_candidates(self, db: Session):
        user = make_user(db)
        make_game(db, steam_appid=None, igdb_id=1, name="Some Catalog Game", igdb_rating=90.0)
        self._profile(db, user, has_gamepass=False, has_ps_plus=False)
        assert get_subscription_candidate_game_ids(user, db) == set()

    def test_gamepass_console_game_is_a_candidate_for_console_tier(self, db: Session):
        from models import SubscriptionCatalogEntry

        user = make_user(db)
        game = make_game(db, steam_appid=None, igdb_id=1, name="Console Game")
        db.add(SubscriptionCatalogEntry(game_id=game.id, source=subscriptions.GAMEPASS_CONSOLE))
        db.commit()
        self._profile(db, user, has_gamepass=True, gamepass_tier="console")

        assert game.id in get_subscription_candidate_game_ids(user, db)

    def test_pc_only_game_is_not_a_candidate_for_console_tier(self, db: Session):
        from models import SubscriptionCatalogEntry

        user = make_user(db)
        game = make_game(db, steam_appid=None, igdb_id=1, name="PC Game")
        db.add(SubscriptionCatalogEntry(game_id=game.id, source=subscriptions.GAMEPASS_PC))
        db.commit()
        self._profile(db, user, has_gamepass=True, gamepass_tier="console")

        assert game.id not in get_subscription_candidate_game_ids(user, db)

    def test_ultimate_tier_includes_all_three_gamepass_sources(self, db: Session):
        from models import SubscriptionCatalogEntry

        user = make_user(db)
        console_game = make_game(db, steam_appid=None, igdb_id=1, name="Console")
        pc_game = make_game(db, steam_appid=None, igdb_id=2, name="PC")
        ea_game = make_game(db, steam_appid=None, igdb_id=3, name="EA Play")
        db.add_all([
            SubscriptionCatalogEntry(game_id=console_game.id, source=subscriptions.GAMEPASS_CONSOLE),
            SubscriptionCatalogEntry(game_id=pc_game.id, source=subscriptions.GAMEPASS_PC),
            SubscriptionCatalogEntry(game_id=ea_game.id, source=subscriptions.GAMEPASS_EA_PLAY),
        ])
        db.commit()
        self._profile(db, user, has_gamepass=True, gamepass_tier="ultimate")

        candidates = get_subscription_candidate_game_ids(user, db)
        assert {console_game.id, pc_game.id, ea_game.id} <= candidates

    def test_ps_plus_game_is_a_candidate_when_enabled(self, db: Session):
        from models import SubscriptionCatalogEntry

        user = make_user(db)
        game = make_game(db, steam_appid=None, igdb_id=1, name="PS Plus Game")
        db.add(SubscriptionCatalogEntry(game_id=game.id, source=subscriptions.PS_PLUS, user_id=user.id))
        db.commit()
        self._profile(db, user, has_ps_plus=True)

        assert game.id in get_subscription_candidate_game_ids(user, db)

    def test_another_users_ps_plus_entry_is_not_a_candidate(self, db: Session):
        """PS Plus entries are account-scoped — one user enabling the
        toggle must never see another account's subscription catalog."""
        from models import SubscriptionCatalogEntry

        user = make_user(db, steam_id="1111", name="A")
        other_user = make_user(db, steam_id="2222", name="B")
        game = make_game(db, steam_appid=None, igdb_id=1, name="Someone Else's PS Plus Game")
        db.add(SubscriptionCatalogEntry(game_id=game.id, source=subscriptions.PS_PLUS, user_id=other_user.id))
        db.commit()
        self._profile(db, user, has_ps_plus=True)

        assert game.id not in get_subscription_candidate_game_ids(user, db)

    def test_owned_games_are_excluded_even_if_in_the_catalog(self, db: Session):
        from models import SubscriptionCatalogEntry

        user = make_user(db)
        game = make_game(db, steam_appid=None, igdb_id=1, name="Already Owned")
        make_user_game(db, user, game, playtime_minutes=0)
        db.add(SubscriptionCatalogEntry(game_id=game.id, source=subscriptions.GAMEPASS_CONSOLE))
        db.commit()
        self._profile(db, user, has_gamepass=True, gamepass_tier="console")

        assert game.id not in get_subscription_candidate_game_ids(user, db)

    def test_unenriched_games_are_excluded(self, db: Session):
        """Scoring needs genres/embeddings either way — a subscription game
        skips the rating cutoff, not the enrichment requirement."""
        from models import SubscriptionCatalogEntry

        user = make_user(db)
        game = make_game(db, steam_appid=None, igdb_id=1, name="Not Yet Enriched", igdb_enriched_at=None)
        db.add(SubscriptionCatalogEntry(game_id=game.id, source=subscriptions.GAMEPASS_CONSOLE))
        db.commit()
        self._profile(db, user, has_gamepass=True, gamepass_tier="console")

        assert game.id not in get_subscription_candidate_game_ids(user, db)

    def test_low_rated_game_is_still_a_candidate(self, db: Session):
        """Unlike get_discover_candidate_game_ids, no igdb_rating cutoff —
        a subscription game is worth surfacing regardless of acclaim."""
        from models import SubscriptionCatalogEntry

        user = make_user(db)
        game = make_game(db, steam_appid=None, igdb_id=1, name="Poorly Rated", igdb_rating=10.0)
        db.add(SubscriptionCatalogEntry(game_id=game.id, source=subscriptions.GAMEPASS_CONSOLE))
        db.commit()
        self._profile(db, user, has_gamepass=True, gamepass_tier="console")

        assert game.id in get_subscription_candidate_game_ids(user, db)

    def test_excludes_a_sibling_edition_of_an_owned_game(self, db: Session):
        from models import SubscriptionCatalogEntry

        owned_edition = make_game(
            db, steam_appid=1, igdb_id=113345, name="NieR:Automata - YoRHa Edition",
            igdb_version_parent=11208,
        )
        user = make_user(db)
        make_user_game(db, user, owned_edition, playtime_minutes=6000)
        other_edition = make_game(
            db, steam_appid=None, igdb_id=103294, name="NieR: Automata - Become as Gods Edition",
            igdb_version_parent=11208,
        )
        db.add(SubscriptionCatalogEntry(game_id=other_edition.id, source=subscriptions.GAMEPASS_CONSOLE))
        db.commit()
        self._profile(db, user, has_gamepass=True, gamepass_tier="console")

        assert other_edition.id not in get_subscription_candidate_game_ids(user, db)


class TestGetNewReleasesCandidateGameIds:
    def _within_window(self, days=5):
        from datetime import datetime, timedelta, timezone
        return datetime.now(timezone.utc) - timedelta(days=days)

    def _outside_window(self, days=90):
        from datetime import datetime, timedelta, timezone
        return datetime.now(timezone.utc) - timedelta(days=days)

    def test_recent_release_is_a_candidate(self, db: Session):
        game = make_game(
            db, steam_appid=None, igdb_id=1, name="Brand New",
            first_release_date=self._within_window(),
        )
        user = make_user(db)
        assert game.id in get_new_releases_candidate_game_ids(user, db)

    def test_release_older_than_the_lane_window_is_excluded(self, db: Session):
        """The candidate pool's own display window (30 days) is tighter than
        the ingest buffer window (120 days) — a game the ingest task pulled
        in weeks ago should stop showing up in the lane well before it ages
        out of the catalog entirely."""
        game = make_game(
            db, steam_appid=None, igdb_id=1, name="Old News",
            first_release_date=self._outside_window(days=90),
        )
        user = make_user(db)
        assert game.id not in get_new_releases_candidate_game_ids(user, db)

    def test_game_with_no_release_date_is_excluded(self, db: Session):
        game = make_game(db, steam_appid=None, igdb_id=1, name="No Date", first_release_date=None)
        user = make_user(db)
        assert game.id not in get_new_releases_candidate_game_ids(user, db)

    def _in_the_future(self, days=22):
        from datetime import datetime, timedelta, timezone
        return datetime.now(timezone.utc) + timedelta(days=days)

    def test_a_future_dated_release_is_excluded_regardless_of_status(self, db: Session):
        """A first_release_date can fall within the lane's own display
        window but still be in the future — belt-and-suspenders against a
        wrong/early IGDB date, or any other route that might attach a
        future date, independent of whether igdb_status is known."""
        game = make_game(
            db, steam_appid=None, igdb_id=1, name="Not Actually Out Yet",
            first_release_date=self._in_the_future(), igdb_status=0,
        )
        user = make_user(db)
        assert game.id not in get_new_releases_candidate_game_ids(user, db)

    def test_a_past_dated_release_with_a_not_released_status_is_excluded(self, db: Session):
        """The other half of the fix: even a PAST first_release_date must
        not be trusted alone when IGDB's own status says the game isn't
        actually out (alpha/beta/rumored/cancelled/delisted/offline)."""
        user = make_user(db)
        for status in (2, 3, 5, 6, 7, 8):
            game = make_game(
                db, steam_appid=None, igdb_id=status, name=f"Status {status}",
                first_release_date=self._within_window(), igdb_status=status,
            )
            assert game.id not in get_new_releases_candidate_game_ids(user, db)

    def test_a_past_dated_release_with_status_released_or_early_access_is_included(self, db: Session):
        user = make_user(db)
        for status in (0, 4):
            game = make_game(
                db, steam_appid=None, igdb_id=100 + status, name=f"Status {status}",
                first_release_date=self._within_window(), igdb_status=status,
            )
            assert game.id in get_new_releases_candidate_game_ids(user, db)

    def test_a_past_dated_release_with_unknown_status_is_still_included(self, db: Session):
        """The ~10k pre-existing catalog rows will never have igdb_status
        backfilled — NULL must stay permissive, or the lane would silently
        lose every legacy row on top of the actual bug fix."""
        game = make_game(
            db, steam_appid=None, igdb_id=1, name="Never Checked",
            first_release_date=self._within_window(), igdb_status=None,
        )
        user = make_user(db)
        assert game.id in get_new_releases_candidate_game_ids(user, db)

    def test_no_rating_cutoff_or_cap(self, db: Session):
        """Unlike get_discover_candidate_game_ids: a brand-new release
        hasn't had time to earn a rating at all yet."""
        game = make_game(
            db, steam_appid=None, igdb_id=1, name="Unrated", igdb_rating=None,
            first_release_date=self._within_window(),
        )
        user = make_user(db)
        assert game.id in get_new_releases_candidate_game_ids(user, db)

    def test_owned_game_is_excluded(self, db: Session):
        game = make_game(
            db, steam_appid=1, igdb_id=1, name="Already Owned",
            first_release_date=self._within_window(),
        )
        user = make_user(db)
        make_user_game(db, user, game, playtime_minutes=10)
        assert game.id not in get_new_releases_candidate_game_ids(user, db)

    def test_disliked_game_is_excluded(self, db: Session):
        from models import RecommendationFeedback

        game = make_game(
            db, steam_appid=None, igdb_id=1, name="Disliked New Release",
            first_release_date=self._within_window(),
        )
        user = make_user(db)
        db.add(RecommendationFeedback(user_id=user.id, game_id=game.id, feedback_type="dislike"))
        db.commit()
        assert game.id not in get_new_releases_candidate_game_ids(user, db)

    def test_wishlisted_game_is_excluded(self, db: Session):
        from models import UserWishlist

        game = make_game(
            db, steam_appid=None, igdb_id=1, name="Wishlisted New Release",
            first_release_date=self._within_window(),
        )
        user = make_user(db)
        db.add(UserWishlist(user_id=user.id, game_id=game.id))
        db.commit()
        assert game.id not in get_new_releases_candidate_game_ids(user, db)

    def test_erotic_theme_is_excluded(self, db: Session):
        game = make_game(
            db, steam_appid=None, igdb_id=1, name="Adult New Release",
            themes=["Erotic"], first_release_date=self._within_window(),
        )
        user = make_user(db)
        assert game.id not in get_new_releases_candidate_game_ids(user, db)

    def test_a_bare_space_edition_of_an_owned_game_is_excluded(self, db: Session):
        """IGDB can append an edition marketing word with a bare space,
        no colon/dash/paren separator, after an owned base title."""
        owned = make_game(db, steam_appid=1, igdb_id=1, name="Crimson Desert")
        user = make_user(db)
        make_user_game(db, user, owned, playtime_minutes=120)
        edition = make_game(
            db, steam_appid=None, igdb_id=2, name="Crimson Desert Enhanced",
            first_release_date=self._within_window(),
        )
        assert edition.id not in get_new_releases_candidate_game_ids(user, db)

    def test_a_diacritic_mismatched_edition_of_an_owned_game_is_excluded(self, db: Session):
        """A diacritic mismatch between an owned game and an unowned
        edition, with no version_parent link — a plain string-prefix
        match misses this entirely on the accent alone."""
        owned = make_game(db, steam_appid=1, igdb_id=1, name="Ghost of Yōtei")
        user = make_user(db)
        make_user_game(db, user, owned, playtime_minutes=120)
        edition = make_game(
            db, steam_appid=None, igdb_id=2, name="Ghost of Yotei: Complete Edition",
            first_release_date=self._within_window(),
        )
        assert edition.id not in get_new_releases_candidate_game_ids(user, db)

    def test_an_exact_name_duplicate_of_an_owned_game_is_excluded(self, db: Session):
        """An owned game and a catalog-side duplicate of the SAME title
        under a different igdb_id, with no version_parent connecting the
        two rows at all — the id-based canonical-id exclusion has nothing
        to unify them on, and _is_edition_of_an_owned_game deliberately
        skips an exact-name match on the (here, wrong) assumption that
        the id-based check owns it."""
        owned = make_game(db, steam_appid=1, igdb_id=125633, name="Crimson Desert Enhanced")
        user = make_user(db)
        make_user_game(db, user, owned, playtime_minutes=120)
        duplicate = make_game(
            db, steam_appid=None, igdb_id=414979, name="Crimson Desert Enhanced",
            first_release_date=self._within_window(),
        )
        assert duplicate.id not in get_new_releases_candidate_game_ids(user, db)

    def test_unenriched_game_is_excluded(self, db: Session):
        game = make_game(
            db, steam_appid=None, igdb_id=1, name="Not Yet Enriched",
            igdb_enriched_at=None, first_release_date=self._within_window(),
        )
        user = make_user(db)
        assert game.id not in get_new_releases_candidate_game_ids(user, db)


class TestGetUpcomingReleasesCandidateGameIds:
    """The mirror image of TestGetNewReleasesCandidateGameIds, bounded
    forward instead of back."""

    def _in_the_future(self, days=5):
        from datetime import datetime, timedelta, timezone
        return datetime.now(timezone.utc) + timedelta(days=days)

    def _too_far_in_the_future(self, days=180):
        from datetime import datetime, timedelta, timezone
        return datetime.now(timezone.utc) + timedelta(days=days)

    def test_upcoming_release_is_a_candidate(self, db: Session):
        game = make_game(
            db, steam_appid=None, igdb_id=1, name="Not Out Yet",
            first_release_date=self._in_the_future(),
        )
        user = make_user(db)
        assert game.id in get_upcoming_releases_candidate_game_ids(user, db)

    def test_release_beyond_the_lane_window_is_excluded(self, db: Session):
        game = make_game(
            db, steam_appid=None, igdb_id=1, name="Announced But Distant",
            first_release_date=self._too_far_in_the_future(),
        )
        user = make_user(db)
        assert game.id not in get_upcoming_releases_candidate_game_ids(user, db)

    def test_a_past_dated_game_is_excluded(self, db: Session):
        """This lane is exclusively forward-looking — a game already out
        belongs in New Releases, not here."""
        game = make_game(
            db, steam_appid=None, igdb_id=1, name="Already Out",
            first_release_date=datetime.now(timezone.utc) - timedelta(days=3),
        )
        user = make_user(db)
        assert game.id not in get_upcoming_releases_candidate_game_ids(user, db)

    def test_game_with_no_release_date_is_excluded(self, db: Session):
        game = make_game(db, steam_appid=None, igdb_id=1, name="No Date", first_release_date=None)
        user = make_user(db)
        assert game.id not in get_upcoming_releases_candidate_game_ids(user, db)

    def test_cancelled_status_is_excluded_even_with_a_valid_future_date(self, db: Session):
        game = make_game(
            db, steam_appid=None, igdb_id=1, name="Cancelled",
            first_release_date=self._in_the_future(), igdb_status=6,
        )
        user = make_user(db)
        assert game.id not in get_upcoming_releases_candidate_game_ids(user, db)

    def test_delisted_status_is_excluded(self, db: Session):
        game = make_game(
            db, steam_appid=None, igdb_id=1, name="Delisted",
            first_release_date=self._in_the_future(), igdb_status=8,
        )
        user = make_user(db)
        assert game.id not in get_upcoming_releases_candidate_game_ids(user, db)

    def test_unknown_status_is_still_included(self, db: Session):
        """Does not require status to be set at all — a future date is a
        far harder signal to get backwards than a past one."""
        game = make_game(
            db, steam_appid=None, igdb_id=1, name="Announced, No Status Yet",
            first_release_date=self._in_the_future(), igdb_status=None,
        )
        user = make_user(db)
        assert game.id in get_upcoming_releases_candidate_game_ids(user, db)

    def test_rumored_status_is_still_included(self, db: Session):
        """Unlike New Releases' status guard, rumored/alpha/beta aren't
        excluded here — this lane is FOR not-yet-released games."""
        game = make_game(
            db, steam_appid=None, igdb_id=1, name="Rumored",
            first_release_date=self._in_the_future(), igdb_status=7,
        )
        user = make_user(db)
        assert game.id in get_upcoming_releases_candidate_game_ids(user, db)

    def test_owned_game_is_excluded(self, db: Session):
        game = make_game(
            db, steam_appid=1, igdb_id=1, name="Already Owned",
            first_release_date=self._in_the_future(),
        )
        user = make_user(db)
        make_user_game(db, user, game, playtime_minutes=10)
        assert game.id not in get_upcoming_releases_candidate_game_ids(user, db)

    def test_wishlisted_game_is_excluded(self, db: Session):
        from models import UserWishlist

        game = make_game(
            db, steam_appid=None, igdb_id=1, name="Wishlisted",
            first_release_date=self._in_the_future(),
        )
        user = make_user(db)
        db.add(UserWishlist(user_id=user.id, game_id=game.id))
        db.commit()
        assert game.id not in get_upcoming_releases_candidate_game_ids(user, db)


class TestGenerateDiscoverRecommendations:
    def test_returns_list_respecting_n(self, db: Session):
        user = make_user(db)
        seed_game = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed_game, playtime_minutes=60)
        catalog_game = make_game(db, steam_appid=None, igdb_id=100, name="Discover Me", genres=["Action"], igdb_rating=80.0)
        # Explicit no-ranker, same reasoning as test_igdb_fallback_when_
        # content_model_unavailable above — a real model file on disk would
        # otherwise blend this score via the learned path instead.
        with (
            patch("recommender.hybrid.recommend_content", return_value=[(catalog_game.id, 0.9)]),
            patch("recommender.hybrid.load_ranker_model", return_value=(None, [], {}, None)),
            patch("recommender.hybrid._semantic_similarity_for", return_value=None),
            patch("recommender.hybrid.quality_prior_score", return_value=0.0),
        ):
            recs = generate_discover_recommendations(user, db, n=5)
        assert len(recs) == 1
        assert recs[0]["game_id"] == catalog_game.id
        assert recs[0]["name"] == "Discover Me"
        assert recs[0]["steam_appid"] is None
        assert recs[0]["content_score"] == 0.9
        # weights: content=0.60, learned=0.0, quality=0.30 (mocked to 0.0),
        # novelty=0.10 * (1 - popularity_score=0.5 default) = 0.05.
        assert recs[0]["score"] == round(0.60 * 0.9 + 0.10 * 0.5, 4)

    def test_returns_empty_when_no_seeds(self, db: Session):
        user = make_user(db)
        make_game(db, steam_appid=1)
        with patch("recommender.hybrid.get_discover_candidate_game_ids", return_value={1, 2, 3}):
            recs = generate_discover_recommendations(user, db, n=20)
        assert recs == []

    def test_dedupes_two_unowned_editions_of_the_same_game(self, db: Session):
        """Two separate Game rows for the same underlying release (e.g. a
        base game and its GOTY Edition, sharing igdb_version_parent) must
        not both occupy a slot in one batch — get_discover_candidate_game_ids
        only keeps a sibling of something *owned* out of the pool; nothing
        else stopped two unowned siblings from both being candidates."""
        user = make_user(db)
        seed_game = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed_game, playtime_minutes=60)

        base_edition = make_game(
            db, steam_appid=None, igdb_id=3025, name="Shadow of Mordor",
            genres=["Action"], igdb_rating=70.0,
        )
        goty_edition = make_game(
            db, steam_appid=None, igdb_id=25773, name="Shadow of Mordor - GOTY",
            genres=["Action"], igdb_rating=85.0, igdb_version_parent=3025,
        )

        with (
            patch("recommender.hybrid.recommend_content", return_value=[(base_edition.id, 0.5), (goty_edition.id, 0.9)]),
            patch("recommender.hybrid.load_ranker_model", return_value=(None, [], {}, None)),
            patch("recommender.hybrid._semantic_similarity_for", return_value=None),
        ):
            recs = generate_discover_recommendations(user, db, n=5)

        assert len(recs) == 1
        assert recs[0]["game_id"] == goty_edition.id  # the higher-scored one survives

    def test_includes_a_subscription_only_game_alongside_the_discover_pool(self, db: Session):
        """
        The actual union, not just the two resolver functions individually —
        a game the general discover pool wouldn't surface on its own (mocked
        empty here, standing in for "crowded out past catalog_size" or "too
        fresh a Game Pass sync to be enriched yet") must still reach the
        ranker once a subscription makes it eligible.
        """
        from models import SubscriptionCatalogEntry, UserProfile

        user = make_user(db)
        seed_game = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed_game, playtime_minutes=60)

        subscription_game = make_game(
            db, steam_appid=None, igdb_id=200, name="Only Via Game Pass", genres=["Action"]
        )
        db.add(SubscriptionCatalogEntry(game_id=subscription_game.id, source=subscriptions.GAMEPASS_CONSOLE))
        db.add(UserProfile(user_id=user.id, has_gamepass=True, gamepass_tier="console"))
        db.commit()

        with (
            patch("recommender.hybrid.get_discover_candidate_game_ids", return_value=set()),
            patch("recommender.hybrid.recommend_content", return_value=[(subscription_game.id, 0.7)]),
        ):
            recs = generate_discover_recommendations(user, db, n=5)

        assert any(r["game_id"] == subscription_game.id for r in recs)


class TestGenerateNewReleasesRecommendations:
    def test_returns_new_release_ranked_by_hybrid_scoring(self, db: Session):
        user = make_user(db)
        seed_game = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed_game, playtime_minutes=60)
        new_release = make_game(
            db, steam_appid=None, igdb_id=100, name="Fresh Off The Press",
            genres=["Action"], igdb_rating=None,
            first_release_date=datetime.now(timezone.utc) - timedelta(days=3),
        )
        with (
            patch("recommender.hybrid.recommend_content", return_value=[(new_release.id, 0.8)]),
            patch("recommender.hybrid.load_ranker_model", return_value=(None, [], {}, None)),
            patch("recommender.hybrid._semantic_similarity_for", return_value=None),
        ):
            recs = generate_new_releases_recommendations(user, db, n=5)
        assert len(recs) == 1
        assert recs[0]["game_id"] == new_release.id

    def test_uses_the_new_releases_pool_not_discover(self, db: Session):
        """A game that would otherwise qualify for the general discover pool
        but sits outside the lane's date window must not appear here — this
        wrapper must resolve candidates via get_new_releases_candidate_game_ids,
        not accidentally fall back to the discover pool."""
        user = make_user(db)
        seed_game = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed_game, playtime_minutes=60)
        old_catalog_game = make_game(
            db, steam_appid=None, igdb_id=100, name="Old Catalog Game",
            genres=["Action"], igdb_rating=90.0, first_release_date=None,
        )
        with patch("recommender.hybrid.recommend_content", return_value=[(old_catalog_game.id, 0.9)]):
            recs = generate_new_releases_recommendations(user, db, n=5)
        assert recs == []

    def test_returns_empty_when_no_seeds(self, db: Session):
        user = make_user(db)
        make_game(db, steam_appid=None, igdb_id=1, first_release_date=datetime.now(timezone.utc))
        recs = generate_new_releases_recommendations(user, db, n=5)
        assert recs == []


class TestGenerateUpcomingReleasesRecommendations:
    def test_returns_upcoming_release_ranked_by_hybrid_scoring(self, db: Session):
        user = make_user(db)
        seed_game = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed_game, playtime_minutes=60)
        upcoming = make_game(
            db, steam_appid=None, igdb_id=100, name="Not Out Yet",
            genres=["Action"], igdb_rating=None,
            first_release_date=datetime.now(timezone.utc) + timedelta(days=10),
        )
        with (
            patch("recommender.hybrid.recommend_content", return_value=[(upcoming.id, 0.8)]),
            patch("recommender.hybrid.load_ranker_model", return_value=(None, [], {}, None)),
            patch("recommender.hybrid._semantic_similarity_for", return_value=None),
        ):
            recs = generate_upcoming_releases_recommendations(user, db, n=5)
        assert len(recs) == 1
        assert recs[0]["game_id"] == upcoming.id

    def test_uses_the_upcoming_pool_not_discover(self, db: Session):
        """A game that qualifies for discover but sits outside this lane's
        forward-looking date window must not appear here."""
        user = make_user(db)
        seed_game = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed_game, playtime_minutes=60)
        old_catalog_game = make_game(
            db, steam_appid=None, igdb_id=100, name="Old Catalog Game",
            genres=["Action"], igdb_rating=90.0, first_release_date=None,
        )
        with patch("recommender.hybrid.recommend_content", return_value=[(old_catalog_game.id, 0.9)]):
            recs = generate_upcoming_releases_recommendations(user, db, n=5)
        assert recs == []

    def test_returns_empty_when_no_seeds(self, db: Session):
        user = make_user(db)
        make_game(
            db, steam_appid=None, igdb_id=1,
            first_release_date=datetime.now(timezone.utc) + timedelta(days=10),
        )
        recs = generate_upcoming_releases_recommendations(user, db, n=5)
        assert recs == []

    def test_result_is_sorted_chronologically_not_by_score(self, db: Session):
        """Relevance decides WHICH games make the list; the calendar
        decides display order — the one deliberate deviation from every
        other lane in this codebase, which all return score order."""
        user = make_user(db)
        seed_game = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed_game, playtime_minutes=60)
        soonest = make_game(
            db, steam_appid=None, igdb_id=101, name="Soonest", genres=["Action"],
            first_release_date=datetime.now(timezone.utc) + timedelta(days=5),
        )
        latest = make_game(
            db, steam_appid=None, igdb_id=102, name="Latest", genres=["Action"],
            first_release_date=datetime.now(timezone.utc) + timedelta(days=60),
        )
        middle = make_game(
            db, steam_appid=None, igdb_id=103, name="Middle", genres=["Action"],
            first_release_date=datetime.now(timezone.utc) + timedelta(days=20),
        )
        # Highest score first (latest), lowest last (soonest) — the inverse
        # of chronological order, to prove the sort isn't accidentally
        # matching score order by coincidence.
        with (
            patch("recommender.hybrid.recommend_content", return_value=[
                (latest.id, 0.9), (middle.id, 0.5), (soonest.id, 0.1),
            ]),
            patch("recommender.hybrid.load_ranker_model", return_value=(None, [], {}, None)),
            patch("recommender.hybrid._semantic_similarity_for", return_value=None),
        ):
            recs = generate_upcoming_releases_recommendations(user, db, n=5)
        assert [r["game_id"] for r in recs] == [soonest.id, middle.id, latest.id]

    def test_repeat_delivery_penalties_applied_against_the_lanes_own_context(self, db: Session):
        """Isolated from discover/new-releases' shared, un-contextualized
        rotation stream — see UPCOMING_RELEASES_DELIVERY_CONTEXT's own
        docstring for why."""
        user = make_user(db)
        seed_game = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed_game, playtime_minutes=60)
        upcoming = make_game(
            db, steam_appid=None, igdb_id=100, name="Not Out Yet", genres=["Action"],
            first_release_date=datetime.now(timezone.utc) + timedelta(days=10),
        )
        with (
            patch("recommender.hybrid.recommend_content", return_value=[(upcoming.id, 0.8)]),
            patch("recommender.hybrid.load_ranker_model", return_value=(None, [], {}, None)),
            patch("recommender.hybrid._semantic_similarity_for", return_value=None),
            patch("recommender.hybrid._repeat_delivery_penalties", return_value={}) as mock_pen,
        ):
            generate_upcoming_releases_recommendations(user, db, n=5)
        assert mock_pen.call_args.kwargs["context"] == UPCOMING_RELEASES_DELIVERY_CONTEXT


class TestScoreWishlistDiscoverGames:
    def test_returns_row_per_wishlist_game_with_igdb_fallback(self, db: Session):
        user = make_user(db)
        seed_game = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed_game, playtime_minutes=60)
        catalog_game = make_game(
            db,
            steam_appid=None,
            igdb_id=100,
            name="Wishlist Me",
            genres=["RPG", "Adventure", "Indie"],
            igdb_rating=80.0,
        )
        with patch("recommender.hybrid.load_content_model", return_value=(None, None, None)):
            with patch("recommender.hybrid.load_ranker_model", return_value=(None, [], {}, None)):
                with patch("recommender.hybrid._semantic_similarity_for", return_value=None):
                    out = score_wishlist_discover_games(user, db, [catalog_game.id])
        assert len(out) == 1
        assert out[0]["game_id"] == catalog_game.id
        assert out[0]["name"] == "Wishlist Me"
        assert out[0]["content_score"] == round(80.0 / 100, 4)
        assert out[0]["using_learned_ranker"] is False

    def test_returns_empty_when_no_seeds(self, db: Session):
        user = make_user(db)
        g = make_game(db, steam_appid=None, igdb_id=1, igdb_rating=70.0)
        with patch("recommender.hybrid.load_content_model", return_value=(None, None, None)):
            out = score_wishlist_discover_games(user, db, [g.id])
        assert out == []

    def test_computes_each_candidates_embedding_only_once(self, db: Session):
        """The semantic-similarity and diversity-badge calls run back to
        back for the same game within this function's single loop —
        without the shared cache this would be 2 calls per candidate."""
        user = make_user(db)
        seed_game = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed_game, playtime_minutes=60)
        catalog_game = make_game(db, steam_appid=None, igdb_id=100, igdb_rating=80.0)

        with (
            patch("recommender.hybrid.load_content_model", return_value=(None, None, None)),
            patch("recommender.hybrid.load_ranker_model", return_value=(None, [], {}, None)),
            patch("recommender.hybrid.get_game_embedding", return_value=None) as mock_get_embedding,
            patch("recommender.hybrid.embed_game_metadata", return_value=None),
        ):
            out = score_wishlist_discover_games(user, db, [catalog_game.id])

        assert len(out) == 1
        mock_get_embedding.assert_called_once()


class TestRetrainUsesOutcomes:
    """A recommended game the user went on to play counts as a positive example,
    even when its total playtime is still short (enhanced-recommendations Phase 5c).
    Passive misses are never turned into negatives (spec: only active negative
    feedback is penalised)."""

    def _setup(self, db, outcome: dict | None):
        from models import RecommendationOutcome

        user = make_user(db)
        for i in range(2):
            g = make_game(db, steam_appid=100 + i, name=f"Liked {i}")
            make_user_game(db, user, g, playtime_minutes=200, status="played")
        for i in range(2):
            g = make_game(db, steam_appid=200 + i, name=f"Abandoned {i}")
            make_user_game(db, user, g, playtime_minutes=45, status="abandoned")
        started = make_game(db, steam_appid=300, name="Just started")
        make_user_game(db, user, started, playtime_minutes=20, status="backlog")
        if outcome is not None:
            delivered = make_recommendation_delivered(db, user, started)
            db.add(RecommendationOutcome(
                delivered_id=delivered.id, user_id=user.id, game_id=started.id, **outcome,
            ))
            db.commit()
        return started

    def _labels_by_game(self, db, started):
        captured = {}

        def fake_gate(training_examples, previous_ndcg=None):
            captured["examples"] = training_examples
            return True, {"outcome": "accepted"}

        with (
            patch("recommender.hybrid.train_content_model", return_value=(MagicMock(), MagicMock(), [])),
            patch("recommender.hybrid.save_content_model"),
            patch("recommender.hybrid._evaluate_ranker_candidate", side_effect=fake_gate),
            patch("recommender.logistic_ranker.save_ranker_model"),
        ):
            retrain_models(db)
        return captured["examples"]

    def test_played_outcome_makes_a_short_playtime_game_positive(self, db: Session):
        started = self._setup(db, {"played_within_7d": True, "finished_within_30d": None})
        examples = self._labels_by_game(db, started)
        assert sum(e["label"] for e in examples) == 3  # 2 liked + the played recommendation

    def test_without_an_outcome_the_same_game_stays_negative(self, db: Session):
        started = self._setup(db, None)
        examples = self._labels_by_game(db, started)
        assert sum(e["label"] for e in examples) == 2

    def test_a_missed_outcome_does_not_create_an_extra_negative_signal(self, db: Session):
        started = self._setup(db, {"played_within_7d": False, "finished_within_30d": None})
        examples = self._labels_by_game(db, started)
        assert sum(e["label"] for e in examples) == 2


class TestBuildTrainingExamples:
    """The labeling shared by retraining and the offline ranker comparison.

    retrain_models used to hold this logic inline; it now lives in
    build_training_examples so the comparison (`next-game data recs-compare`) labels
    a real library exactly the way retraining does. These tests pin the labeling
    rules so neither caller can drift from the other.
    """

    def _labels(self, db, user):
        from recommender.hybrid import build_training_examples
        return [e["label"] for e in build_training_examples(db, user)]

    def test_returns_features_and_a_label_per_example(self, db: Session):
        from recommender.hybrid import build_training_examples
        user = make_user(db)
        game = make_game(db, steam_appid=1, genres=["RPG"])
        make_user_game(db, user, game, playtime_minutes=600, status="played")

        examples = build_training_examples(db, user)

        assert len(examples) == 1
        assert set(examples[0]) == {"features", "label"}
        assert isinstance(examples[0]["features"], dict)

    def test_long_playtime_is_positive_and_short_playtime_is_negative(self, db: Session):
        user = make_user(db)
        make_user_game(db, user, make_game(db, steam_appid=1), playtime_minutes=600, status="backlog")
        make_user_game(db, user, make_game(db, steam_appid=2), playtime_minutes=10, status="backlog")

        assert sorted(self._labels(db, user)) == [0, 1]

    def test_explicit_feedback_beats_playtime(self, db: Session):
        from models import RecommendationFeedback
        user = make_user(db)
        liked = make_game(db, steam_appid=1)
        disliked = make_game(db, steam_appid=2)
        make_user_game(db, user, liked, playtime_minutes=5, status="backlog")
        make_user_game(db, user, disliked, playtime_minutes=900, status="played")
        db.add(RecommendationFeedback(user_id=user.id, game_id=liked.id, feedback_type="like"))
        db.add(RecommendationFeedback(user_id=user.id, game_id=disliked.id, feedback_type="dislike"))
        db.commit()

        assert sorted(self._labels(db, user)) == [0, 1]

    def test_a_dismissed_zero_playtime_game_is_not_an_example(self, db: Session):
        from models import RecommendationFeedback
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        make_user_game(db, user, game, playtime_minutes=0, status="backlog")
        db.add(RecommendationFeedback(user_id=user.id, game_id=game.id, feedback_type="dismiss"))
        db.commit()

        assert self._labels(db, user) == []

    def test_a_played_outcome_lifts_a_short_playtime_game_to_positive(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        make_user_game(db, user, game, playtime_minutes=20, status="backlog")

        with patch("recommender.hybrid.positive_outcome_game_ids", return_value={game.id}):
            assert self._labels(db, user) == [1]
        assert self._labels(db, user) == [0]

    def test_an_account_with_no_natural_negatives_gets_weak_negatives(self, db: Session):
        """Cold start: eight played games and no dislike/abandon/low rating
        would be single-class data, so the bottom quartile by playtime becomes
        negative (see the comment in build_training_examples)."""
        user = make_user(db)
        for i in range(8):
            make_user_game(db, user, make_game(db, steam_appid=i + 1), playtime_minutes=100 * (i + 1), status="played")

        labels = self._labels(db, user)

        assert labels.count(0) == 2
        assert labels.count(1) == 6

    def test_an_account_with_no_games_has_no_examples(self, db: Session):
        assert self._labels(db, make_user(db)) == []

    def test_it_only_reads_the_database(self, db: Session):
        """The comparison runs on a real library and must change nothing: no
        row may be added, changed or deleted while examples are built."""
        from sqlalchemy import event
        user = make_user(db)
        for i in range(4):
            make_user_game(db, user, make_game(db, steam_appid=i + 1), playtime_minutes=100 * i, status="played")
        flushed = []
        event.listen(db, "before_flush", lambda *a: flushed.append(True))

        self._labels(db, user)

        assert flushed == []
        assert not db.new and not db.dirty and not db.deleted

    def test_retraining_trains_on_exactly_these_examples(self, db: Session):
        """One source of truth: retrain_models hands train_logistic_ranker the
        very examples build_training_examples returns, and nothing else."""
        from recommender.hybrid import build_training_examples
        user = make_user(db)
        for i in range(6):
            make_user_game(db, user, make_game(db, steam_appid=i + 1), playtime_minutes=50 * (i + 1), status="played")
        expected = build_training_examples(db, user)

        with (
            patch("recommender.hybrid.train_content_model", return_value=(MagicMock(), MagicMock(), [])),
            patch("recommender.hybrid.save_content_model"),
            patch("recommender.logistic_ranker.train_logistic_ranker", return_value=(None, [], {}, None)) as mock_train,
        ):
            retrain_models(db)

        assert mock_train.call_args[0][0] == expected
