"""
build_taste_profile_summary and its section builders — the backend for
the "What I've Learned" Insights tab. Confirms every real signal (play
history, ratings/reviews, questionnaire, feedback) is reshaped honestly,
and that each section degrades independently with a real note rather
than a misleading 0/empty.
"""
import json
from datetime import datetime, timezone
from types import SimpleNamespace

from models import UserProfile, UserReview, RecommendationFeedback
from services.taste_profile import (
    MIN_TAG_DRIVER_COUNT,
    _net_driver_counts,
    compute_feedback_stats,
    build_taste_profile_summary,
    build_ratings_summary,
    list_rated_reviewed_games,
    _build_play_history,
    _example_games_for,
    _build_questionnaire,
    _format_answer,
    _QUESTIONNAIRE_IDS_NOT_USED_IN_MATCHING,
)
from tests.conftest import make_game, make_user, make_user_game


def _fake_game(name, genres=None, themes=None):
    """A lightweight stand-in for a Game ORM row — _example_games_for only
    ever reads .name/.genres/.themes, so a real Game/DB isn't needed."""
    return SimpleNamespace(name=name, genres=genres or [], themes=themes or [])


class TestExampleGamesFor:
    def test_finds_games_carrying_the_name_ranked_by_weight_descending(self):
        played = [
            (0.2, _fake_game("Low Weight RPG", genres=["RPG"])),
            (0.9, _fake_game("High Weight RPG", genres=["RPG"])),
            (0.5, _fake_game("Mid Weight RPG", genres=["RPG"])),
        ]
        assert _example_games_for("RPG", played, "genres") == ["High Weight RPG", "Mid Weight RPG", "Low Weight RPG"]

    def test_excludes_games_that_do_not_carry_the_name(self):
        played = [(0.9, _fake_game("Strategy Game", genres=["Strategy"]))]
        assert _example_games_for("RPG", played, "genres") == []

    def test_caps_at_the_limit(self):
        played = [(float(i), _fake_game(f"Game{i}", genres=["RPG"])) for i in range(5)]
        assert len(_example_games_for("RPG", played, "genres", limit=3)) == 3

    def test_empty_played_games_returns_empty(self):
        assert _example_games_for("RPG", [], "genres") == []

    def test_works_for_themes_via_the_attr_param(self):
        played = [(0.9, _fake_game("Fantasy Game", themes=["Fantasy"]))]
        assert _example_games_for("Fantasy", played, "themes") == ["Fantasy Game"]


class TestBuildPlayHistory:
    def test_zero_games_considered_gets_a_call_to_action_note(self):
        result = _build_play_history({"genre_prefs": {}, "theme_prefs": {}, "total_played_games": 0})
        assert result.games_considered == 0
        assert result.top_genres == []
        assert "play some games" in result.note.lower()

    def test_top_genres_ranked_by_weight_and_capped_at_eight_with_real_examples(self):
        genre_prefs = {f"Genre{i}": float(i) for i in range(1, 12)}
        played_games_by_weight = [(float(i), _fake_game(f"Game{i}", genres=[f"Genre{i}"])) for i in range(1, 12)]
        result = _build_play_history({
            "genre_prefs": genre_prefs, "theme_prefs": {}, "total_played_games": 5,
            "played_games_by_weight": played_games_by_weight,
        })
        assert len(result.top_genres) == 8
        assert [g.name for g in result.top_genres] == ["Genre11", "Genre10", "Genre9", "Genre8", "Genre7", "Genre6", "Genre5", "Genre4"]
        assert result.top_genres[0].example_games == ["Game11"]

    def test_zero_weight_entries_are_excluded(self):
        played_games_by_weight = [(0.5, _fake_game("Elden Ring", genres=["RPG"]))]
        result = _build_play_history({
            "genre_prefs": {"Action": 0.0, "RPG": 0.5}, "theme_prefs": {}, "total_played_games": 3,
            "played_games_by_weight": played_games_by_weight,
        })
        assert [g.name for g in result.top_genres] == ["RPG"]
        assert result.top_genres[0].example_games == ["Elden Ring"]

    def test_a_wishlist_only_genre_with_no_played_game_is_dropped_not_shown_empty(self):
        # "Horror" is the top genre_prefs weight but has no entry in
        # played_games_by_weight (a wishlist-only pseudo-game has no real
        # Game object) — it must not render as an example-less card.
        result = _build_play_history({
            "genre_prefs": {"Horror": 0.9, "RPG": 0.5},
            "theme_prefs": {},
            "total_played_games": 3,
            "played_games_by_weight": [(0.5, _fake_game("Elden Ring", genres=["RPG"]))],
        })
        assert [g.name for g in result.top_genres] == ["RPG"]

    def test_populated_note_cites_the_real_game_count(self):
        result = _build_play_history({"genre_prefs": {"RPG": 0.5}, "theme_prefs": {}, "total_played_games": 7})
        assert "7 game" in result.note


class TestBuildRatings:
    def test_no_ratings_or_reviews_gets_a_call_to_action_note(self, db):
        user = make_user(db)
        result = build_ratings_summary(user, db)
        assert result.rated_count == 0
        assert result.avg_rating is None
        assert result.reviews_written == 0
        assert "rate a few games" in result.note.lower()

    def test_aggregates_personal_ratings_and_review_recommend_counts(self, db):
        user = make_user(db)
        g1 = make_game(db, steam_appid=1, name="Game 1")
        g2 = make_game(db, steam_appid=2, name="Game 2")
        g3 = make_game(db, steam_appid=3, name="Game 3")
        make_user_game(db, user, g1, personal_rating=9)
        make_user_game(db, user, g2, personal_rating=5)
        db.add(UserReview(user_id=user.id, game_id=g1.id, review_text="Loved it", would_recommend=True))
        db.add(UserReview(user_id=user.id, game_id=g3.id, review_text="Not for me", would_recommend=False))
        db.commit()

        result = build_ratings_summary(user, db)

        assert result.rated_count == 2
        assert result.avg_rating == 7.0
        assert result.reviews_written == 2
        assert result.would_recommend_count == 1
        assert result.would_not_recommend_count == 1
        assert "2 rating(s) and 2 review(s)" in result.note


class TestFormatAnswer:
    def test_multiple_choice_joins_with_commas(self):
        q = {"type": "multiple_choice", "max_value": 5}
        assert _format_answer(q, ["Action", "RPG"]) == "Action, RPG"

    def test_multiple_choice_empty_list_is_none(self):
        q = {"type": "multiple_choice", "max_value": 5}
        assert _format_answer(q, []) is None

    def test_scale_renders_as_fraction_of_max(self):
        q = {"type": "scale", "max_value": 5}
        assert _format_answer(q, 3) == "3/5"

    def test_single_choice_passes_through(self):
        q = {"type": "single_choice", "max_value": 5}
        assert _format_answer(q, "Hard - I like a challenge") == "Hard - I like a challenge"

    def test_missing_value_is_none(self):
        q = {"type": "single_choice", "max_value": 5}
        assert _format_answer(q, None) is None


class TestBuildQuestionnaire:
    def test_no_profile_row_is_not_completed(self):
        result = _build_questionnaire(None)
        assert result.completed is False
        assert result.answers == []
        assert "settings" in result.note.lower()

    def test_completed_at_with_no_real_answers_is_not_completed(self):
        profile = UserProfile(
            user_id=1,
            questionnaire_responses=json.dumps({}),
            questionnaire_completed_at=datetime.now(timezone.utc),
        )
        result = _build_questionnaire(profile)
        assert result.completed is False
        assert result.answers == []

    def test_q1_and_q7_are_marked_not_used_in_matching_everything_else_is(self):
        responses = {
            "q1_gameplay_preference": ["Exploration and discovery"],
            "q2_game_length": "Long (20-50 hours) - I want depth",
            "q3_difficulty": "Hard - I like a challenge",
            "q4_multiplayer": "Strictly single-player",
            "q5_genres": ["Role-playing (RPG)", "Strategy"],
            "q6_themes": ["Fantasy"],
            "q7_graphics_importance": 4,
            "q8_replayability": "Sometimes, if I really loved it",
        }
        profile = UserProfile(
            user_id=1,
            questionnaire_responses=json.dumps(responses),
            questionnaire_completed_at=datetime.now(timezone.utc),
        )
        result = _build_questionnaire(profile)

        assert result.completed is True
        assert len(result.answers) == 8
        by_id = {a.question_id: a for a in result.answers}
        for qid in _QUESTIONNAIRE_IDS_NOT_USED_IN_MATCHING:
            assert by_id[qid].used_in_matching is False
        for qid in set(responses) - _QUESTIONNAIRE_IDS_NOT_USED_IN_MATCHING:
            assert by_id[qid].used_in_matching is True
        assert by_id["q5_genres"].answer_display == "Role-playing (RPG), Strategy"
        assert by_id["q7_graphics_importance"].answer_display == "4/5"

    def test_malformed_json_degrades_to_empty_instead_of_raising(self):
        profile = UserProfile(
            user_id=1,
            questionnaire_responses="not valid json{",
            questionnaire_completed_at=datetime.now(timezone.utc),
        )
        result = _build_questionnaire(profile)
        assert result.completed is False
        assert result.answers == []


class TestNetDriverCounts:
    def test_a_single_occurrence_never_surfaces_even_unopposed(self):
        liked, disliked = _net_driver_counts({"RPG": 1}, {})
        assert liked == {} and disliked == {}

    def test_a_tag_equally_common_on_both_sides_is_dropped_from_both(self):
        liked, disliked = _net_driver_counts({"RPG": 2}, {"RPG": 2})
        assert liked == {} and disliked == {}

    def test_the_winning_side_keeps_its_count_the_losing_side_is_dropped(self):
        liked, disliked = _net_driver_counts({"RPG": 4}, {"RPG": 1})
        assert liked == {"RPG": 4}
        assert disliked == {}

    def test_a_tied_count_is_dropped_even_below_the_minimum(self):
        liked, disliked = _net_driver_counts({"RPG": 1}, {"RPG": 1})
        assert liked == {} and disliked == {}

    def test_exactly_the_minimum_with_nothing_on_the_other_side_surfaces(self):
        liked, disliked = _net_driver_counts({"RPG": MIN_TAG_DRIVER_COUNT}, {})
        assert liked == {"RPG": MIN_TAG_DRIVER_COUNT} and disliked == {}

    def test_independent_tags_are_judged_on_their_own(self):
        liked, disliked = _net_driver_counts({"RPG": 3, "Indie": 1}, {"Sports": 2, "RPG": 1})
        assert liked == {"RPG": 3}
        assert disliked == {"Sports": 2}


class TestComputeFeedbackStats:
    def test_matches_the_original_feedback_stats_endpoint_shape(self, db):
        user = make_user(db)
        liked_games = [make_game(db, steam_appid=i, name=f"Liked {i}", genres=["RPG"]) for i in range(1, 3)]
        disliked_games = [make_game(db, steam_appid=i, name=f"Disliked {i}", genres=["Sports"]) for i in range(3, 5)]
        for g in liked_games:
            db.add(RecommendationFeedback(user_id=user.id, game_id=g.id, feedback_type="like"))
        for g in disliked_games:
            db.add(RecommendationFeedback(user_id=user.id, game_id=g.id, feedback_type="dislike"))
        db.commit()

        result = compute_feedback_stats(user, db)

        assert result.total_likes == 2
        assert result.total_dislikes == 2
        assert result.liked_genres[0].genre == "RPG" and result.liked_genres[0].count == 2
        assert result.disliked_genres[0].genre == "Sports" and result.disliked_genres[0].count == 2

    def test_aggregates_themes_the_same_way_as_genres(self, db):
        user = make_user(db)
        liked_games = [make_game(db, steam_appid=i, name=f"Liked {i}", genres=["RPG"], themes=["Fantasy", "Drama"]) for i in range(1, 3)]
        disliked_games = [make_game(db, steam_appid=i, name=f"Disliked {i}", genres=["Sports"], themes=["Modern"]) for i in range(3, 5)]
        for g in liked_games:
            db.add(RecommendationFeedback(user_id=user.id, game_id=g.id, feedback_type="like"))
        for g in disliked_games:
            db.add(RecommendationFeedback(user_id=user.id, game_id=g.id, feedback_type="dislike"))
        db.commit()

        result = compute_feedback_stats(user, db)

        liked_theme_names = {t.theme for t in result.liked_themes}
        assert liked_theme_names == {"Fantasy", "Drama"}
        assert result.disliked_themes[0].theme == "Modern" and result.disliked_themes[0].count == 2

    def test_has_no_length_stat(self, db):
        user = make_user(db)
        game = make_game(db, steam_appid=1, name="Liked Game", hltb_main=25.5)
        db.add(RecommendationFeedback(user_id=user.id, game_id=game.id, feedback_type="like"))
        db.commit()

        result = compute_feedback_stats(user, db)

        assert not hasattr(result, "avg_liked_length")

    def test_a_genre_common_to_several_likes_and_one_dislike_is_not_listed_as_disliked(self, db):
        # The exact case flagged live: RPG showed up in 4 liked games and
        # 1 disliked one; the disliked game's genre isn't why it was
        # disliked, and a single occurrence there is noise regardless.
        user = make_user(db)
        liked_games = [make_game(db, steam_appid=i, name=f"Liked {i}", genres=["RPG"]) for i in range(1, 5)]
        disliked_game = make_game(db, steam_appid=5, name="Disliked", genres=["RPG", "Adventure", "Indie"])
        for g in liked_games:
            db.add(RecommendationFeedback(user_id=user.id, game_id=g.id, feedback_type="like"))
        db.add(RecommendationFeedback(user_id=user.id, game_id=disliked_game.id, feedback_type="dislike"))
        db.commit()

        result = compute_feedback_stats(user, db)

        disliked_genre_names = {g.genre for g in result.disliked_genres}
        assert "RPG" not in disliked_genre_names
        assert disliked_genre_names == set()  # Adventure/Indie are also single occurrences
        assert [(g.genre, g.count) for g in result.liked_genres] == [("RPG", 4)]


class TestBuildTasteProfileSummary:
    def test_fresh_account_gets_honest_notes_in_every_section_not_a_crash(self, db):
        user = make_user(db)

        result = build_taste_profile_summary(user, db)

        assert result.play_history.games_considered == 0
        assert result.questionnaire.completed is False
        assert result.taste_description is None
        assert not hasattr(result, "feedback")
        assert not hasattr(result, "ratings")

    def test_populated_account_reflects_every_real_signal(self, db):
        user = make_user(db)
        played_game = make_game(db, steam_appid=1, name="Played Game", genres=["RPG"])
        make_user_game(db, user, played_game, playtime_minutes=600, personal_rating=9)
        db.add(UserProfile(
            user_id=user.id,
            taste_description="story-driven RPGs",
            questionnaire_responses=json.dumps({"q2_game_length": "Long (20-50 hours) - I want depth"}),
            questionnaire_completed_at=datetime.now(timezone.utc),
        ))
        db.commit()

        result = build_taste_profile_summary(user, db)

        assert result.play_history.games_considered == 1
        assert any(g.name == "RPG" for g in result.play_history.top_genres)
        assert result.questionnaire.completed is True
        assert result.taste_description == "story-driven RPGs"


class TestListRatedReviewedGames:
    def test_empty_when_nothing_rated_or_reviewed(self, db):
        user = make_user(db)
        assert list_rated_reviewed_games(user, db) == []

    def test_includes_a_game_with_only_a_rating_and_no_review(self, db):
        user = make_user(db)
        game = make_game(db, steam_appid=1, name="Rated Only")
        make_user_game(db, user, game, personal_rating=8)

        entries = list_rated_reviewed_games(user, db)

        assert len(entries) == 1
        assert entries[0].name == "Rated Only"
        assert entries[0].personal_rating == 8
        assert entries[0].review_text is None
        assert entries[0].would_recommend is None

    def test_includes_a_game_with_only_a_review_and_no_rating(self, db):
        user = make_user(db)
        game = make_game(db, steam_appid=1, name="Reviewed Only")
        make_user_game(db, user, game)
        db.add(UserReview(user_id=user.id, game_id=game.id, review_text="Great story", would_recommend=True))
        db.commit()

        entries = list_rated_reviewed_games(user, db)

        assert len(entries) == 1
        assert entries[0].name == "Reviewed Only"
        assert entries[0].personal_rating is None
        assert entries[0].review_text == "Great story"
        assert entries[0].would_recommend is True

    def test_includes_a_game_with_both_rating_and_review(self, db):
        user = make_user(db)
        game = make_game(db, steam_appid=1, name="Both")
        make_user_game(db, user, game, personal_rating=10)
        db.add(UserReview(user_id=user.id, game_id=game.id, review_text="Loved it", would_recommend=True))
        db.commit()

        entries = list_rated_reviewed_games(user, db)

        assert len(entries) == 1
        assert entries[0].personal_rating == 10
        assert entries[0].review_text == "Loved it"

    def test_excludes_a_game_with_neither_rating_nor_review(self, db):
        user = make_user(db)
        game = make_game(db, steam_appid=1, name="Untouched")
        make_user_game(db, user, game, playtime_minutes=120)

        assert list_rated_reviewed_games(user, db) == []

    def test_sorted_by_rating_descending_with_unrated_last(self, db):
        user = make_user(db)
        low = make_game(db, steam_appid=1, name="Low Rated")
        high = make_game(db, steam_appid=2, name="High Rated")
        unrated = make_game(db, steam_appid=3, name="Unrated Reviewed")
        make_user_game(db, user, low, personal_rating=3)
        make_user_game(db, user, high, personal_rating=9)
        make_user_game(db, user, unrated)
        db.add(UserReview(user_id=user.id, game_id=unrated.id, review_text="No score given", would_recommend=None))
        db.commit()

        entries = list_rated_reviewed_games(user, db)

        assert [e.name for e in entries] == ["High Rated", "Low Rated", "Unrated Reviewed"]

    def test_carries_cover_fields_coverThumbSrcs_needs(self, db):
        user = make_user(db)
        game = make_game(
            db, steam_appid=570, name="Covered Game",
            header_image="https://example.com/header.jpg",
            igdb_cover_url="https://example.com/cover.jpg",
            igdb_artwork_url="https://example.com/art.jpg",
            igdb_artwork_width=1920, igdb_artwork_height=1080,
        )
        make_user_game(db, user, game, personal_rating=7)

        entry = list_rated_reviewed_games(user, db)[0]

        assert entry.steam_appid == 570
        assert entry.header_image == "https://example.com/header.jpg"
        assert entry.igdb_cover_url == "https://example.com/cover.jpg"
        assert entry.igdb_artwork_url == "https://example.com/art.jpg"
        assert entry.igdb_artwork_width == 1920
        assert entry.igdb_artwork_height == 1080
