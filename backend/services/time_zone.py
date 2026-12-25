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

from datetime import date, datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

DEFAULT = "UTC"
#: Longest IANA name there is is well under this; it also bounds what a request can send.
MAX_LENGTH = 64


def is_valid(name: Optional[str]) -> bool:
    """True only for an exact IANA zone name the system knows."""
    if not name or len(name) > MAX_LENGTH:
        return False
    # Checked against the known list first: ZoneInfo() alone would try to read paths such as "../x".
    return name in available_timezones()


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
