"""
Taste questionnaire definition and validation (see specs/enhanced-recommendations.md Phase 1).

8-question questionnaire to capture user gaming preferences.
"""

from typing import Dict, List, Any
from pydantic import BaseModel, Field, field_validator


class QuestionnaireQuestion(BaseModel):
    """Single questionnaire question definition."""
    id: str
    text: str
    type: str  # "single_choice", "multiple_choice", "scale"
    options: List[str] = []
    min_value: int = 1
    max_value: int = 5


# 8-question taste questionnaire
QUESTIONNAIRE: List[QuestionnaireQuestion] = [
    QuestionnaireQuestion(
        id="q1_gameplay_preference",
        text="What type of gameplay do you prefer? (Select all that apply)",
        type="multiple_choice",
        options=[
            "Story-driven and narrative-focused",
            "Competitive and skill-based",
            "Exploration and discovery",
            "Strategic and tactical",
            "Casual and relaxing",
        ]
    ),
    QuestionnaireQuestion(
        id="q2_game_length",
        text="How long do you typically like your games to be?",
        type="single_choice",
        options=[
            "Short (< 5 hours) - I like quick experiences",
            "Medium (5-20 hours) - A good weekend game",
            "Long (20-50 hours) - I want depth",
            "Very long (50+ hours) - I love to sink time into games",
            "No preference - depends on the game",
        ]
    ),
    QuestionnaireQuestion(
        id="q3_difficulty",
        text="What difficulty level do you enjoy?",
        type="single_choice",
        options=[
            "Easy - I play to relax",
            "Normal - Balanced challenge",
            "Hard - I like a challenge",
            "Very Hard / Souls-like - Punishing difficulty",
            "Varies - depends on my mood",
        ]
    ),
    QuestionnaireQuestion(
        id="q4_multiplayer",
        text="How do you feel about multiplayer games?",
        type="single_choice",
        options=[
            "Love them - mostly play multiplayer",
            "Enjoy them - mix of single and multiplayer",
            "Prefer single-player but open to co-op",
            "Strictly single-player",
            "No strong preference",
        ]
    ),
    QuestionnaireQuestion(
        id="q5_genres",
        text="Which genres do you enjoy? (Select all that apply)",
        type="multiple_choice",
        options=[
            "Action",
            "RPG",
            "Strategy",
            "Puzzle",
            "Adventure",
            "Simulation",
            "Horror",
            "Platformer",
            "Racing",
            "Sports",
        ]
    ),
    QuestionnaireQuestion(
        id="q6_themes",
        text="Which themes appeal to you? (Select all that apply)",
        type="multiple_choice",
        options=[
            "Fantasy",
            "Sci-Fi",
            "Historical",
            "Modern/Contemporary",
            "Post-Apocalyptic",
            "Horror/Dark",
            "Humor/Comedy",
            "Mystery/Detective",
        ]
    ),
    QuestionnaireQuestion(
        id="q7_graphics_importance",
        text="How important are graphics to you?",
        type="scale",
        min_value=1,
        max_value=5,
    ),
    QuestionnaireQuestion(
        id="q8_replayability",
        text="Do you replay games?",
        type="single_choice",
        options=[
            "Yes, I love replaying favorites",
            "Sometimes, if I really loved it",
            "Rarely, I prefer new experiences",
            "Never, too many games in my backlog",
        ]
    ),
]


class QuestionnaireResponse(BaseModel):
    """User's response to the questionnaire."""
    q1_gameplay_preference: List[str]
    q2_game_length: str
    q3_difficulty: str
    q4_multiplayer: str
    q5_genres: List[str]
    q6_themes: List[str]
    q7_graphics_importance: int = Field(ge=1, le=5)
    q8_replayability: str

    @field_validator("q1_gameplay_preference", "q5_genres", "q6_themes")
    @classmethod
    def validate_multiple_choice(cls, v):
        if not v or len(v) == 0:
            raise ValueError("At least one option must be selected")
        return v


def validate_questionnaire_responses(responses: Dict[str, Any]) -> bool:
    """
    Validate questionnaire responses against the schema.
    Returns True if valid, raises ValueError if invalid.
    """
    try:
        QuestionnaireResponse(**responses)
        return True
    except Exception as e:
        raise ValueError(f"Invalid questionnaire responses: {str(e)}")


def get_questionnaire() -> List[Dict[str, Any]]:
    """Get the questionnaire definition as a list of dicts."""
    return [q.model_dump() for q in QUESTIONNAIRE]
