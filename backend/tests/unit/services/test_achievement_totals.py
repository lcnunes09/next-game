"""Which achievements count toward a Steam game's total.

Games of different shapes must keep their numbers; only a locked achievement
that Steam's live list does not hold may be left out."""
from services.achievement_totals import earnable_subset


def _player(unlocked, locked, prefix="A"):
    return (
        [{"apiname": f"{prefix}{i}", "achieved": 1} for i in range(unlocked)]
        + [{"apiname": f"{prefix}L{i}", "achieved": 0} for i in range(locked)]
    )


def _names(player):
    return {a["apiname"] for a in player}


def test_unreleased_locked_achievements_are_left_out():
    # Shape of the reported game: 111 listed, 59 live, 59 unlocked.
    player = _player(59, 52)
    live = {f"A{i}" for i in range(59)}
    kept, dropped = earnable_subset(player, live)
    assert (len(kept), dropped) == (59, 52)
    assert all(a["achieved"] == 1 for a in kept)


def test_a_normal_game_keeps_every_achievement():
    player = _player(10, 5)
    kept, dropped = earnable_subset(player, _names(player))
    assert kept == player and dropped == 0


def test_hidden_locked_achievements_that_are_live_are_kept():
    player = _player(3, 2)
    live = _names(player)  # hidden ones are in the live list too
    kept, dropped = earnable_subset(player, live)
    assert len(kept) == 5 and dropped == 0


def test_an_unlocked_achievement_absent_from_steams_offered_list_is_kept():
    # DLC or a retired achievement the player already earned still counts.
    player = _player(4, 2)
    live = {"A0", "A1", "AL0", "AL1"}  # A2, A3 (unlocked) absent
    kept, dropped = earnable_subset(player, live)
    assert {"A2", "A3"} <= _names(kept) and dropped == 0


def test_dlc_achievements_that_steam_offers_are_counted():
    player = _player(2, 3) + [{"apiname": "DLC1", "achieved": 0}]
    kept, dropped = earnable_subset(player, _names(player))
    assert len(kept) == 6 and dropped == 0


def test_no_live_list_leaves_the_player_list_untouched():
    player = _player(5, 5)
    for live in (None, set(), []):
        kept, dropped = earnable_subset(player, live)
        assert kept == player and dropped == 0


def test_a_live_list_with_no_shared_names_changes_nothing():
    player = _player(5, 5)
    kept, dropped = earnable_subset(player, {"X1", "X2"})
    assert kept == player and dropped == 0


def test_no_achievements_or_private_profile_stay_as_they_are():
    for player in ([], None):
        kept, dropped = earnable_subset(player, {"A0"})
        assert kept == player and dropped == 0


def test_a_fully_unlocked_game_never_loses_anything():
    player = _player(8, 0)
    kept, dropped = earnable_subset(player, {"A0"})
    assert len(kept) == 8 and dropped == 0


def test_names_are_compared_ignoring_case():
    player = _player(2, 1)
    live = {n.lower() for n in _names(player)}
    kept, dropped = earnable_subset(player, live)
    assert kept == player and dropped == 0


def test_a_list_with_no_shared_names_logs_counts_only(caplog):
    player = _player(2, 2)
    with caplog.at_level("WARNING"):
        earnable_subset(player, {"X1", "X2", "X3"})
    assert "live=3, account=4" in caplog.text
    assert "A0" not in caplog.text and "X1" not in caplog.text
