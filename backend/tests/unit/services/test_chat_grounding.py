"""
The chat's fact sheet: real numbers about the user's own library, rendered
so the model can paraphrase them and the validator can recognise them.
"""
from datetime import datetime

import pytest

from services.chat_grounding import (
    FILTER_LIST_CAP,
    LIST_CAP,
    build_grounding,
    detect_genre,
    detect_ownership_question,
    detect_status,
    detect_subscription,
    filtered_library,
    game_fact_lines,
    is_personal_data_question,
    load_subscription_sources,
    numbers_in,
    render_fact_sheet,
    resolve_library_games,
)
from tests.conftest import make_game, make_user, make_user_game, make_wishlist

_RPG = ["Role-playing (RPG)"]


def _library(db, user):
    """Six rows covering every status, one hidden, one rated, two dated."""
    rows = []
    specs = [
        ("Assassin's Creed Shadows", 13542, "playing", 10, datetime(2026, 9, 6, 21, 6), _RPG),
        ("Ghost of Tsushima", 12168, "played", 10, datetime(2026, 2, 25, 3, 37), ["Adventure"]),
        ("ELDEN RING", 330, "paused", None, None, _RPG),
        ("The Forgotten City", 0, "backlog", None, None, _RPG),
        ("Windbound", 60, "abandoned", 4, None, ["Adventure"]),
        ("Hidden One", 600, "played", None, None, ["Adventure"]),
    ]
    for i, (name, minutes, status, rating, last_played, genres) in enumerate(specs):
        game = make_game(db, steam_appid=1000 + i, name=name, genres=genres)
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

    def test_numerals_inside_game_names_do_not_become_known_counts(self):
        text = "Games owned: 12\n- DRAGON QUEST III HD-2D Remake: 121.5h (played)\n- Persona 5 Royal (backlog, 0.0h)"
        counts, hours_, _ = numbers_in(text, ["DRAGON QUEST III HD-2D Remake", "Persona 5 Royal"])
        assert counts == {12.0}
        assert hours_ == {121.5, 0.0}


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

    def test_a_named_owned_game_gets_a_fact_card(self, db):
        user = make_user(db)
        _library(db, user)
        ctx = build_grounding(user, db, "Do I own Elden Ring? Have I played it?")
        assert "Lookup for games named in the question:" in ctx.facts_text
        assert "- ELDEN RING — owned: yes; status: paused; played: 5.5h" in ctx.facts_text
        assert "title_lookup" in ctx.selectors_fired
        assert 5.5 in ctx.known_hours
        assert ctx.direct_answers == []

    def test_an_unknown_title_gets_a_not_found_line(self, db):
        user = make_user(db)
        _library(db, user)
        ctx = build_grounding(user, db, "Do I own Bloodborne?")
        line = "No game matching 'Bloodborne' found in your library or wishlist."
        assert line in ctx.facts_text
        assert ctx.direct_answers == [line]
        assert "title_not_found" in ctx.selectors_fired

    def test_genre_and_status_add_a_filtered_block(self, db):
        user = make_user(db)
        _library(db, user)
        ctx = build_grounding(user, db, "How many RPGs are in my backlog?")
        assert "Games matching 'rpgs' with status backlog: 1 (examples, not all):" in ctx.facts_text
        assert "- The Forgotten City (backlog, 0.0h)" in ctx.facts_text
        assert 1.0 in ctx.known_counts
        assert "The Forgotten City" in ctx.injected_names
        assert "filtered_library" in ctx.selectors_fired

    def test_genre_alone_counts_everything_owned(self, db):
        user = make_user(db)
        _library(db, user)
        ctx = build_grounding(user, db, "Which RPGs do I own?")
        assert "Games matching 'rpgs' you own: 3 (examples, not all):" in ctx.facts_text

    def test_a_pronoun_resolves_to_the_game_named_in_the_previous_turn(self, db):
        user = make_user(db)
        _library(db, user)
        history = [
            {"role": "user", "content": "What's my most played game?"},
            {"role": "assistant", "content": "Your most played game is Assassin's Creed Shadows, with 225.7 hours."},
        ]
        ctx = build_grounding(user, db, "Have I finished it?", history=history)
        assert 'Games referred to earlier in this conversation (what "it"/"that" means here):' in ctx.facts_text
        assert "- Assassin's Creed Shadows — owned: yes; status: playing; played: 225.7h" in ctx.facts_text
        assert "history_referent" in ctx.selectors_fired
        # "finished" is a status word, but the question is about one game —
        # no list of every played game to pick a wrong answer from.
        assert "filtered_library" not in ctx.selectors_fired
        assert "with status played" not in ctx.facts_text

    def test_a_pronoun_with_no_history_or_no_named_game_adds_nothing(self, db):
        user = make_user(db)
        _library(db, user)
        assert "history_referent" not in build_grounding(user, db, "Have I finished it?").selectors_fired
        history = [{"role": "assistant", "content": "I don't have that data."}]
        assert "history_referent" not in build_grounding(user, db, "Have I finished it?", history=history).selectors_fired

    def test_a_named_game_question_skips_the_status_list_too(self, db):
        user = make_user(db)
        _library(db, user)
        ctx = build_grounding(user, db, "Have I finished Elden Ring?")
        assert "title_lookup" in ctx.selectors_fired
        assert "filtered_library" not in ctx.selectors_fired

    def test_a_genre_question_about_a_named_game_keeps_the_filtered_list(self, db):
        user = make_user(db)
        _library(db, user)
        ctx = build_grounding(user, db, "Do I own other RPGs like Elden Ring?")
        assert "title_lookup" in ctx.selectors_fired
        assert "filtered_library" in ctx.selectors_fired

    def test_subscription_question_lists_owned_games_in_a_catalog(self, db):
        from models import SubscriptionCatalogEntry

        user = make_user(db)
        rows = _library(db, user)
        elden = next(ug for ug in rows if ug.game.name == "ELDEN RING")
        db.add(SubscriptionCatalogEntry(game_id=elden.game_id, source="gamepass_console", user_id=None))
        db.commit()
        ctx = build_grounding(user, db, "Which of my games are on Game Pass?")
        assert "Owned games currently in a subscription catalog: 1 (examples, not all):" in ctx.facts_text
        assert "- ELDEN RING (Xbox Game Pass (Console); paused)" in ctx.facts_text
        assert "subscription" in ctx.selectors_fired


class TestDetectGenre:
    @pytest.mark.parametrize("message,label", [
        ("How many RPGs do I have in my backlog?", "rpgs"),
        ("Which sci-fi games do I own?", "sci fi"),
        ("What turn-based strategy games are in my library?", "turn based strategy"),
        ("Any roguelikes I haven't played?", "roguelikes"),
        ("Do I have any co-op games?", "co op"),
    ])
    def test_longest_phrase_wins(self, message, label):
        assert detect_genre(message).label == label

    def test_no_genre(self):
        assert detect_genre("How many games do I own?") is None


class TestDetectStatus:
    @pytest.mark.parametrize("message,status", [
        ("What RPGs are in my backlog?", "backlog"),
        ("Which games have I finished?", "played"),
        ("What am I currently playing?", "playing"),
        ("Which games did I put on hold?", "paused"),
        ("Which games have I abandoned?", "abandoned"),
        ("Games I haven't played yet?", "backlog"),
    ])
    def test_status_phrases(self, message, status):
        assert detect_status(message) == status

    def test_bare_played_is_not_a_status_filter(self):
        assert detect_status("What have I played most?") is None


class TestDetectSubscription:
    def test_phrases(self):
        assert detect_subscription("Which of my games are on Game Pass?") is True
        assert detect_subscription("Is Elden Ring on PS Plus?") is True
        assert detect_subscription("How many games do I own?") is False


class TestDetectOwnershipQuestion:
    @pytest.mark.parametrize("message,title", [
        ("Do I own Elden Ring?", "Elden Ring"),
        ("Have I played Hades II?", "Hades II"),
        ("Is Bloodborne in my library?", "Bloodborne"),
        ("Do I own Elden Ring? Have I played it?", "Elden Ring"),
        ("do i have 'Stray'", "Stray"),
    ])
    def test_captures_the_title(self, message, title):
        assert detect_ownership_question(message) == title

    def test_not_an_ownership_question(self):
        assert detect_ownership_question("What's my most played game?") is None

    @pytest.mark.parametrize("message", [
        "How many RPGs do I have in my backlog?",
        "Do I have any co-op games?",
        "Do I own the games on Game Pass?",
    ])
    def test_a_genre_or_status_question_is_not_a_title(self, message):
        assert detect_ownership_question(message) is None


class TestResolveLibraryGames:
    def _own(self, db, user, name, **kwargs):
        game = make_game(db, steam_appid=abs(hash(name)) % 10_000_000, name=name)
        return make_user_game(db, user, game, **kwargs)

    def test_exact_name_case_insensitive(self, db):
        user = make_user(db)
        ug = self._own(db, user, "ELDEN RING", status="paused", playtime_minutes=330)
        hits = resolve_library_games("Do I own Elden Ring?", [ug], {})
        assert [h.name for h in hits] == ["ELDEN RING"]
        assert hits[0].user_game is ug and hits[0].score == 1.0

    def test_curly_apostrophe_in_the_stored_name(self, db):
        user = make_user(db)
        ug = self._own(db, user, "Assassin’s Creed Shadows")
        hits = resolve_library_games("how far am I in assassin's creed shadows", [ug], {})
        assert [h.name for h in hits] == ["Assassin’s Creed Shadows"]

    def test_edition_suffix_is_ignored(self, db):
        user = make_user(db)
        ug = self._own(db, user, "The Witcher 3: Wild Hunt - Complete Edition")
        hits = resolve_library_games("do I own the witcher 3?", [ug], {})
        assert [h.name for h in hits] == ["The Witcher 3: Wild Hunt - Complete Edition"]

    def test_series_numeral_separates_sequels(self, db):
        user = make_user(db)
        hades = self._own(db, user, "Hades")
        hades2 = self._own(db, user, "Hades II")
        assert [h.name for h in resolve_library_games("Do I own Hades II?", [hades, hades2], {})] == ["Hades II"]
        assert [h.name for h in resolve_library_games("Do I own Hades?", [hades, hades2], {})] == ["Hades"]

    def test_a_short_name_never_matches_by_accident(self, db):
        user = make_user(db)
        ug = self._own(db, user, "Go")
        assert resolve_library_games("let's go, what should I play?", [ug], {}) == []

    def test_wishlist_only_title(self, db):
        user = make_user(db)
        wanted = make_game(db, steam_appid=777, name="Elden Ring Nightreign")
        hits = resolve_library_games("Do I own Elden Ring Nightreign?", [], {wanted.id: wanted.name})
        assert len(hits) == 1
        assert hits[0].user_game is None and hits[0].on_wishlist is True

    def test_exact_owned_hit_is_not_displaced_by_a_longer_fuzzy_one(self, db):
        user = make_user(db)
        ug = self._own(db, user, "ELDEN RING")
        wanted = make_game(db, steam_appid=777, name="Elden Ring Nightreign")
        hits = resolve_library_games("Do I own Elden Ring?", [ug], {wanted.id: wanted.name})
        assert hits[0].name == "ELDEN RING" and hits[0].score == 1.0


class TestFilteredLibrary:
    def test_genre_and_status_on_json_backed_genres(self, db):
        user = make_user(db)
        rows = _library(db, user)
        out = filtered_library(rows, genre=detect_genre("rpgs"), status="backlog")
        assert [ug.game.name for ug in out] == ["The Forgotten City"]

    def test_steam_tags_count_as_genre_evidence(self, db):
        user = make_user(db)
        game = make_game(db, steam_appid=4242, name="Dead Cells", genres=["Platform"], steam_tags=["Rogue-like"])
        ug = make_user_game(db, user, game, status="playing", playtime_minutes=120)
        out = filtered_library([ug], genre=detect_genre("any roguelikes?"), status=None)
        assert [x.game.name for x in out] == ["Dead Cells"]

    def test_most_played_first(self, db):
        user = make_user(db)
        rows = _library(db, user)
        out = filtered_library(rows, genre=detect_genre("rpgs"), status=None)
        assert [ug.game.name for ug in out] == ["Assassin's Creed Shadows", "ELDEN RING", "The Forgotten City"]


class TestGameFactLinesDetail:
    def test_achievements_platforms_subscription_and_wishlist(self, db):
        user = make_user(db)
        game = make_game(db, steam_appid=1245620, name="ELDEN RING", igdb_platforms=["PC (Microsoft Windows)", "PlayStation 5"])
        ug = make_user_game(db, user, game, playtime_minutes=330, status="paused")
        ug.achievement_count = 42
        ug.achievement_unlocked = 21
        db.commit()
        line = game_fact_lines(ug, ["gamepass_pc"], on_wishlist=True)
        assert "achievements: 21 of 42 (50%)" in line
        assert "released on: PC (Microsoft Windows), PlayStation 5" in line
        assert "in subscription: PC Game Pass" in line
        assert "on wishlist: yes" in line


class TestLoadSubscriptionSources:
    def test_global_and_user_scoped_entries(self, db):
        from models import SubscriptionCatalogEntry

        user = make_user(db)
        other = make_user(db, steam_id="76561198000000123", name="Other")
        game = make_game(db, steam_appid=1, name="Shared")
        db.add(SubscriptionCatalogEntry(game_id=game.id, source="gamepass_pc", user_id=None))
        db.add(SubscriptionCatalogEntry(game_id=game.id, source="ps_plus", user_id=user.id))
        db.add(SubscriptionCatalogEntry(game_id=game.id, source="gamepass_ea_play", user_id=other.id))
        db.commit()
        assert sorted(load_subscription_sources(db, user, [game.id])[game.id]) == ["gamepass_pc", "ps_plus"]
        assert load_subscription_sources(db, user, []) == {}
