"""`next-game debug xbox-mythic`: asks Xbox which fields its achievement data
carries for Mythic Achievements, and prints only field names and counts.

Background: Xbox's Mythic Achievement (announced September 2026) is a whole-game
status, earned by unlocking every original achievement of a game. The app's sync
reads no such field today, so the year wrap-up cannot count it. Public write-ups
(see docs/platforms.md) say the data lives in an achievement "group" block that
needs a newer version of the achievements call, and in the title history. This
check asks for exactly those replies for a few of your games, so you can see
what Xbox really sends to this app before anything is built on it.

It only reads. The one thing it keeps is the refreshed Xbox sign-in: Microsoft
replaces the saved sign-in each time it is used, so dropping the new one would
make the next sync fail, exactly as the normal sync keeps it. Output never holds
game or achievement names, ids, the gamertag, tokens or raw replies, so it is
safe to paste back.
"""
from __future__ import annotations

import asyncio
import logging
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

from sqlalchemy.orm import Session

import platforms
from models import PlatformAccount
from services import sync_state, xbox

logger = logging.getLogger(__name__)

HUB_URL = "https://titlehub.xboxlive.com"
#: The achievements call version that returns achievement groups. The sync uses
#: version 2, which has none.
GROUPS_CONTRACT = "6"
GAMES_TO_ASK = 5
#: Seconds before each ask to Xbox's achievements service.
PAUSE_SECONDS = 1.5
PAGE_SIZE = 500

NO_ACCOUNT = "No Xbox account is linked. Link it in Settings first."
NO_SIGN_IN = "The saved Xbox sign-in is missing. Use Reconnect Xbox in Settings, then run this again."
SIGN_IN_STOPPED = "Xbox no longer accepts the saved sign-in. Use Reconnect Xbox in Settings, then run this again."
NOT_CONFIGURED = "Xbox is not set up in this app (no Microsoft app is registered), so there is nothing to ask."
SYNC_RUNNING = "An Xbox sync is running right now. Run this again when it has finished."
NOT_REACHED = "Xbox could not be reached just now. Try again in a moment."

#: A field is worth its values being counted when its name says so.
_VALUE_WORDS = ("tier", "rarity", "category", "mythic")
#: Value text that is safe to print: one short plain word. Anything else is
#: counted as "(other text)" so a name can never leak through a value.
_SAFE_WORD = re.compile(r"^[A-Za-z]{1,24}$")
OTHER_TEXT = "(other text)"


@dataclass
class Reply:
    status: Optional[int]
    body: Any = None


Fetch = Callable[..., Awaitable[Reply]]
Pause = Callable[[float], Awaitable[None]]


@dataclass
class MythicField:
    path: str
    present: int = 0
    set: int = 0


def _is_set(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() not in ("", "false", "0", "no", "none", "null")
    if isinstance(value, (list, dict)):
        return len(value) > 0
    return False


def _find_mythic_fields(node: Any, path: str, found: dict[str, MythicField]) -> None:
    """Every key with 'mythic' in its name, at any depth, by its path (list
    positions collapsed to []): how often it appears and how often it is set."""
    if isinstance(node, dict):
        for key, value in node.items():
            child = f"{path}.{key}" if path else str(key)
            if "mythic" in str(key).lower():
                entry = found.setdefault(child, MythicField(child))
                entry.present += 1
                entry.set += 1 if _is_set(value) else 0
            _find_mythic_fields(value, child, found)
    elif isinstance(node, list):
        for item in node:
            _find_mythic_fields(item, f"{path}[]", found)


def _safe_text(value: Any, own_names: frozenset[str] = frozenset()) -> str:
    """A short label may be printed; anything else, and any word that is the
    record's own name or a game name (a one-word title), is hidden."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str) and _SAFE_WORD.match(value) and value.lower() not in own_names:
        return value
    return OTHER_TEXT


def _own_names(record: dict) -> frozenset[str]:
    """Lower-cased names a record carries (its own and its game's), so a value
    that merely repeats one is never printed."""
    names: set[str] = set()
    for key in ("name", "description", "lockedDescription"):
        if isinstance(record.get(key), str):
            names.add(record[key].strip().lower())
    for assoc in record.get("titleAssociations") or []:
        if isinstance(assoc, dict) and isinstance(assoc.get("name"), str):
            names.add(assoc["name"].strip().lower())
    return frozenset(names)


def _keys(items: list[Any]) -> list[str]:
    names: set[str] = set()
    for item in items:
        if isinstance(item, dict):
            names.update(str(k) for k in item)
    return sorted(names)


# ----- the title history ---------------------------------------------------

@dataclass
class HubCross:
    """How the per-title `isMythic` flag lines up with titles whose every
    achievement is unlocked, plus the account total Xbox reports. Counts only."""
    flagged: int = 0
    flagged_complete: int = 0
    complete: int = 0
    complete_unflagged: int = 0
    account_total: Optional[int] = None


@dataclass
class HubSummary:
    readable: bool = True
    titles: int = 0
    reply_fields: list[str] = field(default_factory=list)
    title_fields: list[str] = field(default_factory=list)
    achievement_fields: list[str] = field(default_factory=list)
    mythic_fields: list[MythicField] = field(default_factory=list)
    cross: HubCross = field(default_factory=HubCross)


def _cross_check(body: dict, titles: list[Any]) -> HubCross:
    cross = HubCross()
    summary = body.get("achievementSummary")
    total = summary.get("mythicsUnlocked") if isinstance(summary, dict) else None
    cross.account_total = total if isinstance(total, int) and not isinstance(total, bool) else None
    for raw in titles:
        if not isinstance(raw, dict):
            continue
        block = raw.get("achievement")
        block = block if isinstance(block, dict) else {}
        flagged = block.get("isMythic") is True
        current, total_ach = block.get("currentAchievements"), block.get("totalAchievements")
        complete = isinstance(current, int) and isinstance(total_ach, int) and total_ach > 0 and current >= total_ach
        cross.flagged += flagged
        cross.complete += complete
        cross.flagged_complete += flagged and complete
        cross.complete_unflagged += complete and not flagged
    return cross


def hub_progress(body: Any) -> dict[str, tuple[int, int]]:
    """Unlocked and total achievements per title id, as the title history says."""
    titles = body.get("titles") if isinstance(body, dict) else None
    out: dict[str, tuple[int, int]] = {}
    for raw in titles if isinstance(titles, list) else []:
        block = raw.get("achievement") if isinstance(raw, dict) else None
        if not isinstance(block, dict):
            continue
        parsed = xbox.parse_title(raw)
        current, total = block.get("currentAchievements"), block.get("totalAchievements")
        if parsed.title_id and isinstance(current, int) and isinstance(total, int):
            out[parsed.title_id] = (current, total)
    return out


def summarise_hub(body: Any) -> HubSummary:
    titles = body.get("titles") if isinstance(body, dict) else None
    summary = HubSummary()
    if not isinstance(titles, list):
        summary.readable = False
        return summary
    summary.titles = len(titles)
    summary.reply_fields = sorted(str(k) for k in body if k != "titles")
    summary.title_fields = _keys(titles)
    summary.achievement_fields = _keys(
        [t.get("achievement") for t in titles if isinstance(t, dict)]
    )
    found: dict[str, MythicField] = {}
    _find_mythic_fields(body, "", found)
    summary.mythic_fields = sorted(found.values(), key=lambda f: f.path)
    summary.cross = _cross_check(body, titles)
    return summary


def pick_games(body: Any, count: int) -> list[str]:
    """Title ids of the games most likely to be finished, so a Mythic is most
    likely to show: highest share of achievements unlocked first. Windows
    games the Xbox app merely detected are skipped, as in the sync."""
    titles = body.get("titles") if isinstance(body, dict) else None
    if not isinstance(titles, list):
        return []
    scored: list[tuple[float, int, str]] = []
    for raw in titles:
        if not isinstance(raw, dict):
            continue
        parsed = xbox.parse_title(raw)
        block = raw.get("achievement")
        if not parsed.title_id or parsed.is_detected_windows_game or not isinstance(block, dict):
            continue
        current, total = block.get("currentAchievements"), block.get("totalAchievements")
        if not isinstance(current, int) or not isinstance(total, int) or total <= 0:
            continue
        scored.append((current / total, current, parsed.title_id))
    scored.sort(key=lambda s: (-s[0], -s[1]))
    return [title_id for _, _, title_id in scored[:count]]


# ----- one game's achievements ---------------------------------------------

@dataclass
class GameSummary:
    readable: bool = True
    total: int = 0
    unlocked: int = 0
    fields: list[str] = field(default_factory=list)
    #: Counts of distinct safe values of any tier / rarity / category / mythic field.
    values: dict[str, dict[str, int]] = field(default_factory=dict)
    group_ids_filled: int = 0
    completion_present: bool = False
    groups: dict[str, int] = field(default_factory=dict)
    groups_complete: int = 0
    group_fields: list[str] = field(default_factory=list)
    unlocked_mythic: int = 0
    mythic_fields: list[MythicField] = field(default_factory=list)


def _record_fields(record: dict) -> list[tuple[str, Any]]:
    """Top-level fields and the fields of nested objects, as dotted names."""
    out: list[tuple[str, Any]] = []
    for key, value in record.items():
        out.append((str(key), value))
        if isinstance(value, dict):
            out += [(f"{key}.{k}", v) for k, v in value.items()]
    return out


def _groups_of(body: dict) -> list[dict]:
    completion = body.get("completion")
    entries = completion if isinstance(completion, list) else [completion] if isinstance(completion, dict) else []
    groups: list[dict] = []
    for entry in entries:
        block = entry.get("groups") if isinstance(entry, dict) else None
        members = block.values() if isinstance(block, dict) else block if isinstance(block, list) else []
        groups += [g for g in members if isinstance(g, dict)]
    return groups


def summarise_game(body: Any) -> GameSummary:
    records = body.get("achievements") if isinstance(body, dict) else None
    summary = GameSummary()
    if not isinstance(records, list):
        summary.readable = False
        return summary
    records = [r for r in records if isinstance(r, dict)]
    summary.total = len(records)
    names: set[str] = set()
    values: dict[str, dict[str, int]] = {}
    unlocked_ids: set[str] = set()
    mythic_ids: set[str] = set()
    for index, record in enumerate(records):
        unlocked = record.get("progressState") == "Achieved"
        key = str(record.get("id", f"#{index}"))
        if unlocked:
            summary.unlocked += 1
            unlocked_ids.add(key)
        if _is_set(record.get("groupIds")):
            summary.group_ids_filled += 1
        marked = False
        own = _own_names(record)
        for name, value in _record_fields(record):
            names.add(name)
            leaf = name.rsplit(".", 1)[-1].lower()
            if "mythic" in leaf and _is_set(value):
                # Any set field named Mythic (true, a number above zero, text
                # other than "false") marks the record.
                marked = True
            if isinstance(value, (str, bool)) and (leaf == "progressstate" or any(w in leaf for w in _VALUE_WORDS)):
                text = _safe_text(value, own)
                counts = values.setdefault(name, {})
                counts[text] = counts.get(text, 0) + 1
                if isinstance(value, str) and value.strip().lower() == "mythic":
                    marked = True
        if marked and unlocked:
            mythic_ids.add(key)
    summary.fields = sorted(names)
    summary.values = {k: dict(sorted(v.items())) for k, v in sorted(values.items())}

    groups = _groups_of(body)
    summary.completion_present = "completion" in body
    summary.group_fields = _keys(groups)
    for group in groups:
        kind = _safe_text(group.get("groupType")) if group.get("groupType") is not None else "(no type)"
        summary.groups[kind] = summary.groups.get(kind, 0) + 1
        if group.get("isComplete") is True:
            summary.groups_complete += 1
            if group.get("groupType") == "BaseGame":
                ids = group.get("achievementIds")
                mythic_ids |= unlocked_ids & {str(i) for i in ids} if isinstance(ids, list) else set()
    summary.unlocked_mythic = len(mythic_ids)
    found: dict[str, MythicField] = {}
    _find_mythic_fields(body, "", found)
    summary.mythic_fields = sorted(found.values(), key=lambda f: f.path)
    return summary


# ----- the run ---------------------------------------------------------------

def _status_text(reply: Reply) -> str:
    return "no answer" if reply.status is None else f"HTTP {reply.status}"


def _list(names: list[str]) -> str:
    return ", ".join(names) if names else "none"


def _mythic_text(fields: list[MythicField]) -> str:
    if not fields:
        return "none"
    return "; ".join(f"{f.path} (present {f.present}, set {f.set})" for f in fields)


def _cross_lines(cross: HubCross, titles: int) -> list[str]:
    total = "not sent" if cross.account_total is None else str(cross.account_total)
    return [
        f"  flagged isMythic: {cross.flagged} of {titles} titles ({cross.flagged_complete} of them fully unlocked)",
        f"  fully unlocked but not flagged: {cross.complete_unflagged}",
        f"  account total mythicsUnlocked: {total}",
    ]


def _agreement(history: Optional[tuple[int, int]], summary: GameSummary) -> str:
    if history is None:
        return "  title history has no count for this game"
    current, total = history
    if total > PAGE_SIZE:
        return f"  title history says {current} of {total} unlocked; not compared (one ask returns at most {PAGE_SIZE})"
    said = f"title history says {current} of {total} unlocked"
    if current == summary.unlocked:
        return f"  {said}; this reply agrees"
    return f"  {said}; this reply says {summary.unlocked} (they differ)"


def _game_lines(number: int, count: int, reply: Reply, summary: Optional[GameSummary]) -> list[str]:
    head = f"game {number} of {count}:"
    if reply.status != 200:
        return [f"{head} nothing ({_status_text(reply)})"]
    if summary is None or not summary.readable:
        return [f"{head} answered 200, unreadable (a reply this check cannot read)"]
    lines = [f"{head} answered 200, {summary.total} achievements, {summary.unlocked} unlocked",
             f"  achievement fields: {_list(summary.fields)}"]
    if summary.values:
        for name, counts in summary.values.items():
            lines.append(f"  values of {name}: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    else:
        lines.append("  fields naming a tier, rarity, category or Mythic: none")
    lines.append(f"  achievements with a filled groupIds: {summary.group_ids_filled} of {summary.total}")
    if summary.completion_present:
        kinds = ", ".join(f"{k} {v}" for k, v in sorted(summary.groups.items())) or "none"
        lines.append(f"  completion block: present, groups by type: {kinds}; complete: {summary.groups_complete}")
        lines.append(f"  group fields: {_list(summary.group_fields)}")
    else:
        lines.append("  completion block: absent")
    lines.append(f"  fields naming Mythic: {_mythic_text(summary.mythic_fields)}")
    lines.append(f"  unlocked achievements marked Mythic: {summary.unlocked_mythic}")
    return lines


def _conclusion(hub: Optional[HubSummary], games: list[GameSummary]) -> str:
    readable_games = [g for g in games if g.readable]
    hub_found = hub is not None and hub.readable and any(f.set for f in hub.mythic_fields)
    if not readable_games and not hub_found:
        return ("Conclusion: unknown. No game's achievements could be read, so this check cannot say "
                "what Xbox sends.")
    hub_set = any(f.set for f in (hub.mythic_fields if hub and hub.readable else []))
    games_set = sum(g.unlocked_mythic for g in games) > 0 or any(
        f.set for g in games for f in g.mythic_fields)
    if hub_set or games_set:
        where = []
        if hub_set:
            where.append("the title history")
        if games_set:
            where.append("a game's achievements")
        return f"Conclusion: Xbox sends Mythic data ({' and '.join(where)}) for the games asked."
    present = (hub is not None and hub.readable and bool(hub.mythic_fields)) or any(
        g.completion_present or g.group_ids_filled or g.mythic_fields for g in games)
    if present:
        return ("Conclusion: Xbox sends Mythic or group fields, but none of them is set for the games asked "
                "(no finished game showed a Mythic).")
    return "Conclusion: no Mythic field was found in the replies for the games asked."


def _guarded(summarise: Callable[[Any], Any], body: Any, unreadable: Any) -> Any:
    """A reply of an odd shape is reported as unreadable, never raised: an
    error after the sign-in was refreshed would lose Microsoft's new token."""
    try:
        return summarise(body)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Xbox mythic probe: summary failed (%s)", type(exc).__name__)
        return unreadable


async def probe(fetch: Fetch, pause: Pause) -> list[str]:
    """Ask for the title history, then for the achievements of a few games, and
    return the lines to print. `fetch("hub")` and `fetch("game", title_id)` give
    back a Reply; a dropped connection is reported, never raised."""

    async def ask(*args: Any) -> Reply:
        try:
            return await fetch(*args)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Xbox mythic probe: ask failed (%s)", type(exc).__name__)
            return Reply(None, None)

    lines: list[str] = []
    hub_reply = await ask("hub")
    hub: Optional[HubSummary] = None
    if hub_reply.status != 200:
        lines.append(f"title history: nothing ({_status_text(hub_reply)})"
                     + (" (Xbox could not be reached just now)" if hub_reply.status is None else ""))
        if hub_reply.status in (401, 403):
            lines.append(SIGN_IN_STOPPED)
        lines.append(_conclusion(None, []))
        return lines
    hub = _guarded(summarise_hub, hub_reply.body, HubSummary(readable=False))
    if not hub.readable:
        lines.append("title history: answered 200, unreadable (a reply this check cannot read)")
        lines.append(_conclusion(hub, []))
        return lines
    lines += [
        f"title history: answered 200, {hub.titles} titles",
        f"  reply fields besides titles: {_list(hub.reply_fields)}",
        f"  title fields: {_list(hub.title_fields)}",
        f"  achievement block fields: {_list(hub.achievement_fields)}",
        f"  fields naming Mythic: {_mythic_text(hub.mythic_fields)}",
        *_cross_lines(hub.cross, hub.titles),
    ]
    progress = _guarded(hub_progress, hub_reply.body, {})
    ids = _guarded(lambda body: pick_games(body, GAMES_TO_ASK), hub_reply.body, [])
    if not ids:
        lines.append("no game with achievements to ask about")
    summaries: list[GameSummary] = []
    for number, title_id in enumerate(ids, start=1):
        await pause(PAUSE_SECONDS)
        reply = await ask("game", title_id)
        if reply.status in (401, 403):
            lines.append(f"game {number} of {len(ids)}: Xbox refused the ask (HTTP {reply.status}), so the "
                         f"check stopped early. {SIGN_IN_STOPPED}")
            break
        if reply.status == 429:
            lines.append(f"game {number} of {len(ids)}: Xbox said too many requests, so the check stopped early")
            break
        summary = _guarded(summarise_game, reply.body, GameSummary(readable=False)) if reply.status == 200 else None
        if summary is not None:
            summaries.append(summary)
        lines += _game_lines(number, len(ids), reply, summary)
        if summary is not None and summary.readable:
            lines.append(_agreement(progress.get(title_id), summary))
    lines.append(_conclusion(hub, summaries))
    return lines


def game_params(title_id: Optional[str]) -> dict[str, Any]:
    """The achievements ask. It must not carry `possibleOnly`: that hides what
    is already unlocked, so every game looked unfinished in the first run."""
    return {"titleId": title_id, "maxItems": PAGE_SIZE}


def _real_fetch(client) -> Fetch:
    """The two reads, made with the signed-in client. Only GETs."""
    from xbox.webapi.api.provider.titlehub.models import TitleFields

    xuid = str(client.xuid)
    hub_fields = ",".join([TitleFields.ACHIEVEMENT, TitleFields.DETAIL, TitleFields.SERVICE_CONFIG_ID,
                           TitleFields.IMAGE])
    hub_headers = getattr(client.titlehub, "_headers", None) or {"x-xbl-contract-version": "2"}

    async def fetch(kind: str, title_id: Optional[str] = None) -> Reply:
        if kind == "hub":
            response = await client.session.get(
                f"{HUB_URL}/users/xuid({xuid})/titles/titlehistory/decoration/{hub_fields}",
                params={"maxItems": 1000}, headers=hub_headers,
            )
        else:
            response = await client.session.get(
                f"{xbox.ACHIEVEMENTS_URL}/users/xuid({xuid})/achievements",
                params=game_params(title_id),
                headers={"x-xbl-contract-version": GROUPS_CONTRACT},
            )
        try:
            body = response.json() if response.status_code == 200 else None
        except ValueError:
            body = None
        return Reply(response.status_code, body)

    return fetch


async def _collect(client) -> list[str]:
    async def pause(seconds: float) -> None:
        await asyncio.sleep(seconds)

    return await probe(_real_fetch(client), pause)


def run(db: Session) -> tuple[int, list[str]]:
    """Ask for every linked Xbox account on this machine. Returns the exit code
    and the lines to print. Keeps only the refreshed sign-in."""
    accounts = (
        db.query(PlatformAccount)
        .filter(PlatformAccount.platform == platforms.XBOX)
        .order_by(PlatformAccount.id)
        .all()
    )
    if not accounts:
        return 1, [NO_ACCOUNT]
    now = datetime.now(timezone.utc)
    lines: list[str] = []
    for number, account in enumerate(accounts, start=1):
        if not account.oauth_token:
            return 1, [NO_SIGN_IN]
        if account.sync_started_at is not None and not sync_state.is_stale(account, now):
            return 1, [SYNC_RUNNING]
        try:
            result, token, expires_at = asyncio.run(xbox._with_client(account.oauth_token, _collect))
        except xbox.XboxAuthExpired:
            return 1, [SIGN_IN_STOPPED]
        except xbox.XboxNotConfigured:
            return 1, [NOT_CONFIGURED]
        except Exception as exc:  # noqa: BLE001
            logger.debug("Xbox mythic probe failed (%s)", type(exc).__name__)
            return 1, [NOT_REACHED]
        # Microsoft rotates refresh tokens; keep the new one or the next sync fails.
        account.oauth_token = token
        account.oauth_expires_at = expires_at
        db.commit()
        lines += ([f"account {number}:"] if len(accounts) > 1 else []) + result
    return 0, lines


def main(argv: list[str]) -> int:
    from database import SessionLocal

    db = SessionLocal()
    try:
        code, lines = run(db)
    finally:
        db.close()
    for line in lines:
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
