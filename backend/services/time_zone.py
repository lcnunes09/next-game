"""
The owner's time zone (specs/year-wrap-up-truthful-data.md, "A time zone setting").

Every stored timestamp is naive UTC. A "day of play" is the calendar day where
the owner lives, so the wrap-up cuts timestamps into days with the zone saved
here. The default is UTC until the owner sets one, which is what the wrap-up
did before the setting existed.

Zone names are IANA names ("America/Sao_Paulo") checked against the system's
own zone database, so a made-up or malformed value never reaches the database.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from functools import lru_cache
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT = "UTC"
#: Longest IANA name there is is well under this; it also bounds what a request can send.
MAX_LENGTH = 64


#: Letters, digits, "_", "+", "-", and up to two "/" parts ("America/Argentina/Buenos_Aires").
#: This keeps path tricks such as "../x" away from the file lookup below.
_NAME_SHAPE = re.compile(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+){0,2}")


@lru_cache(maxsize=512)
def _loads(name: str) -> bool:
    """True when the shape is safe and the system's zone database has this exact name.

    Loading the zone, rather than comparing with the list of canonical names, also
    accepts the older names browsers still send (for example "Asia/Calcutta").
    The answer cannot change while the process runs, so it is cached.
    """
    if not _NAME_SHAPE.fullmatch(name):
        return False
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False
    return True


def is_valid(name: Optional[str]) -> bool:
    """True only for a zone name the system knows."""
    return bool(name) and len(name) <= MAX_LENGTH and _loads(name)


def zone_name(stored: Optional[str]) -> str:
    """The zone to use for a stored value: the default when it is empty or no longer a known zone."""
    return stored if is_valid(stored) else DEFAULT


def local_date(moment: datetime, name: str) -> date:
    """The calendar day of a stored time in the given zone. A naive time is UTC."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    try:
        return moment.astimezone(ZoneInfo(name)).date()
    except ZoneInfoNotFoundError:
        return moment.astimezone(timezone.utc).date()
