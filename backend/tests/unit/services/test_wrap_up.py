"""
Year wrap-up card builders (specs/year-wrap-up.md, Phase 1).

The builders take plain rows and return plain dicts, so every rule is tested
here without a database. The endpoint tests live in tests/integration/api.
"""
from datetime import date, datetime, timedelta

import pytest

from services import wrap_up as w
from services.wrap_up import ChangeRow, EventRow, GameRow, SnapshotRow, SourceRow

YEAR = 2026


def src(platform="steam", minutes=0, last_played=None, unlocked=None, total=None):
    return SourceRow(
        platform=platform,
        playtime_minutes=minutes,
        last_played=last_played,
        achievements_unlocked=unlocked,
        achievements_total=total,
    )


def game(gid, name="Game", sources=None, **kw):
    defaults = dict(
        steam_appid=None, igdb_cover_url=None, genres=[], steam_tags=[],
        release_year=None, status="playing", personal_rating=None,
        completed_at=None, achievement_count=0, achievement_unlocked=0, status_locked=False,
    )
    defaults.update(kw)
    return GameRow(
        game_id=gid, name=name,
        sources=sources if sources is not None else [src(last_played=datetime(YEAR, 3, 1))],
        **defaults,
    )


def cards(games, events=(), platforms=None, snapshots=(), changes=()):
    result = w.build_wrap_up(list(games), list(events), YEAR, platforms, list(snapshots), changes=list(changes))
    return {c["id"]: c for c in result["cards"]}, result


# ── platform grouping ────────────────────────────────────────────────────────

@pytest.mark.parametrize("platform,group", [
    ("steam", "steam"), ("xbox", "xbox"), ("switch", "nintendo"),
    ("playstation", "playstation"), ("ps5", "playstation"), ("ps_vita", "playstation"),
    ("unknown", None),
])
def test_platform_group(platform, group):
    assert w.platform_group(platform) == group


# ── envelope ─────────────────────────────────────────────────────────────────

def test_always_twelve_cards_in_order():
    _, result = cards([])
    assert [c["id"] for c in result["cards"]] == [
        "total_hours", "games_played", "top_game", "top_ten", "comebacks", "taste",
        "completion", "calendar", "rhythm", "new_vs_classic", "ratings", "player_type",
    ]
    assert result["year"] == YEAR


def test_empty_year_reports_no_activity_and_no_data_everywhere():
    by_id, result = cards([])
    assert result["has_activity"] is False
    assert {c["status"] for c in by_id.values()} <= {"no_data", "needs_data"}
    assert by_id["games_played"]["data"]["count"] == 0


def test_every_card_has_status_and_note():
    by_id, _ = cards([game(1)])
    for card in by_id.values():
        assert card["status"] in {"available", "partial", "no_data", "needs_data"}
        assert card["note"]


# ── who counts as played in the year ─────────────────────────────────────────

def test_game_without_dated_evidence_in_the_year_is_not_played():
    old = game(1, sources=[src(minutes=6000, last_played=datetime(YEAR - 1, 12, 31))])
    by_id, _ = cards([old])
    assert by_id["games_played"]["data"]["count"] == 0


def test_unlock_event_in_year_counts_even_without_last_played():
    g = game(1, sources=[src(minutes=60)])
    ev = EventRow(game_id=1, platform="steam", when=datetime(YEAR, 5, 5), trophy_type=None)
    by_id, _ = cards([g], [ev])
    assert by_id["games_played"]["data"]["count"] == 1


def test_game_on_two_platforms_counts_once():
    g = game(1, sources=[src("steam", 60, datetime(YEAR, 2, 2)), src("xbox", 30, datetime(YEAR, 2, 3))])
    by_id, _ = cards([g])
    data = by_id["games_played"]["data"]
    assert data["count"] == 1
    assert data["by_platform"] == {"steam": 1, "xbox": 1}
    assert data["multi_platform"] == 1


def test_platform_filter_drops_other_platforms():
    steam = game(1, "A", [src("steam", 60, datetime(YEAR, 2, 2))])
    xbox = game(2, "B", [src("xbox", 60, datetime(YEAR, 2, 2))])
    by_id, result = cards([steam, xbox], platforms=["xbox"])
    assert by_id["games_played"]["data"]["count"] == 1
    assert result["platforms"] == ["xbox"]


def test_unknown_source_platform_is_ignored():
    g = game(1, sources=[src("mystery", 60, datetime(YEAR, 2, 2))])
    by_id, _ = cards([g])
    assert by_id["games_played"]["data"]["count"] == 0


# ── nintendo hours ───────────────────────────────────────────────────────────

def test_nintendo_counts_games_and_reports_hours_only_when_present():
    with_hours = game(1, "A", [src("switch", 120, datetime(YEAR, 4, 1))])
    no_hours = game(2, "B", [src("switch", None, datetime(YEAR, 4, 2))])
    by_id, _ = cards([with_hours, no_hours])
    data = by_id["games_played"]["data"]
    assert data["by_platform"]["nintendo"] == 2
    assert data["nintendo_games_with_hours"] == 1


# ── total hours ──────────────────────────────────────────────────────────────

def test_total_hours_needs_snapshots_and_never_fakes_year_hours():
    by_id, _ = cards([game(1, sources=[src(minutes=600, last_played=datetime(YEAR, 1, 2))])])
    card = by_id["total_hours"]
    assert card["status"] == "needs_data"
    assert card["data"]["hours"] is None
    assert card["data"]["lifetime_hours"] == 10.0


# ── top game / top ten ───────────────────────────────────────────────────────

def test_top_game_is_most_lifetime_minutes_with_share_and_achievements():
    a = game(1, "Small", [src(minutes=60, last_played=datetime(YEAR, 1, 1))])
    b = game(2, "Big", [src(minutes=180, last_played=datetime(YEAR, 1, 1), unlocked=4, total=10)])
    by_id, _ = cards([a, b])
    card = by_id["top_game"]
    assert card["status"] == "partial"
    assert card["data"]["name"] == "Big"
    assert card["data"]["lifetime_hours"] == 3.0
    assert card["data"]["share_of_hours"] == 0.75
    assert card["data"]["achievements"] == {"unlocked": 4, "total": 10}


def test_top_game_has_no_achievements_when_game_has_none():
    by_id, _ = cards([game(1, sources=[src(minutes=60, last_played=datetime(YEAR, 1, 1))])])
    assert by_id["top_game"]["data"]["achievements"] is None


def test_top_game_is_no_data_when_nothing_reports_hours():
    g = game(1, sources=[src("switch", None, datetime(YEAR, 1, 1))])
    by_id, _ = cards([g])
    assert by_id["top_game"]["status"] == "no_data"


def test_top_ten_is_capped_sorted_and_skips_unreported_hours():
    games = [game(i, f"G{i}", [src(minutes=i * 60, last_played=datetime(YEAR, 1, 1))]) for i in range(1, 13)]
    games.append(game(99, "Zero", [src("switch", None, datetime(YEAR, 1, 1))]))
    by_id, _ = cards(games)
    entries = by_id["top_ten"]["data"]["entries"]
    assert len(entries) == 10
    assert entries[0]["name"] == "G12"
    assert [e["lifetime_hours"] for e in entries] == sorted((e["lifetime_hours"] for e in entries), reverse=True)
    assert all(e["name"] != "Zero" for e in entries)


def test_top_ten_shows_fewer_when_fewer_played():
    by_id, _ = cards([game(1, sources=[src(minutes=60, last_played=datetime(YEAR, 1, 1))])])
    assert len(by_id["top_ten"]["data"]["entries"]) == 1


# ── comebacks ────────────────────────────────────────────────────────────────

def comeback_events(gid):
    return [
        EventRow(gid, "steam", datetime(YEAR - 4, 6, 1), None),
        EventRow(gid, "steam", datetime(YEAR - 3, 6, 1), None),
        EventRow(gid, "steam", datetime(YEAR, 2, 1), None),
    ]


def test_comeback_needs_a_full_year_away_between_unlocks():
    games = [game(1, "Old favourite"), game(2, "Other")]
    by_id, _ = cards(games, comeback_events(1) + comeback_events(2))
    entries = by_id["comebacks"]["data"]["entries"]
    assert sorted(e["name"] for e in entries) == ["Old favourite", "Other"]
    assert entries[0]["first_year"] == YEAR - 4
    assert entries[0]["last_year_before"] == YEAR - 3


def test_one_comeback_is_not_enough_to_show_the_card():
    by_id, _ = cards([game(1, "Old favourite")], comeback_events(1))
    card = by_id["comebacks"]
    assert card["status"] == "no_data"
    assert "2 games" in card["note"] and "1 so far" in card["note"]


def test_no_comeback_when_played_last_year_too():
    g = game(1)
    events = [EventRow(1, "steam", datetime(YEAR - 2, 6, 1), None),
              EventRow(1, "steam", datetime(YEAR - 1, 6, 1), None)]
    by_id, _ = cards([g], events)
    assert by_id["comebacks"]["status"] == "no_data"


def test_no_comeback_without_any_earlier_dated_activity():
    by_id, _ = cards([game(1)])
    assert by_id["comebacks"]["status"] == "no_data"


# ── taste ────────────────────────────────────────────────────────────────────

def eight_games(**kw):
    return [game(i, f"G{i}", **kw) for i in range(1, 9)]


def test_taste_sizes_words_by_how_many_games_carry_them():
    games = eight_games(genres=["RPG"], steam_tags=["rpg", "Open World"])
    games[0] = game(1, "G1", genres=["RPG", "Action"], steam_tags=["rpg"],
                    sources=[src(minutes=6000, last_played=datetime(YEAR, 1, 1))])
    by_id, _ = cards(games)
    words = {x["word"]: x["weight"] for x in by_id["taste"]["data"]["words"]}
    # A game counts once per word, and hours do not change the size.
    assert words["RPG"] == 8
    assert words["Action"] == 1
    assert words["Open World"] == 7
    assert by_id["taste"]["status"] == "partial"


def test_taste_is_not_shown_below_eight_games_with_words():
    by_id, _ = cards(eight_games(genres=["RPG"])[:7])
    card = by_id["taste"]
    assert card["status"] == "no_data"
    assert "8 games with genres or tags" in card["note"] and "7 so far" in card["note"]


def test_taste_coverage_counts_games_with_words():
    games = eight_games(genres=["RPG"]) + [game(9, "Bare"), game(10, "Bare2")]
    card = cards(games)[0]["taste"]
    assert card["coverage"] == {"unit": "games", "covered": 8, "total": 10,
                                "text": "8 of 10 games have genres or tags"}


def test_taste_is_no_data_without_genres():
    by_id, _ = cards([game(1)])
    assert by_id["taste"]["status"] == "no_data"


# ── completion ───────────────────────────────────────────────────────────────

def test_completion_lists_platinum_steam_and_xbox():
    plat = game(1, "Plat", [src("playstation", 60, datetime(YEAR, 1, 1))])
    steam = game(2, "SteamDone", [src("steam", 60, datetime(YEAR, 1, 1), 10, 10)], completed_at=datetime(YEAR, 6, 1))
    xbox = game(3, "XboxDone", [src("xbox", 60, datetime(YEAR, 1, 1), 5, 5)], completed_at=datetime(YEAR, 7, 1))
    not_this_year = game(4, "Old", [src("steam", 60, datetime(YEAR, 1, 1), 5, 5)], completed_at=datetime(YEAR - 1, 7, 1))
    events = [EventRow(1, "playstation", datetime(YEAR, 3, 3), "platinum"),
              EventRow(1, "playstation", datetime(YEAR, 3, 2), "gold")]
    by_id, _ = cards([plat, steam, xbox, not_this_year], events)
    card = by_id["completion"]
    data = card["data"]
    assert card["status"] == "partial"
    assert [e["name"] for e in data["platinum"]] == ["Plat"]
    assert [e["name"] for e in data["steam_100"]] == ["SteamDone"]
    assert [e["name"] for e in data["xbox_100"]] == ["XboxDone"]
    assert "mythic" not in data
    assert "Mythic" not in card["note"]
    assert data["total_games"] == 3


def test_completion_is_no_data_when_nothing_finished():
    by_id, _ = cards([game(1)])
    assert by_id["completion"]["status"] == "no_data"
    assert "mythic" not in by_id["completion"]["data"]


def test_completion_totals_are_named_as_lifetime_counts():
    g = game(1, sources=[src("steam", 60, datetime(YEAR, 1, 1), 12, 20)])
    data = cards([g])[0]["completion"]["data"]
    assert data["lifetime_unlocked"] == 12
    assert data["lifetime_possible"] == 20
    assert "unlocked" not in data and "possible" not in data


# ── calendar and rhythm ──────────────────────────────────────────────────────

def january_game():
    """A game whose own last-played day falls on the first evidence day, so it adds no extra day."""
    return game(1, sources=[src(minutes=60, last_played=datetime(YEAR, 1, 5))])


def evidence_days(n, start=date(YEAR, 1, 5), step=1):
    return [EventRow(1, "steam", datetime.combine(start + timedelta(days=i * step), datetime.min.time()), None)
            for i in range(n)]


def test_calendar_marks_dated_days_and_finds_longest_streak():
    g = game(1, sources=[src(minutes=60, last_played=datetime(YEAR, 3, 10))])
    events = evidence_days(12) + evidence_days(8, start=date(YEAR, 3, 1), step=2)
    events.append(EventRow(1, "steam", datetime(YEAR, 1, 5), None))
    by_id, _ = cards([g], events)
    data = by_id["calendar"]["data"]
    assert by_id["calendar"]["status"] == "partial"
    assert data["days"]["2026-01-05"] == 2
    assert data["longest_streak"] == 12
    assert data["streak_end"] == "2026-01-16"
    assert by_id["calendar"]["coverage"] == {"unit": "days", "count": 21, "text": "21 days with a sign of play"}


def test_calendar_needs_twenty_evidence_days_over_six_weeks():
    g = january_game()
    few, _ = cards([g], evidence_days(18))
    assert few["calendar"]["status"] == "no_data"
    assert "20 days" in few["calendar"]["note"]
    # 25 days, but all inside three weeks.
    short, _ = cards([g], evidence_days(25))
    assert short["calendar"]["status"] == "no_data"
    assert "6 weeks" in short["calendar"]["note"]
    enough, _ = cards([g], evidence_days(22, step=2))
    assert enough["calendar"]["status"] == "partial"


def test_calendar_floor_is_exactly_twenty_days_and_a_forty_two_day_span():
    g = january_game()
    assert cards([g], evidence_days(19, step=3))[0]["calendar"]["status"] == "no_data"
    # 20 days spaced 3 apart span 58 days.
    assert cards([g], evidence_days(20, step=3))[0]["calendar"]["status"] == "partial"
    # 21 days, the last on day 41 of the span (a span of 41 days), is one day short; 42 days passes.
    assert cards([g], evidence_days(21, step=2)[:-1] + [evidence_days(1, start=date(YEAR, 2, 14))[0]])[0][
        "calendar"]["status"] == "no_data"
    assert cards([g], evidence_days(21, step=2)[:-1] + [evidence_days(1, start=date(YEAR, 2, 15))[0]])[0][
        "calendar"]["status"] == "partial"


def test_calendar_ignores_days_outside_the_year():
    g = game(1, sources=[src(minutes=60, last_played=datetime(YEAR, 3, 10))])
    events = evidence_days(22, step=2) + [EventRow(1, "steam", datetime(YEAR - 1, 12, 31), None)]
    by_id, _ = cards([g], events)
    assert by_id["calendar"]["data"]["play_days"] == 23


def test_rhythm_needs_thirty_evidence_days():
    by_id, _ = cards([january_game()], evidence_days(29))
    assert by_id["rhythm"]["status"] == "no_data"
    assert "30 days" in by_id["rhythm"]["note"]


def test_rhythm_floor_is_exactly_thirty_days():
    assert cards([january_game()], evidence_days(29))[0]["rhythm"]["status"] == "no_data"
    assert cards([january_game()], evidence_days(30))[0]["rhythm"]["status"] == "partial"


def test_complete_status_is_exact_and_never_complete_for_no_games():
    assert w._complete_status(9, 10) == "available"
    assert w._complete_status(89, 100) == "partial"
    assert w._complete_status(0, 0) == "partial"


def test_games_played_is_never_marked_complete():
    by_id, _ = cards([game(1)])
    assert by_id["games_played"]["status"] == "partial"
    assert "not counted" in by_id["games_played"]["note"]


def test_rhythm_counts_days_per_weekday_and_weekend_share():
    # 2026-01-05 is a Monday; 30 days give two of each weekday except two with three.
    by_id, _ = cards([january_game()], evidence_days(35))
    data = by_id["rhythm"]["data"]
    assert data["weekday_days"] == [5] * 7
    assert data["weekend_share"] == 0.29
    assert by_id["rhythm"]["status"] == "partial"
    assert "time of day" not in by_id["rhythm"]["note"].lower()


def rhythm_for(weekday_counts):
    """Rhythm data for a year with the given number of evidence days on each weekday (Monday first)."""
    from datetime import timedelta
    events, day = [], date(YEAR, 1, 5)  # a Monday
    for weekday, n in enumerate(weekday_counts):
        first = day + timedelta(days=weekday)
        events += [EventRow(1, "steam", datetime.combine(first + timedelta(weeks=k), datetime.min.time()), None)
                   for k in range(n)]
    return cards([january_game()], events)[0]["rhythm"]["data"]


def test_best_weekday_is_none_when_two_days_tie():
    assert rhythm_for([10, 10, 2, 2, 2, 2, 2])["best_weekday"] is None


def test_best_weekday_is_none_when_no_day_stands_out():
    assert rhythm_for([5, 5, 5, 5, 6, 5, 5])["best_weekday"] is None


def test_best_weekday_is_named_when_one_day_clearly_leads():
    assert rhythm_for([4, 4, 4, 16, 4, 4, 4])["best_weekday"] == 3


# ── new vs classic ───────────────────────────────────────────────────────────

def test_new_vs_classic_counts_release_years():
    games = [
        game(1, release_year=YEAR), game(2, release_year=YEAR - 1),
        game(3, release_year=2001), game(4, release_year=1999), game(5, release_year=2005),
        game(6, release_year=None),
    ]
    by_id, _ = cards(games)
    data = by_id["new_vs_classic"]["data"]
    assert data["new_count"] == 1
    assert data["classic_count"] == 4
    assert data["unknown_count"] == 1
    labels = {b["label"]: b["count"] for b in data["buckets"]}
    assert labels[str(YEAR)] == 1 and labels["Earlier"] == 3


def test_new_vs_classic_needs_five_games_with_a_release_year():
    by_id, _ = cards([game(i, release_year=2001) for i in range(1, 5)] + [game(9, release_year=None)])
    card = by_id["new_vs_classic"]
    assert card["status"] == "no_data"
    assert "5 games with a release year" in card["note"] and "4 so far" in card["note"]


def test_new_vs_classic_badge_counts_games_with_a_release_year():
    games = [game(i, release_year=2001) for i in range(1, 7)] + [game(9, release_year=None)]
    card = cards(games)[0]["new_vs_classic"]
    assert card["status"] == "partial"
    assert card["coverage"]["text"] == "6 of 7 games have a release year"
    assert "1 game has no release year" in card["note"]


def test_complete_needs_at_least_ninety_percent_coverage():
    ninety = [game(i, release_year=2001) for i in range(1, 10)] + [game(10, release_year=None)]
    assert cards(ninety)[0]["new_vs_classic"]["status"] == "available"
    below = [game(i, release_year=2001) for i in range(1, 9)] + [game(9), game(10)]
    assert cards(below)[0]["new_vs_classic"]["status"] == "partial"


# ── ratings ──────────────────────────────────────────────────────────────────

def test_ratings_need_three_rated_games():
    by_id, _ = cards([game(1, "A", personal_rating=7), game(2, "B", personal_rating=8), game(3, "C")])
    card = by_id["ratings"]
    assert card["status"] == "no_data"
    assert "3 rated games" in card["note"] and "2 so far" in card["note"]


def test_ratings_badge_says_how_many_games_are_rated():
    games = [game(i, f"G{i}", personal_rating=6 + i % 4) for i in range(1, 4)] + [game(4, "D"), game(5, "E")]
    card = cards(games)[0]["ratings"]
    assert card["status"] == "partial"
    assert card["coverage"]["text"] == "3 of 5 games rated"


def test_ratings_complete_only_when_nearly_every_game_is_rated():
    games = [game(i, f"G{i}", personal_rating=6 + i % 4) for i in range(1, 6)]
    assert cards(games)[0]["ratings"]["status"] == "available"


def test_ratings_histogram_average_and_top():
    games = [game(1, "A", personal_rating=9), game(2, "B", personal_rating=7),
             game(3, "C", personal_rating=8), game(4, "D")]
    by_id, _ = cards(games)
    data = by_id["ratings"]["data"]
    assert data["rated_count"] == 3
    assert data["average"] == 8.0
    assert data["histogram"][8] == 1 and data["histogram"][6] == 1 and len(data["histogram"]) == 10
    assert data["top"][0]["name"] == "A"


def test_ratings_no_data_when_none_rated():
    by_id, _ = cards([game(1)])
    assert by_id["ratings"]["status"] == "no_data"


# ── player type ──────────────────────────────────────────────────────────────

def type_keys(by_id):
    data = by_id["player_type"]["data"]
    return [t["key"] for t in [data["type"], *data["also"]]]


def test_fallback_does_not_claim_a_measurement():
    by_id, _ = cards([game(1)])
    fallback = by_id["player_type"]["data"]["type"]
    assert fallback["key"] == "no_clear_type"
    assert fallback["name"] == "No clear type yet"
    assert "steady" not in fallback["description"].lower()


def test_locked_types_are_not_listed_on_the_card():
    by_id, _ = cards([game(1)])
    assert "needs_data" not in by_id["player_type"]["data"]


def test_completionist_wins_with_three_hundred_percent_games():
    games = [game(i, f"G{i}", [src("steam", 60, datetime(YEAR, 1, 1), 5, 5)], completed_at=datetime(YEAR, 2, 1))
             for i in range(1, 4)]
    by_id, _ = cards(games)
    t = by_id["player_type"]["data"]
    assert t["type"]["key"] == "completionist"
    assert "3" in t["type"]["why"]


def test_explorer_is_decided_by_game_count_not_hours():
    games = [game(i, f"G{i}", [src(minutes=60, last_played=datetime(YEAR, 1, 1))]) for i in range(1, 15)]
    assert "explorer" not in type_keys(cards(games)[0])
    games.append(game(15, "G15", [src(minutes=60000, last_played=datetime(YEAR, 1, 1))]))
    by_id, _ = cards(games)
    assert "explorer" in type_keys(by_id)
    why = next(t["why"] for t in [by_id["player_type"]["data"]["type"], *by_id["player_type"]["data"]["also"]]
               if t["key"] == "explorer")
    assert "15 games" in why and "hours" not in why


def test_trend_chaser_counts_games_released_this_year():
    def games(new, old):
        return ([game(i, f"N{i}", release_year=YEAR) for i in range(new)]
                + [game(100 + i, f"O{i}", release_year=2010) for i in range(old)])
    assert "trend_chaser" in type_keys(cards(games(4, 6))[0])      # 4 of 10 is 40%
    assert "trend_chaser" not in type_keys(cards(games(3, 7))[0])  # 3 of 10 is 30%
    assert "trend_chaser" not in type_keys(cards(games(2, 2))[0])  # under five games with a release year


def test_deep_diver_needs_the_years_hours_not_lifetime_hours():
    games = [game(i, f"G{i}", [src(minutes=6000 if i == 1 else 60, last_played=datetime(YEAR, 1, 1))])
             for i in range(1, 6)]
    assert "deep_diver" not in type_keys(cards(games)[0])
    snaps = year_snaps({i: (3000 if i == 1 else 60) for i in range(1, 6)})
    by_id, _ = cards(games, snapshots=snaps)
    assert by_id["player_type"]["data"]["type"]["key"] == "deep_diver"
    assert "hours counted this year" in by_id["player_type"]["data"]["type"]["why"]


def test_status_based_types_say_the_status_was_set_by_hand():
    games = [game(i, f"G{i}", status="played", status_locked=True) for i in range(1, 7)]
    t = next(t for t in [cards(games)[0]["player_type"]["data"]["type"]] if t["key"] == "finisher")
    assert "marked" in t["why"]
    dropped = [game(i, f"D{i}", status="abandoned", status_locked=True) for i in range(1, 6)]
    by_id, _ = cards(dropped)
    why = next(t["why"] for t in [by_id["player_type"]["data"]["type"], *by_id["player_type"]["data"]["also"]]
               if t["key"] == "sampler")
    assert "marked" in why


def weekly_days(weeks, per_week, weekend=False):
    """Evidence days: ``per_week`` days in each of ``weeks`` weeks, starting Monday 2026-01-05 (or Saturday)."""
    start = date(YEAR, 1, 10) if weekend else date(YEAR, 1, 5)
    out = []
    for w_ in range(weeks):
        for d in range(per_week):
            out.append(EventRow(1, "steam", datetime.combine(start + timedelta(weeks=w_, days=d), datetime.min.time()), None))
    return out


def test_regular_needs_evidence_in_twenty_weeks_and_thirty_days():
    g = january_game()
    assert "regular" in type_keys(cards([g], weekly_days(20, 2))[0])
    assert "regular" not in type_keys(cards([g], weekly_days(19, 2))[0])      # 19 weeks
    assert "regular" not in type_keys(cards([g], weekly_days(20, 1))[0])      # 20 days, under the floor


def test_weekend_warrior_needs_thirty_days_and_a_weekend_share_of_55_percent():
    g = january_game()
    assert "weekend_warrior" in type_keys(cards([g], weekly_days(16, 2, weekend=True))[0])   # 32 days, all weekend
    assert "weekend_warrior" not in type_keys(cards([g], weekly_days(14, 2, weekend=True))[0])  # 28 days
    assert "weekend_warrior" not in type_keys(cards([g], weekly_days(35, 1))[0])             # Mondays only


# ── review fixes ─────────────────────────────────────────────────────────────

def test_old_hundred_percent_with_a_new_completion_date_is_not_this_years():
    g = game(1, "Old", [src("steam", 60, datetime(YEAR, 1, 1), 5, 5)], completed_at=datetime(YEAR, 6, 1))
    events = [EventRow(1, "steam", datetime(2020, 3, 3), None)]
    by_id, _ = cards([g], events)
    assert by_id["completion"]["data"]["steam_100"] == []


def test_hundred_percent_is_dated_by_its_last_unlock():
    g = game(1, "New", [src("steam", 60, datetime(YEAR, 1, 1), 5, 5)], completed_at=datetime(YEAR - 1, 6, 1))
    events = [EventRow(1, "steam", datetime(YEAR - 1, 3, 3), None), EventRow(1, "steam", datetime(YEAR, 2, 2), None)]
    by_id, _ = cards([g], events)
    assert [e["name"] for e in by_id["completion"]["data"]["steam_100"]] == ["New"]


def test_achievement_totals_follow_the_platform_filter():
    g = game(1, "Both", [src("steam", 60, datetime(YEAR, 1, 1), 5, 10), src("xbox", 60, datetime(YEAR, 1, 1), 1, 10)])
    by_id, _ = cards([g], platforms=["xbox"])
    assert (by_id["completion"]["data"]["lifetime_unlocked"], by_id["completion"]["data"]["lifetime_possible"]) == (1, 10)
    assert by_id["top_game"]["data"]["achievements"] == {"unlocked": 1, "total": 10}


def test_game_completed_this_year_counts_as_played_without_other_dates():
    g = game(1, "Quiet", [src("steam", 60, datetime(YEAR - 1, 5, 5), 5, 5)], completed_at=datetime(YEAR, 4, 4))
    by_id, _ = cards([g])
    assert by_id["games_played"]["data"]["count"] == 1
    assert [e["name"] for e in by_id["completion"]["data"]["steam_100"]] == ["Quiet"]


def test_empty_platform_list_means_all_platforms():
    _, result = cards([], platforms=[])
    assert result["platforms"] == list(w.GROUPS)


def test_year_boundaries_and_a_streak_across_a_month_end():
    g = game(1, sources=[src(minutes=60, last_played=datetime(YEAR, 1, 1, 0, 0))])
    events = [EventRow(1, "steam", datetime(YEAR - 1, 12, 31, 23, 59), None)] + [
        EventRow(1, "steam", datetime(YEAR, 3, d), None) for d in (30, 31)
    ] + [EventRow(1, "steam", datetime(YEAR, 4, 1), None)]
    events += evidence_days(18, start=date(YEAR, 1, 10), step=3)  # enough dated days to show the calendar
    by_id, _ = cards([g], events)
    data = by_id["calendar"]["data"]
    assert "2026-01-01" in data["days"] and f"{YEAR - 1}-12-31" not in data["days"]
    assert data["longest_streak"] == 3 and data["streak_end"] == "2026-04-01"


# ── snapshot hours and Switch play days ──────────────────────────────────────

def snap(gid, week, minutes, platform="steam"):
    return SnapshotRow(game_id=gid, platform=platform, week_start=week, playtime_minutes=minutes)


def test_year_hours_are_the_growth_between_snapshots_and_never_the_lifetime_total():
    snaps = [snap(1, date(YEAR - 1, 12, 28), 600), snap(1, date(YEAR, 1, 5), 660), snap(1, date(YEAR, 2, 2), 780)]
    by_id, _ = cards([game(1)], snapshots=snaps)
    card = by_id["total_hours"]
    assert card["status"] == "partial"
    assert card["data"]["hours"] == 3.0
    assert card["data"]["by_month"][0] == 1.0 and card["data"]["by_month"][1] == 2.0
    assert card["data"]["tracked_since"] == f"{YEAR - 1}-12-28"


def test_a_single_snapshot_is_a_baseline_and_hours_stay_uncounted():
    by_id, _ = cards([game(1)], snapshots=[snap(1, date(YEAR, 3, 2), 5000)])
    assert by_id["total_hours"]["status"] == "needs_data"
    assert by_id["total_hours"]["data"]["hours"] is None


def test_a_year_with_no_pair_of_snapshots_is_not_a_counted_zero():
    snaps = [snap(1, date(YEAR, 3, 2), 100), snap(1, date(YEAR, 3, 9), 200)]
    result = w.build_wrap_up([game(1)], [], YEAR - 1, None, snaps)
    assert {c["id"]: c for c in result["cards"]}["total_hours"]["status"] == "needs_data"


def test_months_without_a_pair_are_unknown_not_zero():
    snaps = [snap(1, date(YEAR, 1, 5), 60), snap(1, date(YEAR, 3, 2), 60),
             snap(1, date(YEAR, 3, 9), 120), snap(1, date(YEAR, 3, 16), 120)]
    data = cards([game(1)], snapshots=snaps)[0]["total_hours"]["data"]
    assert data["by_month"][2] == 1.0
    assert data["by_month"][0] is None and data["by_month"][3] is None


def test_a_dip_then_rebound_counts_nothing_extra():
    snaps = [snap(1, date(YEAR, 1, 5), 600), snap(1, date(YEAR, 1, 12), 500), snap(1, date(YEAR, 1, 19), 600)]
    assert cards([game(1)], snapshots=snaps)[0]["total_hours"]["data"]["hours"] == 0.0


def test_a_game_first_seen_later_counts_from_its_second_snapshot():
    snaps = [snap(1, date(YEAR, 1, 5), 0), snap(1, date(YEAR, 1, 12), 60),
             snap(2, date(YEAR, 6, 1), 1200), snap(2, date(YEAR, 6, 8), 1260)]
    data = cards([game(1), game(2)], snapshots=snaps)[0]["total_hours"]["data"]
    assert data["hours"] == 2.0
    assert "second snapshot" in cards([game(1)], snapshots=snaps)[0]["total_hours"]["note"]


def test_two_platforms_of_one_game_add_up():
    snaps = [snap(1, date(YEAR, 1, 5), 0), snap(1, date(YEAR, 1, 12), 60),
             snap(1, date(YEAR, 1, 5), 0, "xbox"), snap(1, date(YEAR, 1, 12), 120, "xbox")]
    assert cards([game(1)], snapshots=snaps)[0]["total_hours"]["data"]["hours"] == 3.0


def test_unknown_minutes_and_a_shrinking_total_add_nothing_and_filter_applies():
    snaps = [snap(1, date(YEAR, 1, 5), 600), snap(1, date(YEAR, 1, 12), None), snap(1, date(YEAR, 1, 19), 500),
             snap(2, date(YEAR, 1, 5), 0, "xbox"), snap(2, date(YEAR, 1, 12), 120, "xbox")]
    by_id, _ = cards([game(1)], snapshots=snaps, platforms=["steam"])
    assert by_id["total_hours"]["status"] == "needs_data"
    by_id, _ = cards([game(1)], snapshots=snaps, platforms=["xbox"])
    assert by_id["total_hours"]["data"]["hours"] == 2.0


def test_without_snapshots_hours_still_need_new_data():
    by_id, _ = cards([game(1)])
    assert by_id["total_hours"]["status"] == "needs_data"


def test_switch_play_days_feed_the_calendar_and_count_as_played():
    g = game(1, "Zelda", [src("switch", None, None)])
    events = [EventRow(1, "switch", datetime(YEAR, 5, 1) + timedelta(days=2 * i), None) for i in range(22)]
    by_id, _ = cards([g], events)
    assert by_id["games_played"]["data"]["count"] == 1
    assert by_id["calendar"]["data"]["play_days"] == 22
    assert by_id["calendar"]["data"]["longest_streak"] == 1
    off, _ = cards([g], events, platforms=["steam"])
    assert off["games_played"]["data"]["count"] == 0


# ── hours for a year only when tracking covers it ────────────────────────────

def test_a_year_tracked_only_from_late_december_has_no_hours_headline():
    snaps = [snap(1, date(YEAR, 12, 21), 600), snap(1, date(YEAR, 12, 28), 660)]
    card = cards([game(1, sources=[src(minutes=660, last_played=datetime(YEAR, 12, 29))])], snapshots=snaps)[0]["total_hours"]
    assert card["status"] == "needs_data"
    assert card["data"]["hours"] is None
    assert card["data"]["tracked_since"] == f"{YEAR}-12-21"
    assert card["data"]["lifetime_hours"] == 11.0
    assert f"the week of {YEAR}-12-21" in card["note"]
    assert "began on" not in card["note"]


def test_a_year_tracked_from_its_first_week_keeps_the_hours_headline():
    snaps = [snap(1, date(YEAR, 1, 5), 600), snap(1, date(YEAR, 1, 12), 660)]
    assert cards([game(1)], snapshots=snaps)[0]["total_hours"]["data"]["hours"] == 1.0


def test_a_platform_tracked_later_than_the_year_start_withholds_the_headline():
    snaps = [snap(1, date(YEAR, 1, 5), 0), snap(1, date(YEAR, 1, 12), 60),
             snap(2, date(YEAR, 6, 1), 0, "xbox"), snap(2, date(YEAR, 6, 8), 60, "xbox")]
    assert cards([game(1), game(2)], snapshots=snaps)[0]["total_hours"]["data"]["hours"] is None


def test_the_hours_headline_is_labelled_at_least():
    snaps = [snap(1, date(YEAR, 1, 5), 600), snap(1, date(YEAR, 1, 12), 660)]
    assert cards([game(1)], snapshots=snaps)[0]["total_hours"]["data"]["at_least"] is True


# ── top game and top ten: all-time label now, year hours once tracked ────────

def test_top_cards_say_their_hours_are_all_time_without_year_tracking():
    a = game(1, "Small", [src(minutes=60, last_played=datetime(YEAR, 1, 1))])
    b = game(2, "Big", [src(minutes=180, last_played=datetime(YEAR, 1, 1))])
    by_id, _ = cards([a, b])
    top = by_id["top_game"]
    assert top["data"]["hours_basis"] == "all_time" and top["data"]["hours"] == 3.0
    assert "all-time" in top["note"].lower()
    ten = by_id["top_ten"]["data"]["entries"]
    assert {e["hours_basis"] for e in ten} == {"all_time"}
    assert "all-time" in by_id["top_ten"]["note"].lower()


def test_top_cards_rank_by_year_hours_once_the_year_is_tracked():
    # Game 1 has the bigger lifetime total; game 2 grew more inside the year.
    a = game(1, "Old giant", [src(minutes=9000, last_played=datetime(YEAR, 2, 1))])
    b = game(2, "Year favourite", [src(minutes=600, last_played=datetime(YEAR, 2, 1))])
    snaps = [snap(1, date(YEAR, 1, 5), 8940), snap(1, date(YEAR, 3, 2), 9000),
             snap(2, date(YEAR, 1, 5), 0), snap(2, date(YEAR, 3, 2), 600)]
    by_id, _ = cards([a, b], snapshots=snaps)
    top = by_id["top_game"]["data"]
    assert top["name"] == "Year favourite"
    assert top["hours_basis"] == "year" and top["hours"] == 10.0
    assert top["lifetime_hours"] == 10.0
    assert [e["name"] for e in by_id["top_ten"]["data"]["entries"]] == ["Year favourite", "Old giant"]
    assert by_id["top_ten"]["data"]["entries"][1]["hours"] == 1.0
    assert "all-time" not in by_id["top_game"]["note"].lower()
    assert top["share_of_hours"] == round(10 / 11, 2)


def test_year_ranked_cards_drop_games_with_no_counted_hours():
    a = game(1, "Quiet", [src(minutes=9000, last_played=datetime(YEAR, 2, 1))])
    snaps = [snap(1, date(YEAR, 1, 5), 9000), snap(1, date(YEAR, 3, 2), 9000)]
    by_id, _ = cards([a], snapshots=snaps)
    assert by_id["top_game"]["status"] == "no_data"
    assert by_id["top_ten"]["status"] == "no_data"


def test_a_first_week_on_the_5th_covers_the_year_and_one_on_the_12th_does_not():
    covered = [snap(1, date(YEAR, 1, 5), 600), snap(1, date(YEAR, 1, 12), 660)]
    assert cards([game(1)], snapshots=covered)[0]["total_hours"]["data"]["hours"] == 1.0
    late = [snap(1, date(YEAR, 1, 12), 600), snap(1, date(YEAR, 1, 19), 660)]
    assert cards([game(1)], snapshots=late)[0]["total_hours"]["data"]["hours"] is None


def test_a_platform_with_played_games_but_no_snapshots_withholds_the_headline_and_year_ranking():
    steam = game(1, "Tracked", [src("steam", 600, datetime(YEAR, 2, 1))])
    xbox = game(2, "Untracked", [src("xbox", 9000, datetime(YEAR, 2, 1))])
    snaps = [snap(1, date(YEAR, 1, 5), 540), snap(1, date(YEAR, 3, 2), 600)]
    by_id, _ = cards([steam, xbox], snapshots=snaps)
    assert by_id["total_hours"]["data"]["hours"] is None
    assert by_id["top_game"]["data"]["hours_basis"] == "all_time"
    assert by_id["top_game"]["data"]["name"] == "Untracked"


def test_switch_without_minutes_does_not_block_coverage():
    steam = game(1, "Tracked", [src("steam", 600, datetime(YEAR, 2, 1))])
    zelda = game(2, "Zelda", [src("switch", None, datetime(YEAR, 2, 1))])
    snaps = [snap(1, date(YEAR, 1, 5), 540), snap(1, date(YEAR, 3, 2), 600)]
    assert cards([steam, zelda], snapshots=snaps)[0]["total_hours"]["data"]["hours"] == 1.0


def test_covered_year_without_a_pair_says_no_game_has_two_checks_yet():
    card = cards([game(1)], snapshots=[snap(1, date(YEAR, 1, 5), 600)])[0]["total_hours"]
    assert card["status"] == "needs_data"
    assert "two weekly checks" in card["note"]
    assert "since the week of" not in card["note"]


def test_near_ties_in_year_hours_are_ordered_by_minutes_not_rounded_hours():
    a = game(1, "A first by name", [src(minutes=600, last_played=datetime(YEAR, 2, 1))])
    b = game(2, "B", [src(minutes=600, last_played=datetime(YEAR, 2, 1))])
    snaps = [snap(1, date(YEAR, 1, 5), 0), snap(1, date(YEAR, 3, 2), 600),
             snap(2, date(YEAR, 1, 5), 0), snap(2, date(YEAR, 3, 2), 603)]
    assert cards([a, b], snapshots=snaps)[0]["top_game"]["data"]["name"] == "B"


def test_the_standout_weekday_boundary():
    assert rhythm_for([5, 5, 5, 6, 5, 5, 5])["best_weekday"] is None   # 6 < 1.3 x 5.14
    assert rhythm_for([5, 5, 5, 7, 5, 5, 5])["best_weekday"] == 3      # 7 >= 1.3 x 5.29


# ── player type floors and boundaries ────────────────────────────────────────

def year_snaps(minutes_by_game):
    out = []
    for gid, minutes in minutes_by_game.items():
        out += [snap(gid, date(YEAR, 1, 5), 0), snap(gid, date(YEAR, 3, 2), minutes)]
    return out


def test_deep_diver_needs_five_games_with_hours_this_year():
    def build(n):
        gs = [game(i, f"G{i}", [src(minutes=60, last_played=datetime(YEAR, 1, 1))]) for i in range(1, n + 1)]
        return cards(gs, snapshots=year_snaps({i: (6000 if i == 1 else 60) for i in range(1, n + 1)}))[0]
    assert "deep_diver" not in type_keys(build(4))
    assert "deep_diver" in type_keys(build(5))


def test_trend_chaser_needs_exactly_five_games_with_a_release_year():
    four = [game(i, f"N{i}", release_year=YEAR) for i in range(1, 5)]
    assert "trend_chaser" not in type_keys(cards(four)[0])
    five = four + [game(5, "N5", release_year=YEAR)]
    assert "trend_chaser" in type_keys(cards(five)[0])


def test_weekend_warrior_share_boundary_is_55_percent():
    g = january_game()
    # 21 weekend days of 38 is 55.3%; 20 of 38 is 52.6% (the game's own Monday adds one weekday).
    def mix(weekend, weekday):
        sat = [EventRow(1, "steam", datetime.combine(date(YEAR, 1, 10) + timedelta(weeks=i), datetime.min.time()), None)
               for i in range(weekend)]
        mon = [EventRow(1, "steam", datetime.combine(date(YEAR, 1, 5) + timedelta(weeks=i, days=1), datetime.min.time()), None)
               for i in range(weekday)]
        return cards([g], sat + mon)[0]
    assert "weekend_warrior" in type_keys(mix(21, 16))
    assert "weekend_warrior" not in type_keys(mix(20, 17))


def test_regular_needs_thirty_days_at_twenty_weeks():
    g = january_game()
    # 20 weeks with 1 day each is 20 days; add 10 more days in the first weeks for exactly 30.
    events = weekly_days(20, 1) + [EventRow(1, "steam", datetime.combine(date(YEAR, 1, 6) + timedelta(weeks=i), datetime.min.time()), None)
                                   for i in range(10)]
    assert "regular" in type_keys(cards([g], events)[0])
    assert "regular" not in type_keys(cards([g], events[:-2])[0])  # 28 days


def test_player_type_descriptions_say_days_with_a_sign_of_play():
    from services.wrap_up import _TYPE_TEXT
    assert "sign of play" in _TYPE_TEXT["regular"][1]
    assert "sign of play" in _TYPE_TEXT["weekend_warrior"][1]


def test_games_with_under_three_minutes_are_not_ranked_and_do_not_crash():
    by_id, _ = cards([game(1, "Blip", [src(minutes=1, last_played=datetime(YEAR, 1, 1))])])
    assert by_id["top_game"]["status"] == "no_data"


def test_fallback_text_says_one_game_for_a_single_game():
    why = cards([game(1)])[0]["player_type"]["data"]["type"]["why"]
    assert why.startswith("1 game played")


def test_fifteen_games_are_called_games():
    why = cards([game(i, f"G{i}", [src(minutes=1, last_played=datetime(YEAR, 1, 1))]) for i in range(1, 16)])[0][
        "player_type"]["data"]
    assert "15 games played" in " ".join(t["why"] for t in [why["type"], *why["also"]])


# ── monthly hours from the play-change log (specs/year-wrap-up-truthful-data.md, Phase 5) ──

def chg(gid, day, minutes, platform="steam", gap=1):
    return ChangeRow(gid, platform, day, day - timedelta(days=gap), minutes)


def hours_data(changes, snapshots=(), platforms=None):
    return cards([game(1)], snapshots=snapshots, changes=changes, platforms=platforms)[0]["total_hours"]["data"]


def test_log_rows_give_hours_for_the_months_they_cover_and_no_headline_for_the_year():
    data = hours_data([chg(1, date(YEAR, 12, 24), 90), chg(1, date(YEAR, 12, 26), 30)])
    assert data["by_month"][11] == 2.0
    assert all(m is None for m in data["by_month"][:11])
    assert data["hours"] is None
    assert data["log_since"] == f"{YEAR}-12-24"


def test_a_month_without_log_rows_is_unknown_not_zero():
    data = hours_data([chg(1, date(YEAR, 3, 3), 60), chg(1, date(YEAR, 5, 3), 60)])
    assert data["by_month"][2] == 1.0 and data["by_month"][4] == 1.0
    assert data["by_month"][3] is None


def test_a_log_row_whose_window_crosses_a_month_is_not_placed_in_either():
    data = hours_data([chg(1, date(YEAR, 4, 2), 600, gap=10), chg(1, date(YEAR, 4, 20), 60)])
    assert data["by_month"][3] == 1.0
    assert data["unplaced_hours"] == 10.0


def test_log_rows_of_other_years_and_unselected_platforms_are_ignored():
    rows = [chg(1, date(YEAR - 1, 12, 30), 60), chg(1, date(YEAR, 6, 1), 60, "xbox")]
    data = hours_data(rows, platforms=["steam"])
    assert "by_month" not in data and data["hours"] is None


def test_a_month_both_cover_takes_the_larger_floor():
    snaps = [snap(1, date(YEAR, 12, 21), 0), snap(1, date(YEAR, 12, 28), 600)]
    assert hours_data([chg(1, date(YEAR, 12, 24), 120)], snapshots=snaps)["by_month"][11] == 10.0
    assert hours_data([chg(1, date(YEAR, 12, 24), 1200)], snapshots=snaps)["by_month"][11] == 20.0


def test_snapshot_only_months_do_not_appear_in_a_partly_covered_year():
    snaps = [snap(1, date(YEAR, 12, 21), 0), snap(1, date(YEAR, 12, 28), 600)]
    data = hours_data([chg(1, date(YEAR, 3, 3), 60)], snapshots=snaps)
    assert data["by_month"][2] == 1.0 and data["by_month"][11] is None


def test_snapshots_without_log_rows_leave_a_partly_covered_year_as_before():
    snaps = [snap(1, date(YEAR, 12, 21), 0), snap(1, date(YEAR, 12, 28), 600)]
    card = cards([game(1)], snapshots=snaps)[0]["total_hours"]
    assert "by_month" not in card["data"] and "play log" not in card["note"]


def test_a_window_from_december_into_january_is_unplaced_in_both_years():
    row = ChangeRow(1, "steam", date(YEAR, 1, 1), date(YEAR - 1, 12, 31), 120)
    data = hours_data([row, chg(1, date(YEAR, 1, 5), 60)])
    assert data["by_month"][0] == 1.0 and data["unplaced_hours"] == 2.0


def test_a_month_with_only_window_crossing_rows_stays_uncounted():
    data = hours_data([chg(1, date(YEAR, 4, 2), 600, gap=10), chg(1, date(YEAR, 6, 2), 60)])
    assert data["by_month"][3] is None and data["by_month"][5] == 1.0


def test_snapshot_months_stay_when_the_log_has_none_for_them():
    snaps = [snap(1, date(YEAR, 1, 5), 0), snap(1, date(YEAR, 1, 12), 60)]
    data = hours_data([chg(1, date(YEAR, 2, 3), 120)], snapshots=snaps)
    assert data["by_month"][0] == 1.0 and data["by_month"][1] == 2.0


def test_the_year_headline_is_the_sum_of_months_when_tracking_covers_the_year():
    snaps = [snap(1, date(YEAR, 1, 5), 0), snap(1, date(YEAR, 1, 12), 60)]
    data = hours_data([chg(1, date(YEAR, 2, 3), 120)], snapshots=snaps)
    assert data["hours"] == 3.0


def test_no_log_rows_leave_the_card_as_before():
    data = hours_data([])
    assert data["hours"] is None and "by_month" not in data


# ── how a card is counted: basis, floor, one line (specs/year-wrap-up-truthful-data.md, Phase 2) ──

def test_every_card_says_its_basis_floor_and_how_it_is_counted():
    _, result = cards([game(1)])
    assert [c["id"] for c in result["cards"]] == list(w.CARD_ORDER)
    for card in result["cards"]:
        assert card["basis"] in {"measured", "dated_evidence", "lifetime", "none"}
        assert card["how_counted"].endswith(".")
        assert "floor" in card


def test_an_empty_card_has_basis_none():
    by_id, _ = cards([])
    assert {c["basis"] for c in by_id.values()} == {"none"}


def test_hours_card_is_lifetime_until_snapshots_cover_the_year():
    by_id, _ = cards([game(1, sources=[src(minutes=600, last_played=datetime(YEAR, 3, 1))])])
    assert by_id["total_hours"]["basis"] == "lifetime"
    assert by_id["top_game"]["basis"] == "lifetime"
    assert "all-time" in by_id["top_game"]["how_counted"]
    assert "not counted" in by_id["total_hours"]["how_counted"]


def test_hours_cards_are_measured_when_snapshots_cover_the_year():
    g = game(1, sources=[src(minutes=600, last_played=datetime(YEAR, 3, 1))])
    snaps = [SnapshotRow(1, "steam", date(YEAR, 1, 5), 0), SnapshotRow(1, "steam", date(YEAR, 6, 1), 600)]
    by_id, _ = cards([g], snapshots=snaps)
    assert by_id["total_hours"]["basis"] == "measured"
    assert by_id["top_game"]["basis"] == "measured"
    assert "weekly" in by_id["total_hours"]["how_counted"]


def test_dated_cards_are_dated_evidence_and_attribute_cards_are_measured():
    by_id, _ = cards(eight_games(genres=["RPG"]))
    assert by_id["games_played"]["basis"] == "dated_evidence"
    assert by_id["taste"]["basis"] == "measured"


def test_floor_reports_what_is_needed_and_what_is_there():
    by_id, _ = cards(eight_games(genres=["RPG"])[:7])
    assert by_id["taste"]["floor"] == {"need": 8, "have": 7}
    by_id, _ = cards([game(1, personal_rating=5), game(2, personal_rating=6)])
    assert by_id["ratings"]["floor"] == {"need": 3, "have": 2}
    assert by_id["games_played"]["floor"] is None


def test_floor_for_calendar_counts_days_with_a_sign_of_play():
    g = game(1, sources=[src(minutes=60, last_played=datetime(YEAR, 3, 10))])
    by_id, _ = cards([g], evidence_days(12))
    assert by_id["calendar"]["floor"] == {"need": 20, "have": 13}
    assert by_id["rhythm"]["floor"] == {"need": 30, "have": 13}


def test_how_counted_lines_do_not_promise_a_true_play_date_and_the_calendar_names_its_span():
    by_id, _ = cards([game(1)])
    assert "stored last-played date" in by_id["games_played"]["how_counted"]
    assert "6 weeks" in by_id["calendar"]["how_counted"]

# ── the owner's time zone (specs/year-wrap-up-truthful-data.md) ──────────────

SAO_PAULO = "America/Sao_Paulo"  # UTC-3 all year since 2019


def zoned(games, events, zone):
    result = w.build_wrap_up(list(games), list(events), YEAR, None, [], None, zone)
    return {c["id"]: c for c in result["cards"]}


def test_an_unlock_just_after_midnight_utc_counts_on_the_previous_local_day():
    # 01:00 UTC on Tuesday 6 January is Monday evening in Sao Paulo.
    events = [EventRow(1, "steam", datetime(YEAR, 1, 6, 1, 0), None)]
    assert w._play_days([_played(events)], YEAR, SAO_PAULO) == {"2026-01-05": 1}
    assert w._play_days([_played(events)], YEAR, "UTC") == {"2026-01-06": 1}


def test_a_last_played_time_is_cut_in_the_owners_zone_too():
    p = _played([], last_played=datetime(YEAR, 1, 6, 1, 0))
    assert w._play_days([p], YEAR, SAO_PAULO) == {"2026-01-05": 1}


def test_switch_play_days_are_dates_and_never_shift():
    events = [EventRow(1, "switch", datetime(YEAR, 1, 6), None)]
    p = _played(events, platform="switch", last_played=datetime(YEAR, 1, 6))
    assert w._play_days([p], YEAR, SAO_PAULO) == {"2026-01-06": 2}


def test_the_year_is_the_local_year_for_play_days():
    # 01:00 UTC on 1 Jan 2026 is still 31 Dec 2025 in Sao Paulo; 01:00 UTC on 1 Jan 2027 is 31 Dec 2026.
    events = [
        EventRow(1, "steam", datetime(YEAR, 1, 1, 1, 0), None),
        EventRow(1, "steam", datetime(YEAR + 1, 1, 1, 1, 0), None),
    ]
    assert w._play_days([_played(events)], YEAR, SAO_PAULO) == {"2026-12-31": 1}


def test_weekdays_follow_the_owners_zone():
    # Mondays at 01:00 UTC are Sunday evenings in Sao Paulo: all 35 land on Sunday.
    events = [EventRow(1, "steam", datetime(YEAR, 1, 5, 1, 0) + timedelta(weeks=k), None) for k in range(35)]
    no_last_played = game(1, sources=[src(minutes=60)])
    by_id = zoned([no_last_played], events, SAO_PAULO)
    assert by_id["rhythm"]["data"]["weekday_days"] == [0, 0, 0, 0, 0, 0, 35]
    assert zoned([no_last_played], events, "UTC")["rhythm"]["data"]["weekday_days"] == [35, 0, 0, 0, 0, 0, 0]


def test_the_notes_name_the_zone_that_cut_the_days():
    events = evidence_days(35, step=2)
    by_id = zoned([january_game()], events, SAO_PAULO)
    assert "America/Sao_Paulo" in by_id["calendar"]["note"]
    assert "America/Sao_Paulo" in by_id["rhythm"]["note"]
    assert "UTC" not in by_id["rhythm"]["note"]
    assert "midnight in UTC" in zoned([january_game()], events, "UTC")["rhythm"]["note"]


def test_no_zone_given_means_utc():
    events = [EventRow(1, "steam", datetime(YEAR, 1, 6, 1, 0), None)]
    assert w.build_wrap_up([january_game()], events, YEAR)["year"] == YEAR
    assert w._play_days([_played(events)], YEAR) == {"2026-01-06": 1}


def _played(events, platform="steam", last_played=None):
    sources = [src(platform, 60, last_played)]
    return w._Played(row=game(1, sources=sources), groups=[w.platform_group(platform)], minutes=60,
                     events=list(events), sources=sources)


# ── Steam first-snapshot two-week figure and snapshot last-played evidence ───
# specs/year-wrap-up-truthful-data.md

def snap2(gid, week, minutes, two_weeks=None, last_played=None, platform="steam"):
    return SnapshotRow(game_id=gid, platform=platform, week_start=week, playtime_minutes=minutes,
                       playtime_2weeks=two_weeks, last_played=last_played)


def test_a_first_steam_snapshot_counts_its_two_week_minutes():
    snaps = [snap(2, date(YEAR, 1, 5), 0), snap(2, date(YEAR, 1, 12), 0),
             snap2(1, date(YEAR, 2, 2), 5000, two_weeks=120), snap2(1, date(YEAR, 2, 9), 5060)]
    data = cards([game(1), game(2)], snapshots=snaps)[0]["total_hours"]["data"]
    assert data["hours"] == 3.0
    assert data["by_month"][1] == 3.0


def test_a_first_check_in_early_january_leaves_out_its_two_week_minutes():
    """Its 14 days can reach back into the previous year, which this year must not count."""
    snaps = [snap2(1, date(YEAR, 1, 5), 5000, two_weeks=120), snap2(1, date(YEAR, 1, 12), 5060)]
    assert cards([game(1)], snapshots=snaps)[0]["total_hours"]["data"]["hours"] == 1.0


def test_the_two_week_figure_is_ignored_after_the_first_snapshot_and_when_it_exceeds_lifetime():
    cover = [snap(9, date(YEAR, 1, 5), 0), snap(9, date(YEAR, 1, 12), 0)]
    later = cover + [snap2(1, date(YEAR, 2, 2), 5000), snap2(1, date(YEAR, 2, 9), 5060, two_weeks=600)]
    assert cards([game(1)], snapshots=later)[0]["total_hours"]["data"]["hours"] == 1.0
    impossible = cover + [snap2(2, date(YEAR, 2, 2), 100, two_weeks=500), snap2(2, date(YEAR, 2, 9), 100)]
    assert cards([game(2)], snapshots=impossible)[0]["total_hours"]["data"]["hours"] == 0.0


def test_a_single_snapshot_with_a_two_week_figure_is_still_not_a_counted_year():
    by_id, _ = cards([game(1)], snapshots=[snap2(1, date(YEAR, 3, 2), 5000, two_weeks=90)])
    assert by_id["total_hours"]["status"] == "needs_data"
    assert by_id["total_hours"]["data"]["hours"] is None


def test_a_snapshot_last_played_in_the_year_is_a_play_day_and_counts_the_game_as_played():
    g = game(1, sources=[src(minutes=60, last_played=datetime(YEAR + 1, 2, 2))])
    snaps = [snap2(1, date(YEAR, 5, 4), 60, last_played=datetime(YEAR, 5, 6, 20, 0))]
    by_id, _ = cards([g], snapshots=snaps)
    assert by_id["games_played"]["data"]["count"] == 1


def test_snapshot_last_played_dedupes_with_the_source_and_respects_the_year():
    snaps = [snap2(1, date(YEAR, 5, 4), 60, last_played=datetime(YEAR, 5, 6)),
             snap2(1, date(YEAR, 5, 11), 60, last_played=datetime(YEAR, 5, 6)),
             snap2(1, date(YEAR, 5, 18), 60, last_played=datetime(YEAR - 1, 5, 6))]
    g = game(1, sources=[src(minutes=60, last_played=datetime(YEAR, 5, 6))])
    days = w._play_days(w._select_played([g], [], YEAR, set(w.GROUPS), snaps), YEAR)
    assert sum(days.values()) == 1 and list(days) == [f"{YEAR}-05-06"]


def test_how_counted_names_the_time_zone_the_days_are_cut_in():
    result = w.build_wrap_up([game(1)], [], YEAR, None, [], None, "Europe/Lisbon")
    by_id = {c["id"]: c for c in result["cards"]}
    assert "midnight in Europe/Lisbon" in by_id["calendar"]["how_counted"]
    assert "midnight in Europe/Lisbon" in by_id["rhythm"]["how_counted"]


# ── statuses the app set itself are not "marked" (specs/year-wrap-up-truthful-data.md, Phase 3) ──

def types_of(by_id):
    data = by_id["player_type"]["data"]
    return {t["key"]: t for t in [data["type"], *data["also"]]}


def test_played_without_evidence_does_not_make_a_finisher():
    # Played, not set by hand, and no complete achievements behind it: nothing to stand on.
    games = [game(i, f"G{i}", status="played", status_locked=False) for i in range(1, 8)]
    assert "finisher" not in types_of(cards(games)[0])


def test_played_from_all_achievements_counts_as_finished():
    games = [game(i, f"G{i}", status="played", achievement_count=10, achievement_unlocked=10) for i in range(1, 7)]
    by_id, _ = cards(games)
    why = types_of(by_id)["finisher"]["why"]
    assert "6 games finished (0 marked by you, 6 with all achievements earned)" in why
    assert by_id["player_type"]["data"]["finished"] == {"by_hand": 0, "by_achievements": 6}


def test_hand_marked_and_achievement_finishes_are_kept_apart():
    by_hand = [game(i, f"H{i}", status="played", status_locked=True) for i in range(1, 4)]
    earned = [game(i, f"A{i}", status="played", achievement_count=5, achievement_unlocked=5) for i in range(4, 7)]
    unproven = [game(7, "U", status="played")]
    by_id, _ = cards(by_hand + earned + unproven)
    assert by_id["player_type"]["data"]["finished"] == {"by_hand": 3, "by_achievements": 3}
    assert "6 games finished (3 marked by you, 3 with all achievements earned)" in types_of(by_id)["finisher"]["why"]


def test_auto_set_dropped_status_does_not_make_a_sampler():
    games = [game(i, f"D{i}", status="abandoned", status_locked=False) for i in range(1, 6)]
    data = cards(games)[0]["player_type"]["data"]
    assert "sampler" not in {t["key"] for t in [data["type"], *data["also"]]}


def test_the_total_hours_note_names_the_zone_instead_of_a_placeholder():
    note = cards([game(1)], changes=[chg(1, date(YEAR, 12, 24), 90)])[0]["total_hours"]["note"]
    assert "months follow your time zone (UTC)" in note
    assert "{" not in note


def test_no_card_note_keeps_an_unfilled_placeholder():
    rows = [chg(1, date(YEAR, 12, 24), 90)]
    for card in cards([game(1)], evidence_days(35, step=2), changes=rows)[0].values():
        assert "{" not in card["note"], card["id"]
