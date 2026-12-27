"""
HowLongToBeat integration.
Uses howlongtobeatpy scraper library — cache aggressively, no official API.
"""
import asyncio
import re
import unicodedata
from typing import Optional

import aiohttp
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from datetime import datetime, timezone

from database import get_db
from models import Game
from config import get_settings
from services import call_guard, call_policy, enrichment_state, http_identity, igdb_match
from services.rate_limiter import acquire_async, Lane, RateLimitTimeout

router = APIRouter()
settings = get_settings()

_sleep = asyncio.sleep

#: howlongtobeatpy loads the home page, its script and a token before a search, and keeps the
#: first two for an hour in newer versions, so a search is two to four requests. It is counted
#: as four, on purpose: the caps stay on the safe side whichever version is installed.
SEARCH_REQUESTS = 4
SEARCH_BY_ID_REQUESTS = SEARCH_REQUESTS + 1


class HltbUnavailable(Exception):
    """HowLongToBeat did not answer a search. Not the same as "not listed"."""


class _Answer:
    """What the shared guard needs from a reply: a status and headers. The library returns
    nothing at all when a request fails, which is counted as a server error."""

    headers: dict = {}

    def __init__(self, value, failed: bool):
        self.value = value
        self.status_code = 503 if failed else 200


def _use_our_user_agent() -> None:
    """The library sends one class-level User-Agent with every request, naming the library
    rather than this app. A library version without it keeps its own."""
    try:
        from howlongtobeatpy.HTMLRequests import HTMLRequests
    except ImportError:
        return
    HTMLRequests.USER_AGENT = http_identity.user_agent()


async def _guarded_search(search, *, requests: int, lane: Lane, timeout: float, none_is_failure: bool = True):
    """One library call under the shared call rules; returns what the library returned.

    The hltb bucket still paces it and keeps room for a person waiting (who gets one
    attempt). Raises `HeldBack` (a cap, a rest or an open breaker) or `HltbUnavailable`.
    """
    budget = call_policy.run_budget(settings.redis_url, "hltb")
    _use_our_user_agent()

    async def request() -> _Answer:
        try:
            value = await search()
        finally:
            for _ in range(requests - 1):  # the guard counts the first request itself
                budget.after_call()
        return _Answer(value, failed=value is None and none_is_failure)

    try:
        answer = await call_guard.guarded_call_async(
            settings.redis_url, budget, request,
            auth_statuses=(),
            retry_on=(aiohttp.ClientError,),
            sleep=_sleep,
            pace=lambda: acquire_async(settings.redis_url, "hltb", lane=lane, timeout=timeout),
            attempts=1 if lane is Lane.INTERACTIVE else None,
        )
    except call_policy.CallBlocked as blocked:
        raise call_policy.HeldBack(blocked) from None
    except call_guard.CallFailed as failed:
        raise HltbUnavailable(f"HowLongToBeat did not answer ({failed.kind})") from None
    return answer.value

#: Below the 0.7 confidence bar, still accept a match if one title is a
#: clean prefix of the other — a very common case where a storefront's
#: canonical name ("Wagotabi") is a subtitle-free prefix of HLTB's fuller
#: listed title ("Wagotabi: A Japanese Journey"). SequenceMatcher's
#: char-overlap ratio scores that around 0.44 despite it being an obvious
#: match to a human. HLTB's own library floor is 0.4, so this never accepts
#: below that either.
_HLTB_PREFIX_MIN_SIMILARITY = 0.4
_HLTB_PREFIX_MIN_LENGTH = 4

def _hltb_search_term(name: str) -> str:
    """
    A name HLTB's search will accept.

    Reuses services.igdb_match.search_term() — the storefront noise it
    strips (trademark symbols, edition/bundle suffixes, bracketed asides,
    Unicode dashes/quotes) breaks HLTB's search the exact same all-or-
    nothing way it breaks IGDB's: "Dragon Age™ Inquisition" (trademark
    symbol) and "DRAGON QUEST XI S: Echoes of an Elusive Age – Definitive
    Edition" (en dash) both find 0 results verbatim, and a confident match
    once cleaned.

    One further trim search_term() itself deliberately does NOT do: a noise
    phrase stripped from mid-name can leave a dangling separator behind
    ("Assassin's Creed IV Black Flag - Gold Edition" -> "... Black Flag -"),
    which IGDB's search tolerates fine (two of search_term()'s own tests
    assert the dash survives) but HLTB's does not: that trailing "-" wins a
    wrong match ("... Black Flag - Aveline DLC", a 0.73h DLC listing) over
    the correct base game, while trimming it off matches the base game
    instead (23.4h, 0.98 similarity). A wrong match is worse
    than no match: it silently attaches another game's completion times.
    """
    text = igdb_match.search_term(name)
    trimmed = re.sub(r"[\s:,.!?;-]+$", "", text).strip()
    return trimmed or text


def _looks_shouted(name: str) -> bool:
    """No lowercase letters at all — the class of name HLTB's search can
    silently choke on (see the ALL_CAPS_FALLBACK note on fetch_hltb_times).
    A genuine acronym title ("XCOM 2") is also all-caps but HLTB's search
    already accepts it verbatim, so this only decides whether a fallback
    retry is worth attempting, never whether the original query is wrong.
    """
    return any(c.isalpha() for c in name) and not any(c.islower() for c in name)


def _title_cased(name: str) -> str:
    """"CHRONO TRIGGER" -> "Chrono Trigger". Deliberately per-word
    str.capitalize() rather than str.title(): title() capitalizes after
    any non-letter, including an apostrophe ("IT'S" -> "It'S")."""
    return " ".join(word.capitalize() for word in name.split())


#: A colon/dash-introduced segment right at the end of the name — the
#: right-most one only, so a real subtitle that happens to come before an
#: edition tag survives (see _without_trailing_subtitle's own docstring).
_TRAILING_SEGMENT_RE = re.compile(r"^(.*\S)\s*[:\-]\s*[^:\-]+$")


def _without_trailing_subtitle(name: str) -> Optional[str]:
    """
    Drop only the right-most colon/dash-introduced segment — "Slay the
    Princess - The Pristine Cut" -> "Slay the Princess": the full name
    finds 0 results on HLTB, while "Slay the Princess" alone finds the
    real listing at 1.0 similarity — HLTB tracks this re-release under
    the base game's own entry, not a separate one.

    Right-most segment only, never the first separator: a name can have a
    real subtitle *and* an edition tag ("Dragon Quest XI S: Echoes of an
    Elusive Age - Definitive Edition") — cutting at the first separator
    would discard "Echoes of an Elusive Age", which is part of the actual
    title, not noise.
    """
    match = _TRAILING_SEGMENT_RE.match(name)
    if not match:
        return None
    stripped = match.group(1).strip()
    return stripped or None


def _fold(name: str) -> str:
    """Lowercase, accents stripped — "ŌKAMI" and "Okami" compare equal.
    HLTB lists the game as "ŌKAMI" (macron over the O); "Okami HD" scores
    only 0.435 similarity against it, low enough that
    only the boundary-prefix fallback below can save the match, and a
    plain .lower() alone doesn't get there — "okami hd" does not start
    with "ōkami" as long as the two O's are different codepoints."""
    text = unicodedata.normalize("NFKD", name)
    return "".join(c for c in text if not unicodedata.combining(c)).strip().lower()


def _is_boundary_prefix_match(name_a: str, name_b: str) -> bool:
    """
    True if the shorter of the two names is a prefix of the longer one,
    ending at a real word boundary — not just more letters. "Wagotabi" is a
    boundary-prefix of "Wagotabi: A Japanese Journey" (boundary ":"), but
    "Doom" is NOT a boundary-prefix of "Doomsday" (the next character
    continues the same word) — accepting that would misattribute a
    completely different game's completion times.
    """
    a, b = _fold(name_a), _fold(name_b)
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if len(shorter) < _HLTB_PREFIX_MIN_LENGTH or not longer.startswith(shorter):
        return False
    rest = longer[len(shorter):]
    return rest == "" or not rest[0].isalnum()


async def fetch_hltb_times(
    game_name: str, *, lane: Lane = Lane.BACKGROUND, timeout: float = 30.0
) -> Optional[dict]:
    """
    Search HLTB by name. Returns None when there's no confident match at
    all — genuinely not listed, or nothing similar enough to trust. Returns
    a dict of hour fields (each possibly None) when there IS a confident
    title match: the game is listed on HLTB, though HLTB itself may not yet
    have any completion times submitted for it — a real, distinct state,
    not the same as "not found" ("MUDANG: Two Hearts" matches HLTB's own
    listing at 0.72 similarity, but every duration field is 0). Collapsing
    that into "not found" tells the user Recheck found nothing, when HLTB
    actually does have the game.

    Deliberately does not catch exceptions from the search itself (a network
    timeout, a scraper break when HLTB changes their page format — the exact
    failure mode that made howlongtobeatpy 1.0.22 return nothing for every
    game, see requirements.txt). Those mean the search never actually
    happened, a different fact from "HLTB has nothing for this game" — the
    caller must not record them the same way: "007 First Light" was once
    stamped as checked with no data from a failed run, then returned real
    hours (16h main) on the very next attempt with nothing else changed —
    a swallowed failure recorded as a permanent absence leaves nothing
    left to ever retry it.

    ALL_CAPS_FALLBACK: a Steam name shouted in full caps ("SCUM", "CARRION",
    "CHRONO TRIGGER") finds 0 results verbatim, the same zero-or-nothing
    failure noise/symbols cause — each matches at 1.0 similarity once
    retried in Title Case. Retried, not sent title-cased up front, because
    a genuine acronym title ("XCOM 2") is also all-caps and already
    matches verbatim; title-casing it first would *weaken* that match
    (0.5 vs. 1.0) rather than fix anything.

    TRAILING_SUBTITLE_FALLBACK: "Slay the Princess - The Pristine Cut"
    finds 0 results verbatim, while "Slay the Princess" alone finds the
    real listing at 1.0 similarity — HLTB tracks this re-release under the
    base game's own entry, not a separate one (search_term()'s own
    trailing-separator trim doesn't help here: "The Pristine Cut" isn't a
    noise phrase it knows to strip). Tried only once the whole name comes
    up empty, same reasoning as the all-caps retry above.
    """
    from howlongtobeatpy import HowLongToBeat

    async def search(name: str):
        return await _guarded_search(
            lambda: HowLongToBeat().async_search(name),
            requests=SEARCH_REQUESTS, lane=lane, timeout=timeout,
        )

    search_name = _hltb_search_term(game_name)
    results = await search(search_name)
    if not results and _looks_shouted(search_name):
        results = await search(_title_cased(search_name))
    if not results:
        trailing_stripped = _without_trailing_subtitle(search_name)
        if trailing_stripped:
            results = await search(trailing_stripped)
    if not results:
        return None
    best = max(results, key=lambda r: r.similarity)
    confident = best.similarity >= 0.7 or (
        best.similarity >= _HLTB_PREFIX_MIN_SIMILARITY
        and _is_boundary_prefix_match(search_name, best.game_name)
    )
    if not confident:
        return None
    return _times_from_entry(best)


def _times_from_entry(entry) -> dict:
    """A howlongtobeatpy result -> our field names, dropping a submitted-
    but-zero value the same as a missing one (0h isn't a real completion
    time). Shared by the automatic search path above and the manual-match
    path below, so both apply the exact same rule.

    hltb_coop: a co-op/multiplayer game (HLTB's game_type "multi") has no
    main_story/main_extra/completionist at all — those are single-player
    categories — its real time sits under coop_time/mp_time instead.
    "Project: Gorgon" (an MMO) has all three single-player fields at 0.0,
    but a real 56.13h under "Co-Op". coop_time is
    preferred when both are present; this app tracks completion for a
    personal library, not competitive-vs-cooperative distinctions."""
    return {
        "hltb_main": entry.main_story if entry.main_story and entry.main_story > 0 else None,
        "hltb_extra": entry.main_extra if entry.main_extra and entry.main_extra > 0 else None,
        "hltb_completionist": entry.completionist if entry.completionist and entry.completionist > 0 else None,
        "hltb_coop": (
            entry.coop_time if entry.coop_time and entry.coop_time > 0
            else (entry.mp_time if entry.mp_time and entry.mp_time > 0 else None)
        ),
    }


async def enrich_game_hltb(
    game: Game, db: Session, *, lane: Lane = Lane.BACKGROUND, timeout: float = 30.0
) -> bool:
    """
    Fetch HLTB data for a game and save it. Returns True when HLTB has
    actual completion-time data to show — False both when there's no
    confident match at all, and when there IS a confident match but no
    hours have been submitted yet. `game.hltb_listed_no_data` records
    which of those two is true, so a caller/UI can tell them apart instead
    of reporting both identically as "not found".

    `hltb_enriched_at` is only stamped once `fetch_hltb_times` returns —
    success or a genuine "nothing confident enough" both reach here, but a
    raised exception does not, so this game's `hltb_enriched_at` stays null
    and the next batch run or on-demand open retries it, instead of
    permanently recording a search failure as "HLTB checked, no data".
    """
    times = await fetch_hltb_times(game.name, lane=lane, timeout=timeout)
    if times is not None:
        game.hltb_main = times.get("hltb_main")
        game.hltb_extra = times.get("hltb_extra")
        game.hltb_completionist = times.get("hltb_completionist")
        game.hltb_coop = times.get("hltb_coop")
        game.hltb_listed_no_data = not any(times.values())
    else:
        game.hltb_listed_no_data = False
    game.hltb_enriched_at = datetime.now(timezone.utc)
    enrichment_state.record_success(game, "hltb")
    db.commit()
    return times is not None and any(times.values())


class HltbUrlError(ValueError):
    """A pasted URL wasn't a resolvable howlongtobeat.com/game/<id> link, or
    the id doesn't resolve to a real HLTB entry."""


_HLTB_ID_RE = re.compile(r"howlongtobeat\.com/game/(\d+)", re.IGNORECASE)


def parse_hltb_id(url: str) -> Optional[str]:
    match = _HLTB_ID_RE.search((url or "").strip())
    return match.group(1) if match else None


async def apply_manual_hltb_match(
    game: Game, db: Session, url: str, *, lane: Lane = Lane.INTERACTIVE, timeout: float = 30.0
) -> Game:
    """
    A human found the real HLTB page themselves — the fallback for a game
    the automatic search/scoring can't place safely, most often a genuine
    alternate title HLTB uses that shares no real text with the storefront
    name. "Sword and Fairy 7" is listed on HLTB as "Sword and Fairy:
    Together Forever" — a search for "Sword and Fairy 7" does
    surface it, but only at 0.667 similarity, below the confidence bar a
    numbered sequel needs to accept safely ("Sword and Fairy 6"/"4"/"2" are
    all separate, real games in the same series a looser bar would risk
    matching instead — a wrong match is worse than no match). Skips
    fetch_hltb_times()'s search and scoring entirely and trusts the pasted
    link at full confidence, the same trust level apply_manual_igdb_match
    gives a pasted IGDB link.
    """
    hltb_id = parse_hltb_id(url)
    if not hltb_id:
        raise HltbUrlError(f"That doesn't look like a howlongtobeat.com/game/... link: {url!r}")
    from howlongtobeatpy import HowLongToBeat

    entry = await _guarded_search(
        lambda: HowLongToBeat().async_search_from_id(hltb_id),
        requests=SEARCH_BY_ID_REQUESTS, lane=lane, timeout=timeout, none_is_failure=False,
    )
    if not entry:
        raise HltbUrlError(f"No HowLongToBeat game found for id {hltb_id!r}")
    times = _times_from_entry(entry)
    game.hltb_main = times.get("hltb_main")
    game.hltb_extra = times.get("hltb_extra")
    game.hltb_completionist = times.get("hltb_completionist")
    game.hltb_coop = times.get("hltb_coop")
    game.hltb_listed_no_data = not any(times.values())
    game.hltb_enriched_at = datetime.now(timezone.utc)
    enrichment_state.record_success(game, "hltb")
    db.commit()
    return game


@router.post("/enrich/{steam_appid}")
async def enrich_hltb_endpoint(steam_appid: int, db: Session = Depends(get_db)):
    game = db.query(Game).filter(Game.steam_appid == steam_appid).first()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    try:
        success = await enrich_game_hltb(game, db)
    except call_policy.HeldBack:
        raise HTTPException(status_code=503, detail="HowLongToBeat is resting or busy right now — try again later.")
    except HltbUnavailable:
        raise HTTPException(status_code=502, detail="HowLongToBeat is unavailable right now — try again in a moment.")
    return {
        "success": success,
        "steam_appid": steam_appid,
        "hltb_main": game.hltb_main,
        "hltb_extra": game.hltb_extra,
        "hltb_completionist": game.hltb_completionist,
    }


@router.post("/enrich-all")
async def enrich_all_hltb(db: Session = Depends(get_db)):
    games = db.query(Game).filter(Game.hltb_enriched_at.is_(None)).limit(30).all()
    results = []
    for game in games:
        try:
            success = await enrich_game_hltb(game, db, lane=Lane.BACKGROUND)
        except (RateLimitTimeout, HltbUnavailable):
            break  # the rest would be held back or fail the same way; keep what was gathered
        results.append({"appid": game.steam_appid, "success": success})
    return {"enriched": len(results), "results": results}
