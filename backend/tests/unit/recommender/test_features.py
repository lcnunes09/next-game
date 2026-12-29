"""
Unit tests for feature engineering module (see specs/enhanced-recommendations.md Phase 2).
"""
import pytest
import json
from datetime import datetime, timezone, timedelta
from recommender.features import (
    calculate_implicit_score,
    blend_taste_signal,
    recency_factor,
    extract_user_genre_preferences,
    extract_user_theme_preferences,
    calculate_genre_match_score,
    calculate_theme_match_score,
    calculate_questionnaire_match_score,
    calculate_recency_boost,
    normalize_features,
    build_feature_vector,
)


def test_calculate_implicit_score_high_playtime():
    """High playtime + completion + favorite should give high score."""
    score = calculate_implicit_score(
        playtime_minutes=600,
        is_favorite=True,
        personal_rating=8,
        status="played",
        achievement_progress=0.85,
    )
    assert score > 8.0


def test_calculate_implicit_score_abandoned():
    """Abandoned game with low rating should give negative score."""
    score = calculate_implicit_score(
        playtime_minutes=30,
        is_favorite=False,
        personal_rating=3,
        status="abandoned",
        achievement_progress=0.1,
    )
    assert score < 0


def test_calculate_implicit_score_paused():
    """Paused status is neutral (0.0 adjustment) — stepping away is not dislike."""
    paused_score = calculate_implicit_score(
        playtime_minutes=120,
        is_favorite=False,
        personal_rating=None,
        status="paused",
        achievement_progress=0.3,
    )
    baseline_score = calculate_implicit_score(
        playtime_minutes=120,
        is_favorite=False,
        personal_rating=None,
        status="backlog",
        achievement_progress=0.3,
    )
    abandoned_score = calculate_implicit_score(
        playtime_minutes=120,
        is_favorite=False,
        personal_rating=None,
        status="abandoned",
        achievement_progress=0.3,
    )
    assert paused_score == baseline_score
    assert paused_score > abandoned_score


def test_calculate_implicit_score_no_playtime():
    """Unplayed game (0 playtime, 0 achievement progress) should return 0."""
    score = calculate_implicit_score(
        playtime_minutes=0,
        is_favorite=False,
        personal_rating=None,
        status="backlog",
        achievement_progress=0.0,
    )
    assert score == 0


class TestConsolePlaytimeProxy:
    """PSN/Xbox both report zero minutes for some genuinely-played titles
    (PSN trophy-only imports, Xbox titles whose stats endpoint 404s) —
    both platforms' own sync code already treats this as real engagement.
    Real achievement progress with zero reported playtime must not score
    identically to a truly untouched game."""

    def test_zero_playtime_with_real_achievement_progress_is_not_zero(self):
        score = calculate_implicit_score(
            playtime_minutes=0,
            is_favorite=False,
            personal_rating=None,
            status="played",
            achievement_progress=0.6,
            hltb_main=20.0,
        )
        assert score > 0

    def test_zero_playtime_and_zero_achievement_progress_stays_zero(self):
        """The proxy only kicks in when there's real achievement evidence
        — no playtime AND no achievements is still a genuinely untouched
        game."""
        score = calculate_implicit_score(
            playtime_minutes=0,
            is_favorite=False,
            personal_rating=None,
            status="backlog",
            achievement_progress=0.0,
            hltb_main=20.0,
        )
        assert score == 0

    def test_missing_hltb_data_still_credits_a_floor_not_nothing(self):
        """No HLTB length to scale by must not collapse back to "same as
        untouched" — real achievement progress is still real evidence."""
        with_achievements = calculate_implicit_score(
            playtime_minutes=0, is_favorite=False, personal_rating=None,
            status="played", achievement_progress=0.5, hltb_main=None,
        )
        untouched = calculate_implicit_score(
            playtime_minutes=0, is_favorite=False, personal_rating=None,
            status="backlog", achievement_progress=0.0, hltb_main=None,
        )
        assert with_achievements > untouched

    def test_real_playtime_is_never_overridden_by_the_proxy(self):
        """The proxy only applies when playtime_minutes is genuinely 0 —
        genuinely reported playtime must not be second-guessed by
        achievement progress/hltb_main. Same real playtime, wildly
        different hltb_main (which would estimate ~270min if the proxy
        wrongly applied here) must score identically."""
        without_hltb = calculate_implicit_score(
            playtime_minutes=120, is_favorite=False, personal_rating=None,
            status="played", achievement_progress=0.9, hltb_main=None,
        )
        with_hltb = calculate_implicit_score(
            playtime_minutes=120, is_favorite=False, personal_rating=None,
            status="played", achievement_progress=0.9, hltb_main=5.0,
        )
        assert without_hltb == with_hltb


def test_calculate_implicit_score_would_recommend_boosts_score():
    """A review saying "yes, recommend this" is a distinct signal from
    personal_rating — same base inputs, higher score with it than without."""
    base = calculate_implicit_score(
        playtime_minutes=120, is_favorite=False, personal_rating=None,
        status="played", achievement_progress=0.0,
    )
    with_yes = calculate_implicit_score(
        playtime_minutes=120, is_favorite=False, personal_rating=None,
        status="played", achievement_progress=0.0, would_recommend=True,
    )
    assert with_yes == pytest.approx(base + 2.0)


def test_calculate_implicit_score_would_not_recommend_lowers_score():
    base = calculate_implicit_score(
        playtime_minutes=120, is_favorite=False, personal_rating=None,
        status="played", achievement_progress=0.0,
    )
    with_no = calculate_implicit_score(
        playtime_minutes=120, is_favorite=False, personal_rating=None,
        status="played", achievement_progress=0.0, would_recommend=False,
    )
    assert with_no == pytest.approx(base - 2.0)


def test_calculate_implicit_score_no_review_is_unchanged():
    """No review written (would_recommend=None, the default) must not
    silently penalize or boost a game — it's absence of signal, not a
    negative one."""
    base = calculate_implicit_score(
        playtime_minutes=120, is_favorite=False, personal_rating=None,
        status="played", achievement_progress=0.0,
    )
    explicit_none = calculate_implicit_score(
        playtime_minutes=120, is_favorite=False, personal_rating=None,
        status="played", achievement_progress=0.0, would_recommend=None,
    )
    assert explicit_none == base


def test_extract_user_genre_preferences():
    """Should extract genre weights from played games."""
    played_games = [
        {"genres": ["Action", "RPG"], "implicit_score": 8.0},
        {"genres": ["RPG", "Strategy"], "implicit_score": 6.0},
        {"genres": ["Action"], "implicit_score": -2.0},
    ]
    prefs = extract_user_genre_preferences(played_games)
    assert "RPG" in prefs
    assert prefs["RPG"] > prefs["Action"]
    assert prefs["Strategy"] > 0


def test_extract_user_theme_preferences():
    """Should extract theme weights from played games."""
    played_games = [
        {"themes": ["Fantasy", "Open world"], "implicit_score": 9.0},
        {"themes": ["Fantasy"], "implicit_score": 7.0},
        {"themes": ["Sci-fi"], "implicit_score": 3.0},
    ]
    prefs = extract_user_theme_preferences(played_games)
    assert "Fantasy" in prefs
    assert prefs["Fantasy"] > prefs["Sci-fi"]


def test_calculate_genre_match_score():
    """Should calculate cosine similarity between user genre prefs and candidate genres."""
    user_prefs = {"Action": 8.0, "RPG": 6.0, "Strategy": 2.0}
    candidate_genres = ["Action", "RPG"]
    score = calculate_genre_match_score(user_prefs, candidate_genres)
    assert 0 <= score <= 1
    assert score > 0.5


def test_calculate_genre_match_score_no_overlap():
    """No genre overlap should give low score."""
    user_prefs = {"Action": 8.0, "RPG": 6.0}
    candidate_genres = ["Sports", "Racing"]
    score = calculate_genre_match_score(user_prefs, candidate_genres)
    assert score == 0


def test_calculate_theme_match_score():
    """Should calculate cosine similarity for themes."""
    user_prefs = {"Fantasy": 9.0, "Open world": 7.0}
    candidate_themes = ["Fantasy", "Survival"]
    score = calculate_theme_match_score(user_prefs, candidate_themes)
    assert 0 <= score <= 1
    assert score > 0


def test_calculate_questionnaire_match_score():
    """Should match questionnaire responses (real q1-q8 schema) with game features."""
    questionnaire_responses = json.dumps({
        "q1_gameplay_preference": ["Story-driven and narrative-focused"],
        "q2_game_length": "Long (20-50 hours) - I want depth",
        "q3_difficulty": "Normal - Balanced challenge",
        "q4_multiplayer": "Strictly single-player",
        "q5_genres": ["Action", "RPG"],
        "q6_themes": ["Fantasy"],
        "q7_graphics_importance": 3,
        "q8_replayability": "Sometimes, if I really loved it",
    })
    game_genres = ["Action", "RPG"]
    game_themes = ["Fantasy", "Open world"]
    game_modes = ["Single player"]

    score = calculate_questionnaire_match_score(
        questionnaire_responses,
        game_genres,
        game_themes,
        game_modes,
    )
    assert 0 <= score <= 1
    assert score > 0.5


def test_calculate_questionnaire_match_score_multiplayer_mismatch():
    """A single-player-only user shouldn't get multiplayer credit for a
    multiplayer-only game, even with genre/theme overlap."""
    questionnaire_responses = json.dumps({
        "q1_gameplay_preference": ["Story-driven and narrative-focused"],
        "q2_game_length": "Long (20-50 hours) - I want depth",
        "q3_difficulty": "Normal - Balanced challenge",
        "q4_multiplayer": "Strictly single-player",
        "q5_genres": ["Action"],
        "q6_themes": ["Fantasy"],
        "q7_graphics_importance": 3,
        "q8_replayability": "Sometimes, if I really loved it",
    })

    score = calculate_questionnaire_match_score(
        questionnaire_responses,
        ["Action"],
        ["Fantasy"],
        ["Multiplayer", "Co-op"],
    )
    # Genre + theme still match (2 checks); multiplayer contributes nothing
    # since neither branch fires for "Strictly single-player" vs a
    # multiplayer-only game.
    assert score == 1.0


def test_calculate_questionnaire_match_score_no_questionnaire():
    """Should return 0 if no questionnaire completed."""
    score = calculate_questionnaire_match_score(
        None,
        ["Action"],
        ["Fantasy"],
        ["Single player"],
    )
    assert score == 0


class TestQuestionnaireLengthMatch:
    """q2_game_length — only 3 of 8 questionnaire answers were ever read
    before this; length is one of the previously-unread ones with real
    backing data (HowLongToBeat's own main-story hours)."""

    def test_short_preference_matches_a_short_game(self):
        responses = json.dumps({"q2_game_length": "Short (< 5 hours) - I like quick experiences"})
        score = calculate_questionnaire_match_score(responses, [], [], [], game_hltb_main=3.0)
        assert score == 1.0

    def test_short_preference_does_not_match_a_long_game(self):
        responses = json.dumps({"q2_game_length": "Short (< 5 hours) - I like quick experiences"})
        score = calculate_questionnaire_match_score(responses, [], [], [], game_hltb_main=40.0)
        assert score == 0.0

    def test_very_long_preference_matches_a_50_plus_hour_game(self):
        responses = json.dumps({"q2_game_length": "Very long (50+ hours) - I love to sink time into games"})
        score = calculate_questionnaire_match_score(responses, [], [], [], game_hltb_main=80.0)
        assert score == 1.0

    def test_no_preference_gives_partial_credit_regardless_of_length(self):
        responses = json.dumps({"q2_game_length": "No preference - depends on the game"})
        score = calculate_questionnaire_match_score(responses, [], [], [], game_hltb_main=3.0)
        assert score == 0.5

    def test_missing_hltb_data_does_not_count_toward_the_score(self):
        """No real HLTB data must not silently count as a 0-hour game —
        that would make every length preference wrongly match 'Short'."""
        responses = json.dumps({"q2_game_length": "Short (< 5 hours) - I like quick experiences"})
        score = calculate_questionnaire_match_score(responses, [], [], [], game_hltb_main=None)
        assert score == 0.0  # total_checks stays 0, not a false "match"


class TestQuestionnaireDifficultyMatch:
    """q3_difficulty — checked against real Steam community tags, not
    invented. Only the two ends of the scale (a real challenge vs. a
    relaxing one) have a reliable tag-based signal."""

    def test_hard_preference_matches_a_souls_like_game(self):
        responses = json.dumps({"q3_difficulty": "Hard - I like a challenge"})
        score = calculate_questionnaire_match_score(responses, [], [], [], game_steam_tags=["Souls-like", "RPG"])
        assert score == 1.0

    def test_very_hard_preference_matches_a_difficult_game(self):
        responses = json.dumps({"q3_difficulty": "Very Hard / Souls-like - Punishing difficulty"})
        score = calculate_questionnaire_match_score(responses, [], [], [], game_steam_tags=["Difficult", "Roguelike"])
        assert score == 1.0

    def test_easy_preference_matches_a_relaxing_game(self):
        responses = json.dumps({"q3_difficulty": "Easy - I play to relax"})
        score = calculate_questionnaire_match_score(responses, [], [], [], game_steam_tags=["Relaxing", "Casual"])
        assert score == 1.0

    def test_easy_preference_does_not_match_a_souls_like_game(self):
        responses = json.dumps({"q3_difficulty": "Easy - I play to relax"})
        score = calculate_questionnaire_match_score(responses, [], [], [], game_steam_tags=["Souls-like"])
        assert score == 0.0

    def test_varies_gives_partial_credit_regardless_of_tags(self):
        responses = json.dumps({"q3_difficulty": "Varies - depends on my mood"})
        score = calculate_questionnaire_match_score(responses, [], [], [], game_steam_tags=["Souls-like"])
        assert score == 0.5

    def test_normal_preference_has_no_reliable_signal_and_is_skipped(self):
        """Normal/balanced is the default for most games — a missing tag
        says nothing, so this must not count toward the score either way."""
        responses = json.dumps({"q3_difficulty": "Normal - Balanced challenge"})
        score = calculate_questionnaire_match_score(responses, [], [], [], game_steam_tags=["Souls-like"])
        assert score == 0.0  # total_checks stays 0


class TestQuestionnaireReplayabilityMatch:
    """q8_replayability — only "I love replaying favorites" has a
    reliable tag-based signal (Replay Value/Roguelike-family tags)."""

    def test_loves_replaying_matches_a_replay_value_game(self):
        responses = json.dumps({"q8_replayability": "Yes, I love replaying favorites"})
        score = calculate_questionnaire_match_score(responses, [], [], [], game_steam_tags=["Replay Value", "RPG"])
        assert score == 1.0

    def test_loves_replaying_matches_a_roguelike(self):
        responses = json.dumps({"q8_replayability": "Yes, I love replaying favorites"})
        score = calculate_questionnaire_match_score(responses, [], [], [], game_steam_tags=["Roguelike"])
        assert score == 1.0

    def test_loves_replaying_does_not_count_without_a_replay_signal_tag(self):
        responses = json.dumps({"q8_replayability": "Yes, I love replaying favorites"})
        score = calculate_questionnaire_match_score(responses, [], [], [], game_steam_tags=["RPG", "Story Rich"])
        assert score == 0.0  # total_checks stays 0

    def test_other_replayability_answers_have_no_reliable_signal(self):
        responses = json.dumps({"q8_replayability": "Rarely, I prefer new experiences"})
        score = calculate_questionnaire_match_score(responses, [], [], [], game_steam_tags=["Replay Value"])
        assert score == 0.0  # total_checks stays 0


def test_calculate_recency_boost():
    """Recent games should get higher boost."""
    recent = datetime.now(timezone.utc) - timedelta(days=7)
    old = datetime.now(timezone.utc) - timedelta(days=365)
    
    recent_boost = calculate_recency_boost(recent)
    old_boost = calculate_recency_boost(old)
    
    assert recent_boost > old_boost
    assert recent_boost > 0
    assert old_boost >= 0


def test_calculate_recency_boost_handles_naive_datetime():
    """A DB-loaded DateTime column (no timezone=True) comes back naive —
    subtracting it from an aware `now` raises TypeError unless normalized
    first, same as recency_factor already does above."""
    naive_last_played = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=30)
    boost = calculate_recency_boost(naive_last_played)
    assert 0.0 <= boost <= 1.0


def test_normalize_features():
    """Should normalize feature dict to [0, 1] range."""
    features = {
        "genre_match": 0.8,
        "theme_match": 0.6,
        "popularity": 1500,
        "sentiment": 0.75,
    }
    normalized = normalize_features(features)
    assert all(0 <= v <= 1 for v in normalized.values())


class TestNormalizeSentiment:
    """review_sentiment_score is genuinely on [-1, 1] — clamping it into
    [0, 1] silently mapped every negative-sentiment game to the same 0.0
    as a game with no sentiment data at all, destroying the model's
    ability to learn "avoid badly-reviewed games" via this feature."""

    def test_negative_sentiment_is_not_clamped_to_zero(self):
        normalized = normalize_features({"sentiment": -0.6})
        assert normalized["sentiment"] == pytest.approx(0.2)

    def test_positive_sentiment_rescaled_not_just_clamped(self):
        normalized = normalize_features({"sentiment": 0.6})
        assert normalized["sentiment"] == pytest.approx(0.8)

    def test_missing_sentiment_lands_at_neutral_midpoint(self):
        """A game with no review data (default 0.0) must read as neutral,
        not identical to a genuinely poorly-reviewed game."""
        normalized = normalize_features({"sentiment": 0.0})
        assert normalized["sentiment"] == pytest.approx(0.5)

    def test_fully_negative_and_positive_still_clamp_to_bounds(self):
        assert normalize_features({"sentiment": -1.0})["sentiment"] == pytest.approx(0.0)
        assert normalize_features({"sentiment": 1.0})["sentiment"] == pytest.approx(1.0)


def test_build_feature_vector():
    """Should build complete feature vector for a candidate game."""
    user_profile = {
        "genre_prefs": {"Action": 8.0, "RPG": 6.0},
        "theme_prefs": {"Fantasy": 9.0},
        "questionnaire_responses": json.dumps({
            "q1_gameplay_preference": ["Story-driven and narrative-focused"],
            "q2_game_length": "Long (20-50 hours) - I want depth",
            "q3_difficulty": "Normal - Balanced challenge",
            "q4_multiplayer": "Strictly single-player",
            "q5_genres": ["Action", "RPG"],
            "q6_themes": ["Fantasy"],
            "q7_graphics_importance": 3,
            "q8_replayability": "Sometimes, if I really loved it",
        }),
    }
    
    candidate_game = {
        "genres": ["Action", "RPG"],
        "themes": ["Fantasy", "Open world"],
        "game_modes": ["Single player"],
        "popularity_score": 0.7,
        "review_sentiment_score": 0.8,
        "igdb_rating": 85,
        "hltb_main": 25,
    }
    
    features = build_feature_vector(user_profile, candidate_game)
    
    assert "genre_match" in features
    assert "theme_match" in features
    assert "questionnaire_match" in features
    assert "popularity" in features
    assert "sentiment" in features
    assert "igdb_rating" in features
    assert "hltb_main" in features
    
    assert all(isinstance(v, (int, float)) for v in features.values())


def test_blend_taste_signal_emphasis_zero_matches_implicit():
    implicit = calculate_implicit_score(
        playtime_minutes=120,
        is_favorite=False,
        personal_rating=7,
        status="playing",
        achievement_progress=0.5,
    )
    now = datetime.now(timezone.utc)
    blended = blend_taste_signal(implicit, now - timedelta(days=1), 0.0)
    assert blended == implicit


def test_recency_factor_recent_higher_than_old():
    now = datetime(2026, 4, 7, 12, 0, 0, tzinfo=timezone.utc)
    recent = now - timedelta(days=3)
    old = now - timedelta(days=400)
    assert recency_factor(recent, now) > recency_factor(old, now)


def test_blend_taste_signal_emphasis_one_uses_recency():
    implicit = 5.0
    now = datetime(2026, 4, 7, 12, 0, 0, tzinfo=timezone.utc)
    last = now - timedelta(days=2)
    blended = blend_taste_signal(implicit, last, 1.0, now=now)
    assert abs(blended - recency_factor(last, now) * 15.0) < 1e-6
