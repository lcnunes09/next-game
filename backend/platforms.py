"""
The platforms a library can be synced from.

Everything platform-specific is data, not schema: adding PlayStation should mean
adding a constant here and a provider module, not another migration. If you find
yourself wanting a column named after a platform, put it in
``UserGameSource.platform_extra`` instead.
"""
from typing import Final

STEAM: Final = "steam"
XBOX: Final = "xbox"
PLAYSTATION: Final = "playstation"
SWITCH: Final = "switch"

ALL: Final[tuple[str, ...]] = (STEAM, XBOX, PLAYSTATION, SWITCH)

#: Platforms with a working provider behind them.
IMPLEMENTED: Final[tuple[str, ...]] = (STEAM, XBOX, PLAYSTATION, SWITCH)

#: Human-readable labels for the UI.
LABELS: Final[dict[str, str]] = {
    STEAM: "Steam",
    XBOX: "Xbox",
    PLAYSTATION: "PlayStation",
    SWITCH: "Nintendo Switch",
}

#: What each platform calls its own scoring system, for
#: ``UserGameSource.points_earned`` / ``points_total``. Steam has no equivalent,
#: so those columns stay null for it — Switch has no achievement/trophy system
#: at all, ever (confirmed true for Switch 2 too), so it stays null the same way.
POINTS_LABELS: Final[dict[str, str | None]] = {
    STEAM: None,
    XBOX: "Gamerscore",
    PLAYSTATION: "Trophy points",
    SWITCH: None,
}


def is_valid(platform: str) -> bool:
    return platform in ALL


def label(platform: str) -> str:
    return LABELS.get(platform) or PS_CONSOLE_LABELS.get(platform) or platform.title()


# ── PlayStation console tracking ────────────────────────────────────────────
# PLAYSTATION above identifies which service a library syncs from — one linked
# PSN credential covers every PlayStation console a person has ever owned. The
# constants below are a separate, finer-grained axis: which specific console a
# game's ownership record is on, stored on GamePlatformRef.platform /
# UserGameSource.platform instead of the account-level PLAYSTATION value those
# tables used to hold exclusively. PS3 through PSPC are sourced from PSNAWP's
# own title_platform field on trophy data — real per-title evidence, not a
# guess: a cross-gen title with one shared trophy list can legitimately carry
# both PS4 and PS5 at once, so a title can resolve to more than one of these.
# PS1/PS2 have no PSN sync behind them at all — Sony's trophy system doesn't
# cover them — so they only ever come from a manually recorded copy (see
# add_source in api/library.py), never from psn_sync.py. They're included
# here anyway so that manual entry is still "PlayStation" for filtering and
# sync-status purposes, not an unrecognized platform.
PS5: Final = "ps5"
PS4: Final = "ps4"
PS3: Final = "ps3"
PS2: Final = "ps2"
PS1: Final = "ps1"
PS_VITA: Final = "ps_vita"
PSPC: Final = "pspc"

PS_CONSOLES: Final[tuple[str, ...]] = (PS5, PS4, PS3, PS2, PS1, PS_VITA, PSPC)

PS_CONSOLE_LABELS: Final[dict[str, str]] = {
    PS5: "PS5",
    PS4: "PS4",
    PS3: "PS3",
    PS2: "PS2",
    PS1: "PS1",
    PS_VITA: "PS Vita",
    PSPC: "PS PC",
}

#: Every value UserGameSource.platform can legitimately hold — the
#: account-level platforms above, plus the PlayStation console breakdown.
#: Distinct from ALL/IMPLEMENTED, which describe sync-able *accounts*, not
#: the finer per-game evidence those accounts (or a manual "I also own this
#: on ___" entry) can produce. A game can genuinely be owned three separate
#: ways — Steam digital, PS4 physical, PS4 digital — each its own source.
SOURCE_PLATFORMS: Final[tuple[str, ...]] = ALL + PS_CONSOLES


def is_valid_source(platform: str) -> bool:
    return platform in SOURCE_PLATFORMS
