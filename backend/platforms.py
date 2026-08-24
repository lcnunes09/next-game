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

ALL: Final[tuple[str, ...]] = (STEAM, XBOX, PLAYSTATION)

#: Platforms with a working provider behind them. PlayStation is declared above
#: so the schema and UI can anticipate it, but nothing can link it yet — saying
#: otherwise would offer the user a button that cannot work.
IMPLEMENTED: Final[tuple[str, ...]] = (STEAM, XBOX)

#: Human-readable labels for the UI.
LABELS: Final[dict[str, str]] = {
    STEAM: "Steam",
    XBOX: "Xbox",
    PLAYSTATION: "PlayStation",
}

#: What each platform calls its own scoring system, for
#: ``UserGameSource.points_earned`` / ``points_total``. Steam has no equivalent,
#: so those columns stay null for it.
POINTS_LABELS: Final[dict[str, str | None]] = {
    STEAM: None,
    XBOX: "Gamerscore",
    PLAYSTATION: "Trophy points",
}


def is_valid(platform: str) -> bool:
    return platform in ALL


def label(platform: str) -> str:
    return LABELS.get(platform, platform.title())
