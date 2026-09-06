"""
Unit tests for recommender/nudge_inputs.py — the DB-aware assembly of a
Continue Playing nudge's comparison seeds.
"""
from unittest.mock import patch

from sqlalchemy.orm import Session

from recommender.nudge_inputs import COMPARISON_MIN_PLAYTIME_MINUTES, build_comparison_seeds
from tests.conftest import make_game, make_user, make_user_game


def _seeds_for(db, user, game, other, **ug_kwargs):
    make_user_game(db, user, other, **ug_kwargs)
    db.commit()
    with (
        patch("recommender.nudge_inputs.most_similar_seed_games_blended", return_value=[(other.id, 0.9)]),
        patch("recommender.nudge_inputs.classify_comparison_strength", return_value="strong"),
    ):
        seeds, named = build_comparison_seeds(db, user.id, game, [other.id], top_played_ids=set())
    return seeds, named


class TestBuildComparisonSeeds:
    """A comparison is only a reason if it demonstrably worked for the
    player: without this bar, Stardew Valley (90h) can be pitched against
    Prison Architect, a game with ONE hour on it."""

    def test_a_game_they_barely_touched_is_not_a_comparison(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1, name="Stardew Valley", themes=["Sandbox"])
        other = make_game(db, steam_appid=2, name="Prison Architect", themes=["Sandbox"])
        seeds, named = _seeds_for(db, user, game, other, playtime_minutes=60, status="playing")
        assert seeds == [] and named == []

    def test_real_hours_make_it_a_comparison(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1, name="A", themes=["Sandbox"])
        other = make_game(db, steam_appid=2, name="B", themes=["Sandbox"])
        seeds, _ = _seeds_for(db, user, game, other, playtime_minutes=COMPARISON_MIN_PLAYTIME_MINUTES, status="playing")
        assert [s.name for s in seeds] == ["B"]
        assert seeds[0].is_favorite is False and seeds[0].finished is False

    def test_a_favorite_counts_even_with_little_playtime(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1, name="A", themes=["Sandbox"])
        other = make_game(db, steam_appid=2, name="B", themes=["Sandbox"])
        seeds, _ = _seeds_for(db, user, game, other, playtime_minutes=60, status="playing", is_favorite=True)
        assert seeds and seeds[0].is_favorite is True

    def test_a_finished_game_counts(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1, name="A", themes=["Sandbox"])
        other = make_game(db, steam_appid=2, name="B", themes=["Sandbox"])
        seeds, _ = _seeds_for(db, user, game, other, playtime_minutes=60, status="played")
        assert seeds and seeds[0].finished is True

    def test_a_highly_rated_game_counts(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1, name="A", themes=["Sandbox"])
        other = make_game(db, steam_appid=2, name="B", themes=["Sandbox"])
        seeds, _ = _seeds_for(db, user, game, other, playtime_minutes=60, status="playing", personal_rating=8)
        assert seeds and seeds[0].personal_rating == 8

    def test_no_hours_field_ever_reaches_a_seed(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1, name="A", themes=["Sandbox"])
        other = make_game(db, steam_appid=2, name="B", themes=["Sandbox"])
        seeds, _ = _seeds_for(db, user, game, other, playtime_minutes=12000, status="playing")
        assert not any("hour" in f or "playtime" in f for f in type(seeds[0]).__dataclass_fields__)
