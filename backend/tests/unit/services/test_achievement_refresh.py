"""`next-game refresh-achievements`: re-ask Steam about one game and say what
changed, so a game stuck below 100% can be explained instead of guessed at."""
from unittest.mock import AsyncMock, patch

import platforms
from models import UserGameSource
from services import achievement_refresh as refresh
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


def _run(db, argv, *, player, schema=None):
    """Run the command with Steam's two answers faked; no network is touched."""
    with patch.object(refresh, "fetch_player_achievements", AsyncMock(return_value=player)), \
         patch.object(refresh, "fetch_schema_total", AsyncMock(return_value=schema)):
        return refresh.run(argv, db)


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
    _, source = _owned(db, user, unlocked=48, total=48)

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
