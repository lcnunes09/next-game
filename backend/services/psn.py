"""
Reading a PlayStation library.

Sony offers no consumer OAuth registration at all — unlike Xbox, there is no
app-registration flow. Access starts from an "npsso" value: a session cookie
the user copies by hand after signing in to PSN in a browser, exchanged by
PSNAWP for the real credentials. Unofficial, so every failure here must stay
non-fatal, exactly like Xbox.

Three findings from the phase-00 spike are baked in below, each confirmed
against a real account rather than assumed from documentation:

1. `PSNAWP.me()` does not perform the real token exchange — confirmed by
   inspecting `authenticator.token_response`, which stayed `None` right after
   it. The exchange is lazy, deferred until the first genuine authenticated
   call. `trophy_summary()` is used here as that first call: cheapest one
   that exists, one request, no pagination.

2. `play_duration` comes back as a Python `timedelta`, not the ISO 8601 string
   ("PT228H56M33S") the platform's own docs describe — PSNAWP parses it
   already. No string parsing needed.

3. Playtime (`title_stats`) and trophies (`trophy_titles`) carry no shared id
   — `title_id` and `np_communication_id` are two separate Sony id
   namespaces for the same game, confirmed against a real account. They only
   join by name, so IGDB's own normaliser is reused here for that join rather
   than a fresh simple lowercase comparison — the same trap that first showed
   up matching Xbox titles to IGDB (trademark symbols, edition suffixes) has
   no reason not to show up here too.

Every real network call is rate-limited by `psn_rate_limit`, not by PSNAWP's
own internal limiter — that one resets to zero on every fresh client, and a
Celery task builds a fresh client on every run.
"""
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

import platforms
from config import get_settings
from services import call_policy, psn_rate_limit, sync_messages
from services.igdb_match import normalise

logger = logging.getLogger(__name__)
settings = get_settings()

#: PSN's own trophy point values — its answer to Xbox gamerscore. Not returned
#: as a per-title number by the API; trophy_titles() gives tier counts, so the
#: points are computed from them here.
TROPHY_POINTS = {"bronze": 15, "silver": 30, "gold": 90, "platinum": 300}


class PSNAuthenticationError(RuntimeError):
    """The npsso is malformed, expired, or otherwise doesn't work."""


class PSNStopped(RuntimeError):
    """Base of the stops that are not a rejected sign-in; routes answer them as temporary."""


class PSNThrottled(PSNStopped):
    """Sony answered 429: it asked the app to slow down. The sign-in is fine."""


class PSNBudgetStopped(PSNStopped):
    """The app's own request budget stopped the sync before Sony was called. The sign-in is fine."""


class PSNUnavailable(PSNStopped):
    """Sony failed to answer (server error, timeout, dropped connection). The sign-in is fine."""


def _classify_fetch_error(
    exc: Exception, sign_in_message: str = sync_messages.PSN_CODE_STOPPED
) -> Optional[Exception]:
    """
    Why a library fetch failed, as an error that says so — or None when the cause is
    not recognised, so the caller re-raises the original instead of guessing.

    Only a rejected sign-in may become PSNAuthenticationError: the daily sync stops on
    that and stays stopped until the user links again, so a slow-down or an outage
    must never be reported as one (specs/platform-call-safety.md, Phase 2).

    How PSNAWP reports each case was read from its source (3.0.3): a 429 raises
    PSNAWPTooManyRequestsError and a 5xx PSNAWPServerError, both carrying only the
    response text (no headers, so no Retry-After); a rejected code or token raises
    PSNAWPAuthenticationError, PSNAWPInvalidTokenError or, for a 401,
    PSNAWPUnauthorizedError. PSNAWP does not retry by itself.
    """
    import requests
    from psnawp_api.core import psnawp_exceptions as px

    if isinstance(exc, psn_rate_limit.PSNRateLimitExceeded):
        return PSNBudgetStopped(sync_messages.PSN_BUDGET_STOPPED)
    if isinstance(exc, psn_rate_limit.PSNRateLimitUnavailable):
        return PSNBudgetStopped(sync_messages.PSN_BUDGET_UNAVAILABLE)
    if isinstance(exc, call_policy.CallBlocked):
        if exc.reason in (call_policy.SYNC_CAP, call_policy.DAILY_CAP):
            return PSNBudgetStopped(sync_messages.PSN_LIMIT_REACHED)
        if exc.reason == call_policy.REDIS_UNAVAILABLE:
            return PSNBudgetStopped(sync_messages.PSN_BUDGET_UNAVAILABLE)
        if exc.reason == call_policy.BREAKER_OPEN:
            return PSNUnavailable(sync_messages.PSN_UNAVAILABLE)
        return PSNThrottled(sync_messages.PSN_THROTTLED)
    if isinstance(exc, px.PSNAWPTooManyRequestsError):
        return PSNThrottled(sync_messages.PSN_THROTTLED)
    if isinstance(exc, (px.PSNAWPServerError, requests.ConnectionError, requests.Timeout)):
        return PSNUnavailable(sync_messages.PSN_UNAVAILABLE)
    if isinstance(exc, (px.PSNAWPAuthenticationError, px.PSNAWPInvalidTokenError, px.PSNAWPUnauthorizedError)):
        # The code expires roughly every 10 days with no silent renewal (confirmed
        # against a real account — Sony's own refresh token lifetime), so this is the
        # expected way for a sign-in to end.
        return PSNAuthenticationError(sign_in_message)
    return None


@dataclass
class PSNTitle:
    """One PlayStation title, normalised into the shape user_game_sources expects."""

    title_id: str
    name: str
    last_played: Optional[datetime] = None
    playtime_minutes: Optional[int] = None
    np_communication_id: Optional[str] = None
    trophies_unlocked: Optional[int] = None
    trophies_total: Optional[int] = None
    points_earned: Optional[int] = None
    points_total: Optional[int] = None
    earned_tiers: Optional[dict[str, int]] = None
    defined_tiers: Optional[dict[str, int]] = None
    #: PSN's own cover art. A fallback for titles IGDB never confidently
    #: matches, the same role Xbox's display_image plays for its own titles —
    #: IGDB's cover is preferred when a match exists, this fills the gap when
    #: one doesn't.
    image_url: Optional[str] = None
    #: Which specific console(s) this title's trophy data reports —
    #: platforms.PS4/PS5/PS3/PS_VITA, from PSNAWP's own title_platform field
    #: (documented there as "platforms this title belongs to" — a cross-gen
    #: title with one shared trophy list can legitimately carry both PS4
    #: and PS5 at once, so this can hold more than one value; see
    #: _PSN_CONSOLE_MAP for why "PSPC" specifically is never included here,
    #: even though PSNAWP reports it — that value describes the trophy
    #: list, not confirmed account evidence). When trophy data has nothing
    #: recognized (an unmatched title, or a PlatformType this app doesn't
    #: know about yet), fetch_library() falls back to title_stats' own
    #: category field (see _console_from_category) — a second signal that
    #: only distinguishes PS4/PS5, not the older consoles. Still empty
    #: after both means the caller falls back to the generic
    #: platforms.PLAYSTATION bucket.
    consoles: frozenset[str] = field(default_factory=frozenset)

    @property
    def completion_pct(self) -> Optional[float]:
        if not self.trophies_total or self.trophies_unlocked is None:
            return None
        return round(self.trophies_unlocked / self.trophies_total * 100, 2)


def _make_client(npsso: str):
    """Every real network call goes through here, so the rate-limit hook is
    guaranteed installed before any client can make one."""
    psn_rate_limit.install_hook(settings.redis_url)
    psn_rate_limit.new_run(settings.redis_url)
    from psnawp_api import PSNAWP

    return PSNAWP(npsso)


def exchange_npsso(npsso: str) -> dict:
    """
    Validate an npsso and force the real token exchange.

    Returns identity plus a real expiry timestamp — not the pre-exchange
    default that `.me()` alone would leave in place — so the account's
    `oauth_expires_at` reflects when the user will actually need to paste a
    fresh value in, not a meaningless "now".
    """
    psnawp = _make_client(npsso)
    try:
        with psn_rate_limit.linking():
            client = psnawp.me()
            client.trophy_summary()  # forces the exchange; cheapest real call that exists
    except Exception as exc:  # noqa: BLE001
        # A code that fails for a reason nobody recognised is still reported as rejected:
        # the user is pasting a fresh one and can try again.
        raise (
            _classify_fetch_error(exc, sign_in_message=sync_messages.PSN_CODE_REJECTED)
            or PSNAuthenticationError(sync_messages.PSN_CODE_REJECTED)
        ) from exc

    authenticator = getattr(psnawp, "authenticator", None)
    expires_at = None
    if authenticator is not None:
        expiry = getattr(authenticator, "refresh_token_expiration_time", None)
        if expiry:
            expires_at = datetime.fromtimestamp(expiry, tz=timezone.utc)

    return {
        "online_id": getattr(client, "online_id", None),
        "account_id": getattr(client, "account_id", None),
        "expires_at": expires_at,
    }


#: Our console constants -> PSNAWP's PlatformType.value strings (confirmed
#: live against the installed psnawp_api: UNKNOWN/PS_VITA->"PSVITA"/PS3/
#: PS4/PS5/PSPC). Deliberately mirrors _PSN_CONSOLE_MAP's own reverse
#: direction rather than sharing one dict, since that map's keys are raw
#: title_platform strings (a data-shape concern) and this one's are our own
#: platform constants (a different axis) — collapsing them would make each
#: harder to read on its own.
_PSN_PLATFORM_TYPE_VALUES = {
    platforms.PS5: "PS5",
    platforms.PS4: "PS4",
    platforms.PS3: "PS3",
    platforms.PS_VITA: "PSVITA",
}


def _parse_rarity_pct(raw) -> Optional[float]:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, str):
        raw = raw.strip().rstrip("%").strip()
    try:
        return round(float(raw), 2)
    except (TypeError, ValueError):
        return None


def _parse_is_rare(raw_rare, rarity_pct: Optional[float]) -> Optional[bool]:
    if isinstance(raw_rare, bool):
        return raw_rare
    if raw_rare is not None:
        val = getattr(raw_rare, "value", raw_rare)
        if isinstance(val, int) and not isinstance(val, bool):
            # PSNAWP TrophyRarity: ULTRA_RARE=0, VERY_RARE=1, RARE=2, COMMON=3
            return val in (0, 1, 2)
    if rarity_pct is not None:
        return rarity_pct < 10.0
    return None


def _extract_trophy_level(summary) -> Optional[int]:
    if summary is None:
        return None
    level = getattr(summary, "trophy_level", None)
    if isinstance(level, int) and not isinstance(level, bool):
        return level
    return None


def fetch_trophy_level(npsso: str) -> Optional[int]:
    """Read the linked account's PSN trophy level from trophy_summary()."""
    psnawp = _make_client(npsso)
    try:
        summary = psnawp.me().trophy_summary()
        return _extract_trophy_level(summary)
    except Exception:  # noqa: BLE001
        logger.warning("PSN: trophy level fetch failed", exc_info=True)
        return None


def fetch_trophy_groups_summary(npsso: str, np_communication_id: str, console: str) -> dict[str, str] | None:
    """Return {trophy_group_id: trophy_group_name} for one title, or None on failure."""
    from psnawp_api.models.trophies.trophy_constants import PlatformType

    platform_value = _PSN_PLATFORM_TYPE_VALUES.get(console)
    if platform_value is None:
        return None

    psnawp = _make_client(npsso)
    try:
        summary = psnawp.me().trophy_groups_summary(np_communication_id, PlatformType(platform_value))
        groups = getattr(summary, "trophy_groups", None) or ()
        return {
            str(gid): str(name)
            for g in groups
            if (gid := getattr(g, "trophy_group_id", None)) is not None
            and (name := getattr(g, "trophy_group_name", None))
        }
    except Exception:  # noqa: BLE001
        logger.warning("PSN: trophy groups summary fetch failed for %s", np_communication_id, exc_info=True)
        return None


def fetch_trophy_detail(npsso: str, np_communication_id: str, console: str) -> list[dict] | None:
    """
    Every individual trophy for one title — name, description, earned
    state/timestamp, and which trophy group it belongs to. Trophy groups
    are the one signal any of this app's platform APIs actually expose
    tying a specific piece of content to an achievement/trophy: "default"
    is the base game, "001"/"002"/... are a specific DLC/expansion's own
    group (see UserGameAchievement.trophy_group_id).

    include_progress=True doubles PSNAWP's own request count per page (a
    second internal call for progress/earned data), and trophy_group_id=
    "all" walks every DLC/expansion group in one call — real cost against
    this app's already-tight self-imposed PSN budget (services/
    psn_rate_limit.py), which is exactly why this is fetched lazily for one
    game at a time (services/achievement_detail.py) rather than backfilled
    for a whole library.

    Returns None on any failure (expired npsso, an unrecognized console, a
    title with no trophy data at all) — callers should proceed without
    detail rather than treat this as fatal.
    """
    from psnawp_api.models.trophies.trophy_constants import PlatformType

    platform_value = _PSN_PLATFORM_TYPE_VALUES.get(console)
    if platform_value is None:
        return None

    psnawp = _make_client(npsso)
    try:
        client = psnawp.me()
        trophies = client.trophies(
            np_communication_id,
            PlatformType(platform_value),
            include_progress=True,
            trophy_group_id="all",
        )
        entries = []
        for t in trophies:
            trophy_id = getattr(t, "trophy_id", None)
            if trophy_id is None:
                continue
            trophy_type = getattr(t, "trophy_type", None)
            trophy_type_val = getattr(trophy_type, "value", None)
            trophy_group_id = getattr(t, "trophy_group_id", None)
            rarity_pct = _parse_rarity_pct(getattr(t, "trophy_earned_rate", None))
            is_rare = _parse_is_rare(getattr(t, "trophy_rare", None), rarity_pct)
            is_base_game = (
                trophy_group_id == "default"
                if isinstance(trophy_group_id, str) and trophy_group_id
                else None
            )
            entries.append({
                "external_key": str(trophy_id),
                "name": getattr(t, "trophy_name", None),
                "description": getattr(t, "trophy_detail", None),
                "unlocked": bool(getattr(t, "earned", False)),
                "unlocked_at": getattr(t, "earned_date_time", None),
                "trophy_group_id": trophy_group_id,
                # trophy_type is PSNAWP's own TrophyType enum (bronze/silver/
                # gold/platinum) — stored as its plain string value so a
                # Platinum row can be identified later without importing
                # PSNAWP's enum outside this module.
                "trophy_type": trophy_type_val,
                "rarity_pct": rarity_pct,
                "points": TROPHY_POINTS.get(trophy_type_val),
                "is_rare": is_rare,
                "is_base_game": is_base_game,
                "set_id": trophy_group_id,
                "set_name": None,
                "icon_url": getattr(t, "trophy_icon_url", None),
            })
        return entries
    except Exception:  # noqa: BLE001 — any of PSNAWP's several failure modes
        logger.warning("PSN: trophy detail fetch failed for %s", np_communication_id, exc_info=True)
        return None


#: Edition/version wording PSN's trophy-list naming sometimes carries that
#: the matching title_stats entry for the very same purchase doesn't —
#: confirmed on a real account: title_stats reported "DEATH STRANDING™"
#: (playtime, no trophy data) while trophy_titles separately reported
#: "Death Stranding: Director's Cut" (trophy data, no playtime) for what was
#: one PS5 purchase. `normalise()` deliberately leaves this wording alone —
#: it's shared with IGDB catalog matching, where an edition can legitimately
#: be its own distinct entry — but here there is no catalog search: this is
#: only correlating two of Sony's own API views of one account's one
#: purchase, so stripping it is safe in a way it isn't for IGDB search.
#: Applied to `normalise()`'s own output, where punctuation is already gone
#: — "Director's Cut" survives normalise() as "director s cut" (the
#: apostrophe becomes a word-splitting space like any other stripped
#: symbol), not "director's cut".
_EDITION_SUFFIX = re.compile(
    r"\s*\b(director s cut|definitive edition|complete edition|"
    r"ultimate edition|enhanced edition|game of the year edition|"
    r"goty edition)\b\s*$",
)


def _strip_edition_suffix(normalised_name: str) -> str:
    return _EDITION_SUFFIX.sub("", normalised_name).strip()


def fetch_library(npsso: str, limit: Optional[int] = None) -> dict:
    """
    Every played title with playtime, joined against trophy data by name.

    `limit` exists for tests and manual verification — production calls leave
    it unset, since a user-triggered sync should see their whole library, not
    a capped sample the way the spike deliberately did.
    """
    psnawp = _make_client(npsso)
    try:
        client = psnawp.me()
        played = list(client.title_stats(limit=limit))
        trophy_titles = list(client.trophy_titles(limit=limit))
    except Exception as exc:  # noqa: BLE001
        classified = _classify_fetch_error(exc)
        if classified is None:
            raise  # unknown: recorded as a failed sync, never as an expired code
        raise classified from exc

    trophy_level = None
    try:
        trophy_level = _extract_trophy_level(client.trophy_summary())
    except Exception as exc:  # noqa: BLE001
        classified = _classify_fetch_error(exc)
        if classified is not None:
            raise classified from exc
        logger.warning("PSN: trophy level fetch failed during library sync", exc_info=True)

    trophies_by_name = {normalise(getattr(t, "title_name", "") or ""): t for t in trophy_titles}
    # Fallback pass only — an edition-stripped key that collides with a
    # trophy title already reachable by its exact name would just overwrite
    # itself with the same object here, so this never introduces a match the
    # exact pass wouldn't also have found for that trophy title.
    trophies_by_stripped_name = {
        _strip_edition_suffix(k): t for k, t in trophies_by_name.items()
    }

    # Sony's own catalog can list what a player considers one game under two
    # title_stats entries — a demo alongside the full release, most plausibly,
    # confirmed on a real account: same name apart from case, one at 0
    # playtime, both mapping to the exact same trophy list. Grouping by which
    # trophy list a title matches — not by name alone — is the signal: two
    # entries sharing one trophy list are one game in Sony's own trophy
    # system, whatever separate title_ids they carry. Two entries merely
    # sharing a similar *name* stay separate, the same caution the Steam
    # merge guard uses for a base game vs. its Definitive Edition.
    groups: dict[int, list] = {}
    matched_trophy_ids: set[int] = set()
    for p in played:
        name_key = normalise(getattr(p, "name", "") or "")
        match = trophies_by_name.get(name_key) or trophies_by_stripped_name.get(
            _strip_edition_suffix(name_key)
        )
        if match is not None:
            matched_trophy_ids.add(id(match))
        groups.setdefault(id(match) if match is not None else id(p), []).append((p, match))

    def minutes_of(p) -> Optional[int]:
        duration = getattr(p, "play_duration", None)
        return round(duration.total_seconds() / 60) if duration is not None else None

    titles = []
    for group in groups.values():
        entries = [p for p, _ in group]
        match = group[0][1]

        # The entry with the most playtime is the real one to identify the
        # game by; a 0-minute demo entry's own name/id is otherwise noise.
        primary = max(entries, key=lambda p: minutes_of(p) or -1)
        all_minutes = [m for m in (minutes_of(p) for p in entries) if m is not None]
        all_last_played = [lp for lp in (getattr(p, "last_played_date_time", None) for p in entries) if lp]

        title = PSNTitle(
            title_id=str(getattr(primary, "title_id", "") or ""),
            name=getattr(primary, "name", "") or "",
            last_played=max(all_last_played) if all_last_played else None,
            playtime_minutes=max(all_minutes) if all_minutes else None,
            image_url=getattr(primary, "image_url", None),
        )
        if match is not None:
            _apply_trophies(title, match)
        if not title.consoles:
            title.consoles = _console_from_category(primary)
        titles.append(title)

    unmatched_trophy_titles = [t for t in trophy_titles if id(t) not in matched_trophy_ids]
    for t in unmatched_trophy_titles:
        # A game with trophy progress that didn't come back in the played-titles
        # sample (different pagination order, or genuinely never reports
        # playtime) is still worth importing — trophies alone are real evidence
        # of ownership and engagement.
        title = PSNTitle(
            title_id="",
            name=getattr(t, "title_name", "") or "",
            image_url=getattr(t, "title_icon_url", None),
        )
        _apply_trophies(title, t)
        if title.name:
            titles.append(title)

    logger.info(
        "PSN: %d played title(s), %d trophy title(s), %d unmatched trophy title(s) added separately",
        len(played), len(trophy_titles), len(unmatched_trophy_titles),
    )
    return {"titles": titles, "trophy_level": trophy_level}


#: PSNAWP's own PlatformType.value strings -> our platform constants. Not
#: every PlatformType maps to something this app tracks yet (UNKNOWN has no
#: sensible mapping); an unrecognized value is simply dropped rather than
#: raising, so a future PSNAWP release adding a new console doesn't break
#: sync — it just falls back to the generic PLAYSTATION bucket for that
#: title until this map is updated.
#:
#: Deliberately excludes "PSPC": PSNAWP's own docstring defines
#: title_platform as "platforms this title belongs to" — metadata about
#: the trophy list itself, not confirmed evidence of which platform the
#: account actually played on. Ghost of Tsushima, Marvel's Spider-Man 2,
#: and God of War Ragnarök can all report "PSPC" purely because Sony
#: unifies the PS5 and PC versions under one shared trophy list — not
#: because the account has ever touched the PC release.
#: A PC copy can still be recorded manually (see GameDetailModal's "+ Add
#: another copy"), which is real user-confirmed evidence; PSN sync just
#: can't derive it from this field.
_PSN_CONSOLE_MAP = {
    "PS5": platforms.PS5,
    "PS4": platforms.PS4,
    "PS3": platforms.PS3,
    "PSVITA": platforms.PS_VITA,
}


def _consoles_from_trophy_title(trophy_title) -> frozenset[str]:
    raw = getattr(trophy_title, "title_platform", None) or ()
    return frozenset(
        _PSN_CONSOLE_MAP[value]
        for p in raw
        if (value := getattr(p, "value", p)) in _PSN_CONSOLE_MAP
    )


def _apply_trophies(title: PSNTitle, trophy_title) -> None:
    title.consoles = _consoles_from_trophy_title(trophy_title)

    earned = getattr(trophy_title, "earned_trophies", None)
    defined = getattr(trophy_title, "defined_trophies", None)
    if earned is None or defined is None:
        return

    def tally(tiers) -> tuple[int, int, dict[str, int]]:
        # `tiers` (earned_trophies/defined_trophies) may be a dataclass-like
        # object with real attributes or a plain dict — handled with an
        # explicit isinstance branch rather than `getattr(...) or
        # tiers.get(...)`, which happens to be correct too (getattr never
        # matches a dict's keys, so it always falls through to .get() for a
        # real dict) but relies on that interaction to be obvious on a read.
        get = tiers.get if isinstance(tiers, dict) else lambda k, d=0: getattr(tiers, k, d)
        count = 0
        points = 0
        counts: dict[str, int] = {}
        for tier, value in TROPHY_POINTS.items():
            n = int(get(tier, 0) or 0)
            counts[tier] = n
            count += n
            points += n * value
        return count, points, counts

    title.trophies_unlocked, title.points_earned, title.earned_tiers = tally(earned)
    title.trophies_total, title.points_total, title.defined_tiers = tally(defined)
    title.np_communication_id = getattr(trophy_title, "np_communication_id", None)


#: title_stats()'s own PlatformCategory.value strings -> our platform
#: constants. A second, independent per-title console signal — distinct
#: from trophy data's title_platform above — that only distinguishes PS4
#: from PS5 (Sony reports nothing finer here), used as a fallback when a
#: played title has no trophy match at all, or a matched one reported
#: nothing recognized (see PSNTitle.consoles's docstring).
_PSN_CATEGORY_MAP = {
    "ps4_game": platforms.PS4,
    "ps5_native_game": platforms.PS5,
}


def _console_from_category(stats) -> frozenset[str]:
    category = getattr(stats, "category", None)
    value = getattr(category, "value", category)
    console = _PSN_CATEGORY_MAP.get(value)
    return frozenset({console}) if console else frozenset()
