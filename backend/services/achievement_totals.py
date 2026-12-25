"""Which of a Steam game's achievements this account can actually earn.

`GetPlayerAchievements` lists every achievement defined for the game,
including ones the developer has not released or has retired. Those can never
be unlocked, so counting them leaves a finished game stuck below 100%. Steam's
public "global achievement percentages" list holds only the achievements that
are live, so it is the reference for what is earnable.

The rule is deliberately conservative, because a wrong filter would corrupt
totals for every game:

* An achievement the player has unlocked is always kept, whatever any list says.
* Names are compared ignoring case.
* A locked achievement is dropped only when the live list answered, is not
  empty, and shares at least one achievement with the player's list (so a
  list in a different naming scheme can never wipe a game out).
* If the live list is missing, the player's list is used exactly as before.

"""
from __future__ import annotations

import logging
from typing import Iterable, Optional

logger = logging.getLogger(__name__)


def _is_unlocked(entry: dict) -> bool:
    # Same reading as api.steam._achievement_is_unlocked, kept local so this
    # module has no import cycle with the client.
    return entry.get("achieved") in (1, True, "1", "true")


def earnable_subset(
    player: Optional[list], live_names: Optional[Iterable[str]]
) -> tuple[Optional[list], int]:
    """The player's achievements that can be earned, and how many were left out.

    Returns the player's list unchanged (and 0) whenever the evidence is not
    clear enough to drop anything.
    """
    if not isinstance(player, list) or not player:
        return player, 0
    live = {str(n).casefold() for n in (live_names or ())}
    if not live:
        return player, 0

    def is_live(entry: dict) -> bool:
        return str(entry.get("apiname", "")).casefold() in live

    entries = [a for a in player if isinstance(a, dict)]
    if not any(is_live(a) for a in entries):
        logger.warning(
            "Steam's live achievement list shares no name with the account list "
            "(live=%d, account=%d); keeping the account list", len(live), len(entries),
        )
        return player, 0

    kept = [a for a in player if not isinstance(a, dict) or _is_unlocked(a) or is_live(a)]
    return kept, len(player) - len(kept)
