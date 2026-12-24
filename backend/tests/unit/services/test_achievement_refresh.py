"""`next-game refresh-achievements`: re-ask Steam about one game and say what
changed, so a game stuck below 100% can be explained instead of guessed at."""
from unittest.mock import AsyncMock, patch

import httpx

import platforms
from models import UserGameSource
from services import achievement_refresh as refresh
from services import completion_capture
from tests.conftest import make_game, make_user, make_user_game, make_user_game_source

STEAM_ID = "76561198000000001"


def _owned(db, user, *, appid=2060160, name="The Farmer Was Replaced", unlocked=47, total=48):
    game = make_game(db, steam_appid=appid, name=name)
    ug = make_user_game(db, user, game, playtime_minutes=600)
    source = make_user_game_source(db, ug, platforms.STEAM, platform_game_id=str(appid))
    source.achievements_unlocked = unlocked
    source.achievements_total = total
    source.completion_pct = round(unlocked / total * 100, 2) if total else 0.0
    db.commit()
    return ug, source


def _steam(unlocked, total):
    return [{"apiname": f"A{i}", "achieved": 1 if i < unlocked else 0} for i in range(total)]


def _schema(total, hidden=()):
    return {
        f"A{i}": {"name": f"Name {i}", "description": None, "hidden": f"A{i}" in hidden}
        for i in range(total)
    }


def _run(db, argv, *, player, schema=None, reason=None):
    """Run the command with Steam's two answers faked; no network is touched.
    `schema` may be a count (a plain schema of that size) or a ready dict."""
    if isinstance(schema, int):
        schema = _schema(schema)
    with patch.object(refresh, "fetch_player_achievements", AsyncMock(return_value=(player, reason))), \
         patch.object(refresh, "fetch_schema", AsyncMock(return_value=schema)), \
         patch.object(completion_capture, "capture_completion_date_async", AsyncMock()) as capture:
        result = refresh.run(argv, db)
    _run.capture = capture
    return result


def test_a_stale_game_is_brought_up_to_what_steam_says(db):
    user = make_user(db, steam_id=STEAM_ID)
    ug, source = _owned(db, user, unlocked=47, total=48)

    code, lines = _run(db, ["The Farmer"], player=_steam(48, 48), schema=48)

    assert code == 0
    db.refresh(source)
    db.refresh(ug)
    assert (source.achievements_unlocked, source.achievements_total) == (48, 48)
    assert (ug.achievement_unlocked, ug.achievement_count) == (48, 48)
    assert any("47 of 48" in line and "48 of 48" in line for line in lines)
    assert any(line.startswith("Updated") for line in lines)


def test_a_game_that_already_matches_says_unchanged_and_changes_nothing(db):
    user = make_user(db, steam_id=STEAM_ID)
    ug, source = _owned(db, user, unlocked=48, total=48)
    ug.achievement_unlocked, ug.achievement_count = 48, 48
    db.commit()

    code, lines = _run(db, ["The Farmer"], player=_steam(48, 48), schema=48)

    assert code == 0
    assert any(line.startswith("Unchanged") for line in lines)
    db.refresh(source)
    assert (source.achievements_unlocked, source.achievements_total) == (48, 48)


def test_when_steam_gives_no_answer_the_stored_numbers_are_kept(db):
    user = make_user(db, steam_id=STEAM_ID)
    _, source = _owned(db, user, unlocked=47, total=48)

    code, lines = _run(db, ["The Farmer"], player=None)

    assert code == 1
    assert any("did not answer" in line for line in lines)
    db.refresh(source)
    assert (source.achievements_unlocked, source.achievements_total) == (47, 48)


def test_a_schema_with_more_achievements_than_the_player_list_is_called_out(db):
    """Steam's list for the game is longer than the one for this account: say so."""
    user = make_user(db, steam_id=STEAM_ID)
    _owned(db, user, unlocked=47, total=48)

    _, lines = _run(db, ["The Farmer"], player=_steam(47, 48), schema=50)

    assert any("50" in line and "48" in line and "Steam" in line for line in lines)


def test_an_app_id_finds_the_game_as_well_as_a_name(db):
    user = make_user(db, steam_id=STEAM_ID)
    _, source = _owned(db, user, unlocked=1, total=2)

    code, _ = _run(db, ["2060160"], player=_steam(2, 2), schema=2)

    assert code == 0
    db.refresh(source)
    assert source.achievements_unlocked == 2


def test_a_name_is_matched_ignoring_case_and_extra_spaces(db):
    user = make_user(db, steam_id=STEAM_ID)
    _owned(db, user, unlocked=1, total=2)

    code, _ = _run(db, ["  the FARMER was  "], player=_steam(2, 2), schema=2)

    assert code == 0


def test_two_matches_are_listed_and_nothing_is_changed(db):
    user = make_user(db, steam_id=STEAM_ID)
    _owned(db, user, appid=1, name="Farm Game", unlocked=1, total=2)
    _, other = _owned(db, user, appid=2, name="Farm Game 2", unlocked=1, total=2)

    code, lines = _run(db, ["Farm"], player=_steam(2, 2), schema=2)

    assert code == 1
    assert any("Farm Game 2" in line for line in lines)
    db.refresh(other)
    assert other.achievements_unlocked == 1


def test_an_exact_name_wins_over_longer_names_that_contain_it(db):
    user = make_user(db, steam_id=STEAM_ID)
    _, exact = _owned(db, user, appid=1, name="Farm", unlocked=1, total=2)
    _owned(db, user, appid=2, name="Farm Simulator", unlocked=1, total=2)

    code, _ = _run(db, ["Farm"], player=_steam(2, 2), schema=2)

    assert code == 0
    db.refresh(exact)
    assert exact.achievements_unlocked == 2


def test_an_unknown_game_is_reported(db):
    make_user(db, steam_id=STEAM_ID)

    code, lines = _run(db, ["Nothing like this"], player=_steam(1, 1))

    assert code == 1
    assert any("No game" in line for line in lines)


def test_a_game_with_no_steam_copy_is_reported(db):
    user = make_user(db, steam_id=STEAM_ID)
    game = make_game(db, steam_appid=None, name="Console Only")
    make_user_game_source(db, make_user_game(db, user, game), platforms.PS5)

    code, lines = _run(db, ["Console Only"], player=_steam(1, 1))

    assert code == 1
    assert any("no Steam copy" in line for line in lines)


def test_other_copies_of_the_game_are_shown_because_their_totals_are_added(db):
    """A merged or duplicate entry adds a second platform's totals to the sum."""
    user = make_user(db, steam_id=STEAM_ID)
    ug, _ = _owned(db, user, unlocked=47, total=48)
    other = make_user_game_source(db, ug, platforms.PS5, platform_game_id="NPWR1")
    other.achievements_unlocked, other.achievements_total = 3, 10
    db.commit()

    _, lines = _run(db, ["The Farmer"], player=_steam(48, 48), schema=48)

    assert any("PS5" in line and "3 of 10" in line for line in lines)
    assert db.query(UserGameSource).filter_by(platform=platforms.PS5).one().achievements_total == 10


def test_nothing_secret_is_printed(db):
    user = make_user(db, steam_id=STEAM_ID)
    _owned(db, user)

    _, lines = _run(db, ["The Farmer"], player=_steam(48, 48), schema=48)

    text = "\n".join(lines)
    assert STEAM_ID not in text
    assert "fake-steam-key" not in text


def test_no_argument_prints_usage(db):
    code, lines = refresh.run([], db)
    assert code == 2
    assert "refresh-achievements" in lines[0]


def test_the_still_locked_achievement_is_named_and_hidden_ones_are_marked(db):
    user = make_user(db, steam_id=STEAM_ID)
    _owned(db, user, unlocked=47, total=48)

    _, lines = _run(db, ["The Farmer"], player=_steam(47, 48), schema=_schema(48, hidden={"A47"}))

    locked = [line for line in lines if "Name 47" in line]
    assert locked and "hidden" in locked[0]


def test_achieved_values_the_app_cannot_read_are_counted(db):
    user = make_user(db, steam_id=STEAM_ID)
    _owned(db, user, unlocked=0, total=2)
    player = [{"apiname": "A0", "achieved": 1}, {"apiname": "A1", "achieved": "done"}]

    _, lines = _run(db, ["The Farmer"], player=player, schema=2)

    assert any("1" in line and "unrecognised" in line for line in lines)


def test_a_stale_game_total_is_repaired_even_when_the_source_already_matches(db):
    """The app shows the game-level totals, not the source row."""
    user = make_user(db, steam_id=STEAM_ID)
    ug, source = _owned(db, user, unlocked=48, total=48)
    ug.achievement_unlocked, ug.achievement_count = 40, 48
    db.commit()

    _, lines = _run(db, ["The Farmer"], player=_steam(48, 48), schema=48)

    db.refresh(ug)
    assert (ug.achievement_unlocked, ug.achievement_count) == (48, 48)
    assert any("Game total" in line and "40 of 48" in line and "48 of 48" in line for line in lines)


def test_the_game_total_is_shown_when_it_was_already_right(db):
    user = make_user(db, steam_id=STEAM_ID)
    ug, _ = _owned(db, user, unlocked=48, total=48)
    ug.achievement_unlocked, ug.achievement_count = 48, 48
    db.commit()

    _, lines = _run(db, ["The Farmer"], player=_steam(48, 48), schema=48)

    assert any("Game total" in line and "48 of 48" in line for line in lines)


def test_each_failure_reason_has_its_own_plain_message(db):
    user = make_user(db, steam_id=STEAM_ID)
    _owned(db, user)
    expected = {
        "rate_limited": "too many requests",
        "http_403": "private",
        "no_list": "no achievements",
        "no_token": "request budget",
        "transport_error": "reach Steam",
    }
    for reason, words in expected.items():
        code, lines = _run(db, ["The Farmer"], player=None, reason=reason)
        assert code == 1
        assert any(words in line for line in lines), reason


def test_a_game_brought_to_full_completion_gets_its_completion_date(db):
    user = make_user(db, steam_id=STEAM_ID)
    _owned(db, user, unlocked=47, total=48)

    _run(db, ["The Farmer"], player=_steam(48, 48), schema=48)

    _run.capture.assert_awaited_once()


def test_an_error_from_the_real_steam_call_never_leaks_the_key(db):
    """Uses the real fetch path: httpx errors carry the full URL, key included."""
    user = make_user(db, steam_id=STEAM_ID)
    _owned(db, user)
    leaky = httpx.ConnectError("failed for https://api.steampowered.com/x?key=fake-steam-key&steamid=" + STEAM_ID)

    with patch("api.steam._acquire_steam_web", AsyncMock()), \
         patch.object(httpx.AsyncClient, "get", AsyncMock(side_effect=leaky)), \
         patch.object(refresh, "fetch_schema", AsyncMock(return_value=None)):
        code, lines = refresh.run(["The Farmer"], db)

    text = "\n".join(lines)
    assert code == 1
    assert "fake-steam-key" not in text and STEAM_ID not in text


def test_a_source_without_a_numeric_app_id_is_reported_not_crashed(db):
    user = make_user(db, steam_id=STEAM_ID)
    game = make_game(db, steam_appid=None, name="Odd One")
    make_user_game_source(db, make_user_game(db, user, game), platforms.STEAM, platform_game_id="abc")

    code, lines = _run(db, ["Odd One"], player=_steam(1, 1))

    assert code == 1
    assert any("app id" in line for line in lines)


def test_percent_and_underscore_in_a_name_are_not_wildcards(db):
    user = make_user(db, steam_id=STEAM_ID)
    game = make_game(db, steam_appid=None, name="Console Only")
    make_user_game_source(db, make_user_game(db, user, game), platforms.PS5)

    _, lines = _run(db, ["%"], player=_steam(1, 1))

    assert any("No game" in line for line in lines)
