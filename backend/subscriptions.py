"""
The subscription catalogs a game can be recommendable through.

Distinct from ``platforms``: a platform is where a game is *owned*, a
subscription source is where a game is *accessible without owning it*. A
game can carry both — an Xbox title the user also gets through Game Pass —
which is exactly why this lives as its own set of constants rather than
another ``platforms`` value: ``GamePlatformRef`` records identity (one row,
static), ``SubscriptionCatalogEntry`` records catalog membership (time-varying,
a game can hold several sources at once). See models.SubscriptionCatalogEntry.
"""
from typing import Final

GAMEPASS_CONSOLE: Final = "gamepass_console"
GAMEPASS_PC: Final = "gamepass_pc"
GAMEPASS_EA_PLAY: Final = "gamepass_ea_play"
PS_PLUS: Final = "ps_plus"

ALL: Final[tuple[str, ...]] = (GAMEPASS_CONSOLE, GAMEPASS_PC, GAMEPASS_EA_PLAY, PS_PLUS)

#: Human-readable labels for the UI.
LABELS: Final[dict[str, str]] = {
    GAMEPASS_CONSOLE: "Xbox Game Pass (Console)",
    GAMEPASS_PC: "PC Game Pass",
    GAMEPASS_EA_PLAY: "EA Play",
    PS_PLUS: "PlayStation Plus",
}

#: Which sources a UserProfile.gamepass_tier implies. Ultimate includes PC,
#: Console and EA Play; the standalone tiers only cover their own catalog.
#: PS Plus needs no such map — the account's own npsso already scopes the
#: fetched catalog to whatever tier that account actually has.
GAMEPASS_TIER_SOURCES: Final[dict[str, tuple[str, ...]]] = {
    "console": (GAMEPASS_CONSOLE,),
    "pc": (GAMEPASS_PC,),
    "ultimate": (GAMEPASS_CONSOLE, GAMEPASS_PC, GAMEPASS_EA_PLAY),
}

GAMEPASS_TIERS: Final[tuple[str, ...]] = tuple(GAMEPASS_TIER_SOURCES.keys())


def label(source: str) -> str:
    return LABELS.get(source, source.replace("_", " ").title())
