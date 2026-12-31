"""
Reading an Xbox library.

Microsoft publishes no consumer API for this — the official Xbox Services API is
service-to-service and scoped to studios shipping a title. This uses the OAuth2
+ XSTS handshake that xbox-webapi implements, against the same endpoints the
Xbox app itself calls. Unofficial, and it can break when Microsoft changes
something, so every failure here must stay non-fatal: a broken Xbox sync must
never take down Steam or the app.

Three findings from the phase-00 spike are baked in below. Each produced
confidently wrong data before it was understood, and none of them fail loudly:

1. `Win32` in a title's `devices` means the Xbox app merely *noticed* a Windows
   game running. It records a launch date but no playtime, and on a real account
   every one of them was a Steam game the user already owned. Skipped entirely.

2. titlehub's `achievement` decoration is empty for most titles — 4 of 35 on the
   test account. The achievements service has the real data.

3. That service pages at 32 records by default and the truncated response is
   well-formed. A game with 46 achievements reports "32/32 = 100%". maxItems is
   mandatory, not an optimisation.
"""
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Optional

from config import get_settings
from services import call_guard, call_policy, fetch_log, http_identity, sync_messages

logger = logging.getLogger(__name__)
settings = get_settings()

ACHIEVEMENTS_URL = "https://achievements.xboxlive.com"

#: Comfortably above the largest observed real achievement list (164).
#: Responses are still checked against pagingInfo.
ACHIEVEMENT_PAGE_SIZE = 500

#: Titles the Xbox app detected running on Windows rather than Xbox titles the
#: user owns. See finding 1 above.
DETECTED_WINDOWS_DEVICE = "Win32"


class XboxNotConfigured(RuntimeError):
    """No Microsoft app registration — Xbox is optional and simply unavailable."""


class XboxAuthExpired(RuntimeError):
    """The refresh token no longer works; the user must link the account again."""


@dataclass
class XboxTitle:
    """One Xbox title, normalised into the shape user_game_sources expects."""

    title_id: str
    name: str
    devices: list[str] = field(default_factory=list)
    last_played: Optional[datetime] = None
    playtime_minutes: Optional[int] = None
    achievements_unlocked: Optional[int] = None
    achievements_total: Optional[int] = None
    gamerscore: Optional[int] = None
    gamerscore_total: Optional[int] = None
    genres: list[str] = field(default_factory=list)
    release_year: Optional[int] = None
    display_image: Optional[str] = None
    # Per-achievement detail (name/description/unlock state) — unlike Steam
    # and PSN, Xbox's own achievements call already returns this for free
    # alongside the counts, so it's captured here during the normal sync
    # rather than needing a separate on-demand fetch. See
    # services/achievement_detail.py.
    achievement_entries: list[dict] = field(default_factory=list)

    @property
    def completion_pct(self) -> Optional[float]:
        if not self.achievements_total:
            return None
        return round(self.achievements_unlocked / self.achievements_total * 100, 2)

    @property
    def is_detected_windows_game(self) -> bool:
        """True when the Xbox app merely saw this running on Windows."""
        return DETECTED_WINDOWS_DEVICE in (self.devices or [])


# ── Authentication ────────────────────────────────────────────────────────────


def _auth_manager(session):
    from xbox.webapi.authentication.manager import AuthenticationManager

    return AuthenticationManager(
        session,
        settings.xbox_client_id,
        settings.xbox_client_secret,
        settings.xbox_redirect_uri,
    )


def authorization_url() -> str:
    """Where to send the user to authorise NextGame against their account."""
    require_configured()
    from xbox.webapi.common.signed_session import SignedSession

    # generate_authorization_url() only formats a URL; no request is made, so
    # the session never has to be opened.
    return _auth_manager(SignedSession()).generate_authorization_url()


async def exchange_code(code: str) -> tuple[str, Optional[datetime]]:
    """
    Trade an authorisation code for a token set.

    Returns the serialised tokens to store and when the access token expires.
    The refresh token inside is what lets a background sync run later without
    the user signing in again.
    """
    require_configured()
    from xbox.webapi.common.signed_session import SignedSession

    async with SignedSession() as session:
        auth_mgr = _auth_manager(session)
        await auth_mgr.request_tokens(code)
        return auth_mgr.oauth.model_dump_json(), _expiry_of(auth_mgr.oauth)


def _expiry_of(oauth) -> Optional[datetime]:
    for attr in ("issued", "expires_in"):
        if not hasattr(oauth, attr):
            return None
    try:
        return oauth.issued + timedelta(seconds=int(oauth.expires_in))
    except Exception:  # noqa: BLE001 — expiry is a nicety, not worth failing over
        return None


#: What the shared call rules raise. Never swallowed as "this title has no data".
GUARD_ERRORS = (call_policy.CallBlocked, call_guard.CallRejected, call_guard.CallFailed)

#: Reason given when attempts ran out on server errors (the other reasons come from call_policy).
STOPPED_FAILED = "failed"


def guard_session(client, budget, redis_url, **hooks) -> None:
    """
    Send every request this client makes through the shared call rules.

    xbox-webapi funnels each API request through `client.session.request`, so
    replacing it on this one client covers the typed providers and our own raw
    requests alike, without patching the library for the whole process.
    Token refreshes use a different session and are not affected.
    """
    original = client.session.request

    async def guarded(method, url, **kwargs):
        kwargs["headers"] = {**http_identity.headers(), **(kwargs.get("headers") or {})}
        return await call_guard.guarded_call_async(
            redis_url, budget, lambda: original(method, url, **kwargs), **hooks
        )

    client.session.request = guarded


def stop_outcome(reason: str) -> tuple[str, str]:
    """The task result code and the message shown for a stop. None of these is a sign-in failure."""
    if reason in (call_policy.SYNC_CAP, call_policy.DAILY_CAP):
        return "limit_reached", sync_messages.XBOX_LIMIT_REACHED
    if reason in (call_policy.PAUSED, call_policy.THROTTLED, call_policy.BREAKER_OPEN):
        return "throttled", sync_messages.XBOX_THROTTLED
    return "unavailable", sync_messages.XBOX_UNAVAILABLE


async def auth_errors_as_expired(awaitable):
    """A sign-in the service rejected is an expired authorisation; every other stop passes through."""
    try:
        return await awaitable
    except call_guard.CallRejected as exc:
        raise XboxAuthExpired(sync_messages.XBOX_AUTH_EXPIRED) from exc


async def _with_client(oauth_token: str, work, *, guarded: bool = True):
    """
    Run `work(client)` against an authenticated Xbox client.

    Tokens are refreshed first and the refreshed set is returned alongside the
    result, so the caller can persist it — Microsoft rotates refresh tokens, and
    keeping a stale one means the next sync fails for no visible reason.
    """
    require_configured()
    from xbox.webapi.api.client import XboxLiveClient
    from xbox.webapi.authentication.models import OAuth2TokenResponse
    from xbox.webapi.common.signed_session import SignedSession

    async with SignedSession() as session:
        auth_mgr = _auth_manager(session)
        try:
            auth_mgr.oauth = OAuth2TokenResponse.model_validate_json(oauth_token)
            await auth_mgr.refresh_tokens()
        except Exception as exc:  # noqa: BLE001
            raise XboxAuthExpired(sync_messages.XBOX_AUTH_EXPIRED) from exc

        client = XboxLiveClient(auth_mgr)
        if guarded:
            redis_url = get_settings().redis_url
            guard_session(client, call_policy.CallBudget(redis_url, "xbox"), redis_url)
        result = await auth_errors_as_expired(work(client))
        return result, auth_mgr.oauth.model_dump_json(), _expiry_of(auth_mgr.oauth)


async def fetch_profile(oauth_token: str) -> tuple[dict, str, Optional[datetime]]:
    """
    The signed-in XUID and gamertag, for naming the linked account.

    The gamertag is a nicety: if the profile call fails the link should still
    succeed, because the XUID is the part that identifies the account.
    """
    async def work(client):
        xuid = str(client.xuid)
        return {"xuid": xuid, "gamertag": await _gamertag(client, xuid)}

    # Linking is one profile request the person just started by signing in, and the
    # sign-in check still runs. It stays outside the caps so a rest after a slow-down
    # cannot make linking fail with a generic error.
    return await _with_client(oauth_token, work, guarded=False)


async def fetch_library(
    oauth_token: str, fetched_at: Optional[dict[str, datetime]] = None
) -> tuple[dict, str, Optional[datetime]]:
    """
    Every Xbox title the account has played, with playtime and achievements.

    Windows-detected titles are dropped before any per-title request is made —
    they carry no playtime and duplicate games the user already owns on Steam,
    so fetching their achievements would be wasted calls as well as wrong data.
    """
    async def work(client):
        return await collect_library(client, fetched_at or {})

    return await _with_client(oauth_token, work)


async def collect_library(client, fetched_at: dict[str, datetime]) -> dict:
    """
    Read the title list, then playtime and achievements one title at a time.

    Titles never read come first, then the longest ago (services/fetch_log.py),
    so a run stopped by a cap or a slow-down is continued by the next one. A
    stop ends the loop: every title stays in the result, and the snapshot says
    why it stopped and which titles were read in full.
    """
    from xbox.webapi.api.provider.titlehub.models import TitleFields

    xuid = str(client.xuid)
    gamertag = await _gamertag(client, xuid)
    response = await client.titlehub.get_title_history(
        xuid,
        fields=[
            TitleFields.ACHIEVEMENT,
            TitleFields.DETAIL,
            TitleFields.SERVICE_CONFIG_ID,
            TitleFields.IMAGE,
        ],
        max_items=1000,
    )
    titles = playable_titles([parse_title(t) for t in response.titles])
    logger.info("Xbox: %d playable title(s) after filtering", len(titles))

    stopped: Optional[str] = None
    fetched_ids: list[str] = []
    for title, raw in fetch_log.resume_order(
        _pair(titles, response.titles), fetched_at, key=lambda pair: pair[0].title_id
    ):
        try:
            await _decorate(client, xuid, title, raw)
        except call_policy.CallBlocked as exc:
            stopped = exc.reason
            break
        except call_guard.CallFailed:
            stopped = STOPPED_FAILED
            break
        fetched_ids.append(title.title_id)
    if stopped:
        logger.info("Xbox: stopped early (%s) after %d of %d title(s)", stopped, len(fetched_ids), len(titles))
    return {"titles": titles, "gamertag": gamertag, "xuid": xuid, "stopped": stopped, "fetched_ids": fetched_ids}


async def _gamertag(client, xuid: str) -> Optional[str]:
    """Best-effort display name. A sync must not fail over a cosmetic lookup."""
    try:
        response = await client.profile.get_profile_by_xuid(xuid)
        for user in response.profile_users:
            for setting in user.settings:
                if setting.id in ("Gamertag", "ModernGamertag"):
                    return setting.value
    except GUARD_ERRORS:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.debug("Xbox: gamertag lookup failed (%s)", type(exc).__name__)
    return None


def _pair(titles: list[XboxTitle], raws) -> list[tuple[XboxTitle, Any]]:
    by_id = {str(getattr(r, "title_id", "")): r for r in raws}
    return [(t, by_id.get(t.title_id)) for t in titles]


async def _decorate(client, xuid: str, title: XboxTitle, raw) -> None:
    """
    Add playtime and achievements to one title.

    Both are best-effort: a title that reports neither is still a game the user
    played, and one failing lookup must not abandon the whole sync.
    """
    scid = getattr(raw, "service_config_id", None) if raw is not None else None

    if scid:
        try:
            stats = await client.userstats.get_stats(xuid, scid)
            title.playtime_minutes = _minutes_from(stats)
        except GUARD_ERRORS:
            raise
        except Exception as exc:  # noqa: BLE001 — a title without the stat 404s
            logger.debug("Xbox: no playtime for %s (%s)", title.name, type(exc).__name__)

    try:
        response = await client.session.get(
            f"{ACHIEVEMENTS_URL}/users/xuid({xuid})/achievements",
            params={"titleId": title.title_id, "maxItems": ACHIEVEMENT_PAGE_SIZE},
            headers=client.achievements.HEADERS_GAME_PROGRESS,
        )
        payload = response.json()
        counts = parse_achievements(payload, title.name)
        if counts["achievements_total"]:
            title.achievements_unlocked = counts["achievements_unlocked"]
            title.achievements_total = counts["achievements_total"]
            title.gamerscore = counts["gamerscore"]
            title.gamerscore_total = counts["gamerscore_total"]
            title.achievement_entries = parse_achievement_entries(payload)
    except GUARD_ERRORS:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.debug("Xbox: no achievements for %s (%s)", title.name, type(exc).__name__)


def _minutes_from(stats) -> Optional[int]:
    for group in getattr(stats, "statlistscollection", []) or []:
        for stat in getattr(group, "stats", []) or []:
            value = getattr(stat, "value", None)
            if value not in (None, "", "0") and str(value).isdigit():
                return int(value)
    return None


def require_configured() -> None:
    problem = settings.xbox_config_problem
    if problem:
        raise XboxNotConfigured(problem)


def _gamerscore(achievement: dict) -> int:
    for reward in achievement.get("rewards") or []:
        if reward.get("type") == "Gamerscore" and str(reward.get("value", "")).isdigit():
            return int(reward["value"])
    return 0


def parse_achievements(payload: dict, title_name: str = "") -> dict[str, int]:
    """
    Turn an achievements response into unlocked/total counts.

    Logs loudly when the response is short of what pagingInfo claims, because
    that truncation is silent and produces a plausible wrong percentage.
    """
    achievements = payload.get("achievements") or []
    claimed_total = (payload.get("pagingInfo") or {}).get("totalRecords", len(achievements))
    if len(achievements) < claimed_total:
        logger.warning(
            "Xbox achievements truncated for %s: got %d of %d — raise maxItems",
            title_name or "title",
            len(achievements),
            claimed_total,
        )

    unlocked = [a for a in achievements if a.get("progressState") == "Achieved"]
    return {
        "achievements_unlocked": len(unlocked),
        "achievements_total": len(achievements),
        "gamerscore": sum(_gamerscore(a) for a in unlocked),
        "gamerscore_total": sum(_gamerscore(a) for a in achievements),
    }


def _parse_xbox_rarity(raw_rarity: Any) -> tuple[Optional[float], Optional[bool]]:
    if not isinstance(raw_rarity, dict):
        return None, None
    pct: Optional[float] = None
    raw_pct = raw_rarity.get("currentPercentage")
    if raw_pct is not None and not isinstance(raw_pct, bool):
        try:
            pct = round(float(raw_pct), 2)
        except (TypeError, ValueError):
            pct = None
    category = raw_rarity.get("currentCategory")
    is_rare: Optional[bool]
    if isinstance(category, str) and category.strip():
        is_rare = category.strip().lower() == "rare" or (pct is not None and pct < 10.0)
    elif pct is not None:
        is_rare = pct < 10.0
    else:
        is_rare = None
    return pct, is_rare


def _parse_xbox_icon_url(media_assets: Any) -> Optional[str]:
    if not isinstance(media_assets, list):
        return None
    fallback: Optional[str] = None
    for asset in media_assets:
        if not isinstance(asset, dict):
            continue
        url = asset.get("url")
        if not isinstance(url, str) or not url:
            continue
        if asset.get("type") == "Icon":
            return url
        if fallback is None:
            fallback = url
    return fallback


def parse_achievement_entries(payload: dict) -> list[dict]:
    """
    Per-achievement detail — name, description, unlock state, rarity,
    Gamerscore points, and icon URL — from the same achievements response
    parse_achievements above only counts. The raw JSON here is camelCase
    (this call reads response.json() directly, not through xbox-webapi's
    typed/aliased model), confirmed against the vendored xbox.webapi
    Achievement model's field set: name, description, lockedDescription,
    progressState, progression.timeUnlocked, rarity, rewards, mediaAssets.
    """
    entries = []
    for a in payload.get("achievements") or []:
        if not isinstance(a, dict):
            continue
        achievement_id = a.get("id")
        if not achievement_id:
            continue
        unlocked = a.get("progressState") == "Achieved"
        progression = a.get("progression") or {}
        unlocked_at_raw = progression.get("timeUnlocked") if isinstance(progression, dict) else None
        unlocked_at = None
        if unlocked and unlocked_at_raw:
            try:
                unlocked_at = datetime.fromisoformat(str(unlocked_at_raw).replace("Z", "+00:00"))
            except ValueError:
                unlocked_at = None
        rarity_pct, is_rare = _parse_xbox_rarity(a.get("rarity"))
        entries.append({
            "external_key": str(achievement_id),
            "name": a.get("name"),
            # The locked description is the one worth showing for a still-
            # locked achievement (exactly the case a nudge cites); an
            # unlocked one falls back to it too when Xbox gives no separate
            # unlocked-state description.
            "description": a.get("description") or a.get("lockedDescription"),
            "unlocked": unlocked,
            "unlocked_at": unlocked_at,
            "rarity_pct": rarity_pct,
            "is_rare": is_rare,
            "points": _gamerscore(a),
            "icon_url": _parse_xbox_icon_url(a.get("mediaAssets")),
        })
    return entries


def parse_title(raw: Any) -> XboxTitle:
    """Normalise one titlehub entry. Accepts the pydantic model or a plain dict."""
    def get(obj, name, default=None):
        if isinstance(obj, dict):
            return obj.get(name, default)
        return getattr(obj, name, default)

    history = get(raw, "title_history") or get(raw, "titleHistory")
    detail = get(raw, "detail")
    release = get(detail, "release_date") or get(detail, "releaseDate") if detail else None

    return XboxTitle(
        title_id=str(get(raw, "title_id") or get(raw, "titleId") or ""),
        name=get(raw, "name") or "",
        devices=list(get(raw, "devices") or []),
        last_played=get(history, "last_time_played") or get(history, "lastTimePlayed") if history else None,
        genres=list(get(detail, "genres") or []) if detail else [],
        release_year=release.year if isinstance(release, datetime) else None,
        display_image=get(raw, "display_image") or get(raw, "displayImage"),
    )


def playable_titles(titles: list[XboxTitle]) -> list[XboxTitle]:
    """
    Drop the Windows games the Xbox app merely detected.

    On the test account this removed 11 titles, every one of which was already
    in the user's Steam library with real playtime Steam knows and Xbox does
    not. Keeping them would create duplicate entries with no playtime.
    """
    kept, dropped = [], []
    for title in titles:
        (dropped if title.is_detected_windows_game else kept).append(title)
    if dropped:
        logger.info(
            "Xbox sync skipped %d Windows-detected title(s): %s",
            len(dropped),
            ", ".join(t.name for t in dropped[:5]),
        )
    return kept
