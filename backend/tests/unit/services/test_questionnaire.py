"""
Unit tests for questionnaire service (see specs/enhanced-recommendations.md Phase 1).
"""

import pytest
from services.questionnaire import (
    get_questionnaire,
    validate_questionnaire_responses,
    QUESTIONNAIRE,
)


class TestQuestionnaire:
    """Test questionnaire definition and validation."""

    def test_questionnaire_has_8_questions(self):
        questions = get_questionnaire()
        assert len(questions) == 8

    def test_all_questions_have_required_fields(self):
        questions = get_questionnaire()
        for q in questions:
            assert "id" in q
            assert "text" in q
            assert "type" in q

    def test_question_ids_are_unique(self):
        questions = get_questionnaire()
        ids = [q["id"] for q in questions]
        assert len(ids) == len(set(ids))

    def test_valid_responses_pass_validation(self):
        valid_responses = {
            "q1_gameplay_preference": ["Story-driven and narrative-focused"],
            "q2_game_length": "Medium (5-20 hours) - A good weekend game",
            "q3_difficulty": "Normal - Balanced challenge",
            "q4_multiplayer": "Prefer single-player but open to co-op",
            "q5_genres": ["Action", "RPG"],
            "q6_themes": ["Fantasy", "Sci-Fi"],
            "q7_graphics_importance": 3,
            "q8_replayability": "Sometimes, if I really loved it",
        }
        assert validate_questionnaire_responses(valid_responses) is True

    def test_missing_required_field_fails(self):
        incomplete_responses = {
            "q1_gameplay_preference": ["Story-driven and narrative-focused"],
            # Missing other required fields
        }
        with pytest.raises(ValueError):
            validate_questionnaire_responses(incomplete_responses)

    def test_empty_multiple_choice_fails(self):
        responses = {
            "q1_gameplay_preference": ["Story-driven and narrative-focused"],
            "q2_game_length": "Medium (5-20 hours) - A good weekend game",
            "q3_difficulty": "Normal - Balanced challenge",
            "q4_multiplayer": "Prefer single-player but open to co-op",
            "q5_genres": [],  # Empty list not allowed
            "q6_themes": ["Fantasy"],
            "q7_graphics_importance": 3,
            "q8_replayability": "Sometimes, if I really loved it",
        }
        with pytest.raises(ValueError):
            validate_questionnaire_responses(responses)

    def test_empty_gameplay_preference_fails(self):
        responses = {
            "q1_gameplay_preference": [],  # Empty list not allowed
            "q2_game_length": "Medium (5-20 hours) - A good weekend game",
            "q3_difficulty": "Normal - Balanced challenge",
            "q4_multiplayer": "Prefer single-player but open to co-op",
            "q5_genres": ["Action"],
            "q6_themes": ["Fantasy"],
            "q7_graphics_importance": 3,
            "q8_replayability": "Sometimes, if I really loved it",
        }
        with pytest.raises(ValueError):
            validate_questionnaire_responses(responses)

    def test_invalid_scale_value_fails(self):
        responses = {
            "q1_gameplay_preference": ["Story-driven and narrative-focused"],
            "q2_game_length": "Medium (5-20 hours) - A good weekend game",
            "q3_difficulty": "Normal - Balanced challenge",
            "q4_multiplayer": "Prefer single-player but open to co-op",
            "q5_genres": ["Action"],
            "q6_themes": ["Fantasy"],
            "q7_graphics_importance": 10,  # Out of range (1-5)
            "q8_replayability": "Sometimes, if I really loved it",
        }
        with pytest.raises(ValueError):
            validate_questionnaire_responses(responses)

    def test_questionnaire_definition_structure(self):
        assert len(QUESTIONNAIRE) == 8
        
        # Check first question — multiple_choice since the categories
        # (story-driven, strategic, exploration...) aren't mutually exclusive
        q1 = QUESTIONNAIRE[0]
        assert q1.id == "q1_gameplay_preference"
        assert q1.type == "multiple_choice"
        assert len(q1.options) == 5
        
        # Check multiple choice question
        q5 = QUESTIONNAIRE[4]
        assert q5.id == "q5_genres"
        assert q5.type == "multiple_choice"
        assert "Action" in q5.options
        assert "RPG" in q5.options
        
        # Check scale question
        q7 = QUESTIONNAIRE[6]
        assert q7.id == "q7_graphics_importance"
        assert q7.type == "scale"
        assert q7.min_value == 1
        assert q7.max_value == 5
