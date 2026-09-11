"""
Unit tests for platforms.py's pure functions — label(), is_valid_source().

label() in particular had a real bug: PS_CONSOLE_LABELS existed but wasn't
consulted, so any console value fell through to platform.title(), which
mangles "ps4" into "Ps4" instead of "PS4". Caught while adding PS1/PS2 as
manual-only console values, not from a user report, but worth locking down.
"""
import platforms


def test_label_uses_the_console_map_for_playstation_consoles():
    assert platforms.label(platforms.PS5) == "PS5"
    assert platforms.label(platforms.PS4) == "PS4"
    assert platforms.label(platforms.PS3) == "PS3"
    assert platforms.label(platforms.PS2) == "PS2"
    assert platforms.label(platforms.PS1) == "PS1"
    assert platforms.label(platforms.PS_VITA) == "PS Vita"
    assert platforms.label(platforms.PSPC) == "PS PC"


def test_label_still_covers_the_account_level_platforms():
    assert platforms.label(platforms.STEAM) == "Steam"
    assert platforms.label(platforms.XBOX) == "Xbox"
    assert platforms.label(platforms.PLAYSTATION) == "PlayStation"
    assert platforms.label(platforms.SWITCH) == "Nintendo Switch"


def test_label_falls_back_to_title_case_for_an_unknown_value():
    assert platforms.label("nintendo_switch") == "Nintendo_Switch"


def test_is_valid_source_accepts_every_playstation_console_including_manual_only_ones():
    assert platforms.is_valid_source(platforms.PS1)
    assert platforms.is_valid_source(platforms.PS2)
    assert platforms.is_valid_source(platforms.PS3)
    assert platforms.is_valid_source(platforms.PS4)
    assert platforms.is_valid_source(platforms.PS5)


def test_is_valid_source_rejects_an_unrecognized_platform():
    assert not platforms.is_valid_source("nintendo_switch")


def test_ps1_and_ps2_are_never_produced_by_psn_sync():
    """PSNAWP has no trophy platform type for these — they can only ever
    reach UserGameSource.platform through a manual add_source call."""
    from services.psn import _PSN_CONSOLE_MAP

    assert platforms.PS1 not in _PSN_CONSOLE_MAP.values()
    assert platforms.PS2 not in _PSN_CONSOLE_MAP.values()


def test_switch_is_a_valid_source_and_implemented_platform():
    assert platforms.is_valid_source(platforms.SWITCH)
    assert platforms.is_valid(platforms.SWITCH)
    assert platforms.SWITCH in platforms.IMPLEMENTED


def test_switch_has_no_points_system():
    """Nintendo Switch has no achievement/trophy system at all — the same
    null-points precedent Steam already has, not a gap."""
    assert platforms.POINTS_LABELS[platforms.SWITCH] is None
