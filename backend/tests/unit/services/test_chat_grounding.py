"""
The chat's fact sheet: real numbers about the user's own library, rendered
so the model can paraphrase them and the validator can recognise them.
"""
from datetime import datetime

import pytest

from services.chat_grounding import (
    LIST_CAP,
    build_grounding,
    game_fact_lines,
    is_personal_data_question,
    numbers_in,
    render_fact_sheet,
)
from tests.conftest import make_game, make_user, make_user_game, make_wishlist


def _library(db, user):
    """Six rows covering every status, one hidden, one rated, two dated."""
    rows = []
    specs = [
        ("Assassin's Creed Shadows", 13542, "playing", 10, datetime(2026, 9, 6, 21, 6)),
        ("Ghost of Tsushima", 12168, "played", 10, datetime(2026, 2, 25, 3, 37)),
        ("ELDEN RING", 330, "paused", None, None),
        ("The Forgotten City", 0, "backlog", None, None),
        ("Windbound", 60, "abandoned", 4, None),
        ("Hidden One", 600, "played", None, None),
    ]
    for i, (name, minutes, status, rating, last_played) in enumerate(specs):
        game = make_game(db, steam_appid=1000 + i, name=name, genres=["Adventure"])
        rows.append(make_user_game(
            db, user, game, playtime_minutes=minutes, status=status,
            personal_rating=rating, hidden=(name == "Hidden One"), last_played=last_played,
        ))
    return rows


class TestIsPersonalDataQuestion:
    @pytest.mark.parametrize("message", [
        "How many games do I own?",
        "What's my most played game?",
        "Do I have Elden Ring?",
        "What is in my backlog?",
        "Which RPGs are in my library?",
        "What have I played recently?",
    ])
    def test_personal_cues(self, message):
        assert is_personal_data_question(message) is True

    @pytest.mark.parametrize("message", [
        "What makes From Software games special?",
        "Best co-op games to play with a friend?",
        "Recommend a short RPG for a weekend",
    ])
    def test_general_questions(self, message):
        assert is_personal_data_question(message) is False


class TestRenderFactSheet:
    def test_totals_come_first_as_digits(self, db):
        user = make_user(db)
        rows = _library(db, user)
        text, _ = render_fact_sheet(rows, {})
        lines = text.split("\n")
        assert lines[1] == "Games owned: 6"
        assert lines[2] == "Total hours played: 445.0h"
        assert "Status counts: playing 1, played 2, backlog 1, paused 1, abandoned 1" in text
        assert "Games rated: 3" in text
        assert "Wishlist games: 0" in text

    def test_hidden_games_count_like_stats_does(self, db):
        """GET /stats counts hidden rows; the sheet must show the same
        Total Games figure the Library page header does."""
        user = make_user(db)
        rows = _library(db, user)
        text, _ = render_fact_sheet(rows, {})
        assert "Games owned: 6" in text

    def test_parity_with_get_stats(self, db):
        from api.stats import get_stats
        from schemas import LibraryStats

        user = make_user(db)
        rows = _library(db, user)
        stats = get_stats(user=user, db=db)
        stats = stats if isinstance(stats, LibraryStats) else LibraryStats.model_validate(stats)
        text, _ = render_fact_sheet(rows, {})
        assert f"Games owned: {stats.total_games}" in text
        assert f"Total hours played: {stats.total_playtime_hours}h" in text
        assert f"backlog {stats.backlog_count}" in text

    def test_lists_are_capped_and_never_state_their_own_length(self, db):
        user = make_user(db)
        for i in range(LIST_CAP + 3):
            game = make_game(db, steam_appid=2000 + i, name=f"Game {i}")
            make_user_game(db, user, game, playtime_minutes=100 * (i + 1), status="played")
        rows = user.user_games
        text, names = render_fact_sheet(rows, {})
        played_lines = [l for l in text.split("\n") if l.startswith("- Game")]
        assert len(played_lines) == LIST_CAP
        assert "Most played, highest first:" in text
        assert f"top {LIST_CAP}" not in text.lower()
        assert len(names) == LIST_CAP

    def test_most_played_highest_rated_and_recent_lists(self, db):
        user = make_user(db)
        rows = _library(db, user)
        text, names = render_fact_sheet(rows, {})
        assert "- Assassin's Creed Shadows: 225.7h (playing)" in text
        assert "- Ghost of Tsushima: 10/10 (played)" in text
        assert "- Windbound: 4/10 (abandoned)" in text
        assert "- Assassin's Creed Shadows: last played 2026-09-06, 225.7h total (playing)" in text
        # The unplayed backlog game has no hours and no date, so it is in no list.
        assert "The Forgotten City" not in text
        assert "The Forgotten City" not in names

    def test_a_row_without_last_played_never_appears_in_recent(self, db):
        user = make_user(db)
        rows = _library(db, user)
        text, _ = render_fact_sheet(rows, {})
        recent_block = text.split("Most recently played, most recent first:")[1]
        assert "ELDEN RING" not in recent_block

    def test_every_written_name_is_reported(self, db):
        user = make_user(db)
        rows = _library(db, user)
        text, names = render_fact_sheet(rows, {})
        for name in names:
            assert name in text

    def test_wishlist_count(self, db):
        user = make_user(db)
        rows = _library(db, user)
        wanted = make_game(db, steam_appid=9999, name="Elden Ring Nightreign")
        make_wishlist(db, user, wanted)
        text, _ = render_fact_sheet(rows, {wanted.id: wanted.name})
        assert "Wishlist games: 1" in text


class TestNumbersIn:
    def test_each_number_is_known_only_for_its_kind(self):
        counts, hours_, ratings = numbers_in("Games owned: 304\nTotal hours played: 4005.5h\n- X: 10/10")
        assert counts == {304.0}
        assert hours_ == {4005.5}
        assert ratings == {10.0}

    def test_iso_dates_do_not_leak_small_integers(self):
        counts, hours_, _ = numbers_in("- X: last played 2026-09-06, 15.4h total")
        assert counts == set()
        assert hours_ == {15.4}


class TestGameFactLines:
    def test_paused_game_card(self, db):
        user = make_user(db)
        game = make_game(db, steam_appid=1245620, name="ELDEN RING")
        ug = make_user_game(db, user, game, playtime_minutes=330, status="paused")
        line = game_fact_lines(ug)
        assert "ELDEN RING — owned: yes" in line
        assert "status: paused" in line
        assert "played: 5.5h" in line
        assert "rating: not rated" in line
        assert "last played: unknown" in line


class TestBuildGrounding:
    def test_known_numbers_cover_the_sheet(self, db):
        user = make_user(db)
        _library(db, user)
        ctx = build_grounding(user, db, "How many games do I own?")
        assert 6.0 in ctx.known_counts
        assert 445.0 in ctx.known_hours
        assert ctx.known_ratings == {10.0, 4.0}
        assert ctx.is_personal is True
        assert ctx.selectors_fired == ["fact_sheet"]
        assert "Assassin's Creed Shadows" in ctx.injected_names

    def test_general_question_is_not_personal(self, db):
        user = make_user(db)
        _library(db, user)
        ctx = build_grounding(user, db, "What makes From Software games special?")
        assert ctx.is_personal is False
        assert ctx.facts_text.startswith("Player library facts")

    def test_context_game_ids_inject_cards(self, db):
        user = make_user(db)
        rows = _library(db, user)
        elden = next(ug for ug in rows if ug.game.name == "ELDEN RING")
        ctx = build_grounding(user, db, "Tell me about this", context_game_ids=[elden.game_id])
        assert "Selected games:" in ctx.facts_text
        assert "ELDEN RING — owned: yes; status: paused; played: 5.5h" in ctx.facts_text
        assert "context_game_ids" in ctx.selectors_fired
        assert 5.5 in ctx.known_hours

    def test_empty_library_still_renders_totals(self, db):
        user = make_user(db)
        ctx = build_grounding(user, db, "How many games do I own?")
        assert "Games owned: 0" in ctx.facts_text
        assert "Most played" not in ctx.facts_text
