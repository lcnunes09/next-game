"""
The User-Agent the app sends to services whose clients let it choose one.

`NextGame/<version> (+<repository URL>)` says what is calling and where its maintainers can be
reached, which is what a service operator needs to get in touch instead of blocking. It carries
nothing about the person running the app. The URL is `NG_CALLS_USER_AGENT_URL`; the default is
this project's repository, and a fork should point it at its own.

Some requests keep the string they need or the library's own: Nintendo's sign-in and
parental-control calls must look like the official app (see the note beside its headers in
services/nintendo.py); the PSNAWP library builds its own requests to PlayStation; the Xbox
sign-in, token-refresh and linking calls are made by xbox-webapi's own session. The PlayStation Plus
catalogue call and every other call this app builds itself send this one. See
specs/platform-call-safety.md.
"""
from __future__ import annotations

import logging
import os
import re

logger = logging.getLogger(__name__)

APP_VERSION = "0.1.0"  # the same as frontend/package.json; a test keeps them equal
SETTING = "NG_CALLS_USER_AGENT_URL"
DEFAULT_URL = "https://github.com/lcnunes09/next-game"

# http(s), a host, no credentials, no whitespace or parentheses (it sits inside "(+...)").
_URL = re.compile(r"https?://[A-Za-z0-9.-]+(:\d+)?(/[A-Za-z0-9._~!$&'*+,;=:@%/-]*)?")

_warned: set[str] = set()


def _repository_url() -> str:
    raw = os.environ.get(SETTING)
    if raw is None:
        return DEFAULT_URL
    value = raw.strip()
    if _URL.fullmatch(value):
        return value
    if SETTING not in _warned:
        _warned.add(SETTING)
        logger.warning("%s is not a plain http(s) address; using the default.", SETTING)
    return DEFAULT_URL


def user_agent() -> str:
    return f"NextGame/{APP_VERSION} (+{_repository_url()})"


def headers() -> dict[str, str]:
    """The header every client that can choose its User-Agent sends."""
    return {"User-Agent": user_agent()}
