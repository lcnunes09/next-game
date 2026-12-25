"""
The owner's time zone (specs/year-wrap-up-truthful-data.md, "A time zone setting").

Stored timestamps are naive UTC. A play day is the calendar day in the owner's
zone, so the helper that cuts a timestamp into a day is tested on its own here.
"""
from datetime import date, datetime, timezone

import pytest

from services import time_zone as tz


def test_default_is_utc():
    assert tz.DEFAULT == "UTC"
    assert tz.zone_name(None) == "UTC"
    assert tz.zone_name("") == "UTC"


@pytest.mark.parametrize("name", ["UTC", "America/Sao_Paulo", "Europe/Lisbon", "Asia/Kolkata"])
def test_real_zone_names_are_valid(name):
    assert tz.is_valid(name)


@pytest.mark.parametrize("name", ["", "Mars/Base", "../etc/passwd", "america/sao_paulo ", "x" * 100, "UTC+3"])
def test_made_up_or_unsafe_names_are_not_valid(name):
    assert not tz.is_valid(name)


def test_an_unknown_stored_name_falls_back_to_utc():
    # A zone removed from the system database must not break the wrap-up.
    assert tz.zone_name("Mars/Base") == "UTC"


def test_local_date_of_a_naive_utc_time_moves_back_west_of_utc():
    # 02:30 UTC on 10 March is still the evening of 9 March in Sao Paulo (UTC-3).
    assert tz.local_date(datetime(2026, 3, 10, 2, 30), "America/Sao_Paulo") == date(2026, 3, 9)


def test_local_date_moves_forward_east_of_utc():
    assert tz.local_date(datetime(2026, 3, 10, 22, 0), "Asia/Kolkata") == date(2026, 3, 11)


def test_local_date_follows_daylight_saving():
    # Lisbon is UTC+1 in summer, so 23:30 UTC is already the next day; in winter it is not.
    assert tz.local_date(datetime(2026, 7, 1, 23, 30), "Europe/Lisbon") == date(2026, 7, 2)
    assert tz.local_date(datetime(2026, 1, 1, 23, 30), "Europe/Lisbon") == date(2026, 1, 1)


def test_local_date_accepts_an_aware_time():
    aware = datetime(2026, 3, 10, 2, 30, tzinfo=timezone.utc)
    assert tz.local_date(aware, "America/Sao_Paulo") == date(2026, 3, 9)


def test_utc_leaves_the_day_alone():
    assert tz.local_date(datetime(2026, 3, 10, 23, 59), "UTC") == date(2026, 3, 10)
