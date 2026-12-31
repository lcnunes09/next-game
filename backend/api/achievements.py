"""Unified Trophies & Achievements Hub endpoints (specs/achievements-hub.md Phase 2)."""
import logging
from collections import defaultdict
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

import platforms
from api.deps import current_user
from database import get_db
from models import (
    Game,
    PlatformAccount,
    User,
    UserGame,
    UserGameAchievement,
    UserGameSource,
)
from schemas import (
    AchievementGameCard,
    AchievementHighlight,
    AchievementHighlights,
    AchievementRowDetail,
    AchievementSetGroup,
    AchievementsHubResponse,
    AchievementSummaries,
    ActiveTrophyHunt,
    GameAchievementPlatformDetail,
    GameAchievementsDetailResponse,
    PlayStationAchievementSummary,
    SteamAchievementSummary,
    XboxAchievementSummary,
    XboxMythicResponse,
    XboxMythicUpdate,
)
from services.library_cache import library_changed
from services.xbox_sync import is_xbox_mythic_auto, is_xbox_mythic_source

router = APIRouter()
logger = logging.getLogger(__name__)

HubPlatform = Literal["playstation", "xbox", "steam"]

_PS_SOURCE_PLATFORMS = frozenset((platforms.PLAYSTATION, *platforms.PS_CONSOLES))
_GAMERSCORE_MILESTONE_STEP = 1000
_GAMERSCORE_LARGE_STEP = 5000
_GAMERSCORE_LARGE_THRESHOLD = 10000


def _canonical_platform(raw: str) -> Optional[HubPlatform]:
    if raw in _PS_SOURCE_PLATFORMS:
        return "playstation"
    if raw == platforms.XBOX:
        return "xbox"
    if raw == platforms.STEAM:
        return "steam"
    return None


def _next_gamerscore_milestone(total: int) -> int:
    if total < _GAMERSCORE_LARGE_THRESHOLD:
        return ((total // _GAMERSCORE_MILESTONE_STEP) + 1) * _GAMERSCORE_MILESTONE_STEP
    return ((total // _GAMERSCORE_LARGE_STEP) + 1) * _GAMERSCORE_LARGE_STEP


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _tier_int(tiers: dict, key: str) -> int:
    val = tiers.get(key)
    try:
        return int(val) if val is not None else 0
    except (TypeError, ValueError):
        return 0


def _build_highlight(
    ach: UserGameAchievement,
    game: Game,
    platform: HubPlatform,
) -> AchievementHighlight:
    return AchievementHighlight(
        achievement_id=ach.id,
        game_id=game.id,
        game_name=game.name,
        platform=platform,
        name=ach.name or ach.external_key,
        description=ach.description,
        rarity_pct=ach.rarity_pct,
        points=ach.points,
        trophy_type=ach.trophy_type,
        unlocked_at=_as_utc(ach.unlocked_at),
        icon_url=ach.icon_url,
        header_image=game.header_image,
        igdb_cover_url=game.igdb_cover_url,
    )


@router.get("/hub", response_model=AchievementsHubResponse)
def get_achievements_hub(
    platform: Optional[HubPlatform] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=60, ge=1, le=200),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> AchievementsHubResponse:
    rows = (
        db.query(UserGameSource, UserGame, Game)
        .join(UserGame, UserGameSource.user_game_id == UserGame.id)
        .join(Game, UserGame.game_id == Game.id)
        .filter(
            UserGame.user_id == user.id,
            UserGame.hidden.is_(False),
        )
        .all()
    )

    # Exclude Nintendo Switch and any source without achievement tracking.
    eligible: list[tuple[UserGameSource, UserGame, Game, HubPlatform]] = []
    source_ids: list[int] = []
    for src, ug, game in rows:
        canon = _canonical_platform(src.platform)
        if canon is None:
            continue
        extra = src.platform_extra if isinstance(src.platform_extra, dict) else {}
        has_counts = (src.achievements_total or 0) > 0 or (src.achievements_unlocked or 0) > 0
        has_extra = bool(
            extra.get("earned_tiers")
            or extra.get("defined_tiers")
            or extra.get("mythic_unlocked")
        )
        if not has_counts and not has_extra:
            continue
        eligible.append((src, ug, game, canon))
        source_ids.append(src.id)

    achs_by_source: dict[int, list[UserGameAchievement]] = defaultdict(list)
    if source_ids:
        for ach in (
            db.query(UserGameAchievement)
            .filter(UserGameAchievement.user_game_source_id.in_(source_ids))
            .all()
        ):
            achs_by_source[ach.user_game_source_id].append(ach)

    ps_account = (
        db.query(PlatformAccount)
        .filter(
            PlatformAccount.user_id == user.id,
            PlatformAccount.platform == platforms.PLAYSTATION,
        )
        .first()
    )

    ps_summary = PlayStationAchievementSummary(
        trophy_level=ps_account.trophy_level if ps_account else None,
    )
    xb_summary = XboxAchievementSummary()
    st_summary = SteamAchievementSummary()

    all_cards: list[AchievementGameCard] = []
    active_hunts: list[ActiveTrophyHunt] = []
    highlight_candidates: list[tuple[UserGameAchievement, Game, HubPlatform]] = []

    for src, ug, game, canon in eligible:
        extra = src.platform_extra if isinstance(src.platform_extra, dict) else {}
        achs = achs_by_source.get(src.id, [])

        unlocked_achs = [a for a in achs if a.unlocked]
        base_achs = [a for a in achs if a.is_base_game is True]
        dlc_achs = [a for a in achs if a.is_base_game is False]
        dlc_groups: dict[str, list[UserGameAchievement]] = defaultdict(list)
        for a in dlc_achs:
            group_key = a.set_id or a.trophy_group_id or "dlc"
            dlc_groups[group_key].append(a)

        base_unlocked = sum(1 for a in base_achs if a.unlocked)
        base_total = len(base_achs)
        dlc_unlocked = sum(1 for a in dlc_achs if a.unlocked)
        dlc_total = len(dlc_achs)
        dlc_sets_count = len(dlc_groups)
        dlc_sets_done = sum(
            1 for items in dlc_groups.values() if items and all(a.unlocked for a in items)
        )

        rare_count = sum(1 for a in unlocked_achs if a.is_rare is True)
        unlock_times = [
            _as_utc(a.unlocked_at) for a in unlocked_achs if a.unlocked_at is not None
        ]
        latest_unlocked_at = max(unlock_times) if unlock_times else None

        ach_unlocked = src.achievements_unlocked or len(unlocked_achs)
        ach_total = src.achievements_total or len(achs)
        if src.completion_pct is not None:
            completion_pct = round(float(src.completion_pct), 1)
        elif ach_total > 0:
            completion_pct = round((ach_unlocked / ach_total) * 100.0, 1)
        else:
            completion_pct = 0.0

        plat = gold = silver = bronze = 0
        mythic_unlocked = False
        base_100 = False

        if canon == "playstation":
            tiers = extra.get("earned_tiers") if isinstance(extra.get("earned_tiers"), dict) else {}
            if tiers:
                plat = _tier_int(tiers, "platinum")
                gold = _tier_int(tiers, "gold")
                silver = _tier_int(tiers, "silver")
                bronze = _tier_int(tiers, "bronze")
            else:
                for a in unlocked_achs:
                    t = (a.trophy_type or "").lower()
                    if t == "platinum":
                        plat += 1
                    elif t == "gold":
                        gold += 1
                    elif t == "silver":
                        silver += 1
                    elif t == "bronze":
                        bronze += 1
            ps_summary.platinum += plat
            ps_summary.gold += gold
            ps_summary.silver += silver
            ps_summary.bronze += bronze
            ps_summary.total_trophies += plat + gold + silver + bronze or ach_unlocked
            ps_summary.dlc_sets_done += dlc_sets_done
            ps_summary.game_count += 1
            base_100 = (base_total > 0 and base_unlocked == base_total) or (
                base_total == 0 and ach_total > 0 and ach_unlocked == ach_total
            )

        elif canon == "xbox":
            mythic_unlocked = is_xbox_mythic_source(
                extra,
                completion_pct=src.completion_pct,
                achievements_unlocked=ach_unlocked,
                achievements_total=ach_total,
                gamerscore=src.points_earned,
                gamerscore_total=src.points_total,
            )
            if mythic_unlocked:
                xb_summary.mythic_count += 1
            xb_summary.total_gamerscore += int(src.points_earned or 0)
            xb_summary.total_achievements += ach_unlocked
            xb_summary.game_count += 1
            base_100 = mythic_unlocked or (
                base_total > 0 and base_unlocked == base_total
            )

        else:  # steam
            base_100 = (base_total > 0 and base_unlocked == base_total) or (
                base_total == 0 and ach_total > 0 and ach_unlocked == ach_total
            )
            sets_for_game = (1 if (base_total > 0 or ach_total > 0) else 0) + dlc_sets_count
            if base_100:
                st_summary.base_100_count += 1
            st_summary.dlc_sets_done += dlc_sets_done
            st_summary.sets_total += sets_for_game
            st_summary.rare_count += rare_count
            st_summary.total_achievements += ach_unlocked
            st_summary.game_count += 1

        if platform is None or canon == platform:
            for a in unlocked_achs:
                highlight_candidates.append((a, game, canon))

        card = AchievementGameCard(
            game_id=game.id,
            user_game_id=ug.id,
            name=game.name,
            steam_appid=game.steam_appid,
            header_image=game.header_image,
            igdb_cover_url=game.igdb_cover_url,
            igdb_artwork_url=game.igdb_artwork_url,
            igdb_artwork_width=game.igdb_artwork_width,
            igdb_artwork_height=game.igdb_artwork_height,
            platform=canon,
            console_platform=src.platform if canon == "playstation" else None,
            achievements_unlocked=ach_unlocked,
            achievements_total=ach_total,
            completion_pct=completion_pct,
            base_unlocked=base_unlocked,
            base_total=base_total,
            dlc_unlocked=dlc_unlocked,
            dlc_total=dlc_total,
            dlc_sets_count=dlc_sets_count,
            points_earned=src.points_earned,
            points_total=src.points_total,
            mythic_unlocked=mythic_unlocked,
            platinum=plat,
            gold=gold,
            silver=silver,
            bronze=bronze,
            rare_count=rare_count,
            base_100=base_100,
            dlc_sets_done=dlc_sets_done,
            latest_unlocked_at=latest_unlocked_at,
        )
        all_cards.append(card)

        if ug.trophy_hunting and (platform is None or canon == platform):
            goal = "base" if ug.trophy_hunt_goal == "base" else "full"
            if goal == "base" and base_total > 0:
                hunt_remaining = max(base_total - base_unlocked, 0)
                hunt_pct = round((base_unlocked / base_total) * 100.0, 1)
            else:
                hunt_remaining = max(ach_total - ach_unlocked, 0)
                hunt_pct = completion_pct
            active_hunts.append(
                ActiveTrophyHunt(
                    game_id=game.id,
                    user_game_id=ug.id,
                    name=game.name,
                    steam_appid=game.steam_appid,
                    header_image=game.header_image,
                    igdb_cover_url=game.igdb_cover_url,
                    platform=canon,
                    console_platform=src.platform if canon == "playstation" else None,
                    trophy_hunt_goal=goal,
                    achievements_unlocked=ach_unlocked,
                    achievements_total=ach_total,
                    remaining_count=hunt_remaining,
                    completion_pct=hunt_pct,
                    base_unlocked=base_unlocked,
                    base_total=base_total,
                    dlc_unlocked=dlc_unlocked,
                    dlc_total=dlc_total,
                )
            )

    xb_summary.milestone_target = _next_gamerscore_milestone(xb_summary.total_gamerscore)

    filtered_cards = (
        [c for c in all_cards if c.platform == platform] if platform else all_cards
    )
    filtered_cards.sort(
        key=lambda c: (
            c.latest_unlocked_at is None,
            -(c.latest_unlocked_at.timestamp() if c.latest_unlocked_at is not None else 0.0),
            -c.completion_pct,
            c.name.lower(),
        )
    )

    total_games = len(filtered_cards)
    start = (page - 1) * page_size
    page_cards = filtered_cards[start : start + page_size]

    dated_candidates = [c for c in highlight_candidates if c[0].unlocked_at is not None]
    latest_hl = None
    if dated_candidates:
        latest_ach, latest_game, latest_plat = max(
            dated_candidates,
            key=lambda item: _as_utc(item[0].unlocked_at) or datetime.min.replace(tzinfo=timezone.utc),
        )
        latest_hl = _build_highlight(latest_ach, latest_game, latest_plat)

    rare_candidates = [c for c in highlight_candidates if c[0].rarity_pct is not None]
    rarest_hl = None
    if rare_candidates:
        rarest_ach, rarest_game, rarest_plat = min(
            rare_candidates,
            key=lambda item: float(item[0].rarity_pct) if item[0].rarity_pct is not None else 101.0,
        )
        rarest_hl = _build_highlight(rarest_ach, rarest_game, rarest_plat)

    active_hunts.sort(
        key=lambda h: (-h.completion_pct, h.remaining_count, h.name.lower())
    )

    return AchievementsHubResponse(
        active_platform=platform,
        summaries=AchievementSummaries(
            playstation=ps_summary,
            xbox=xb_summary,
            steam=st_summary,
        ),
        highlights=AchievementHighlights(
            latest=latest_hl,
            rarest=rarest_hl,
        ),
        active_hunts=active_hunts,
        games=page_cards,
        total_games=total_games,
        page=page,
        page_size=page_size,
    )


def _parse_iso_utc(raw: object) -> Optional[datetime]:
    if isinstance(raw, datetime):
        return _as_utc(raw)
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return _as_utc(dt)
    except ValueError:
        return None


def _row_to_detail(ach: UserGameAchievement) -> AchievementRowDetail:
    return AchievementRowDetail(
        id=ach.id,
        external_key=ach.external_key,
        name=ach.name or ach.external_key,
        description=ach.description,
        unlocked=bool(ach.unlocked),
        unlocked_at=_as_utc(ach.unlocked_at),
        trophy_type=ach.trophy_type,
        trophy_group_id=ach.trophy_group_id,
        rarity_pct=ach.rarity_pct,
        points=ach.points,
        is_rare=ach.is_rare,
        is_base_game=ach.is_base_game,
        set_id=ach.set_id,
        set_name=ach.set_name,
        icon_url=ach.icon_url,
    )


def _sort_achievement_rows(rows: list[AchievementRowDetail]) -> list[AchievementRowDetail]:
    epoch_min = datetime.min.replace(tzinfo=timezone.utc)
    return sorted(
        rows,
        key=lambda r: (
            not r.unlocked,
            -(r.unlocked_at.timestamp() if r.unlocked_at is not None else epoch_min.timestamp()),
            r.name.lower(),
        ),
    )


@router.get("/game/{game_id}", response_model=GameAchievementsDetailResponse)
def get_game_achievements(
    game_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> GameAchievementsDetailResponse:
    """Return platform-native achievement summary and grouped Base/DLC sets for one game."""
    ug = (
        db.query(UserGame)
        .filter(UserGame.user_id == user.id, UserGame.game_id == game_id)
        .first()
    )
    if ug is None:
        raise HTTPException(status_code=404, detail="Game not found in library")

    sources = (
        db.query(UserGameSource)
        .filter(UserGameSource.user_game_id == ug.id)
        .order_by(UserGameSource.id.asc())
        .all()
    )

    source_ids = [s.id for s in sources]
    achs_by_source: dict[int, list[UserGameAchievement]] = defaultdict(list)
    if source_ids:
        for ach in (
            db.query(UserGameAchievement)
            .filter(UserGameAchievement.user_game_source_id.in_(source_ids))
            .all()
        ):
            achs_by_source[ach.user_game_source_id].append(ach)

    platform_details: list[GameAchievementPlatformDetail] = []
    has_switch = False
    has_non_switch_platform = False

    for src in sources:
        if src.platform == platforms.SWITCH:
            has_switch = True
            continue
        canon = _canonical_platform(src.platform)
        if canon is None:
            continue
        has_non_switch_platform = True

        extra = src.platform_extra if isinstance(src.platform_extra, dict) else {}
        achs = achs_by_source.get(src.id, [])
        has_counts = (src.achievements_total or 0) > 0 or (src.achievements_unlocked or 0) > 0
        has_extra = bool(
            extra.get("earned_tiers")
            or extra.get("defined_tiers")
            or extra.get("mythic_unlocked")
        )
        if not has_counts and not has_extra and not achs:
            continue

        detail_rows = _sort_achievement_rows([_row_to_detail(a) for a in achs])
        unlocked_rows = [r for r in detail_rows if r.unlocked]

        ach_unlocked = src.achievements_unlocked or len(unlocked_rows)
        ach_total = src.achievements_total or len(detail_rows)
        if src.completion_pct is not None:
            completion_pct = round(float(src.completion_pct), 1)
        elif ach_total > 0:
            completion_pct = round((ach_unlocked / ach_total) * 100.0, 1)
        else:
            completion_pct = 0.0

        plat = gold = silver = bronze = 0
        mythic_unlocked = False
        mythic_manual: Optional[bool] = None
        mythic_unlocked_at: Optional[datetime] = None

        if canon == "playstation":
            tiers = extra.get("earned_tiers") if isinstance(extra.get("earned_tiers"), dict) else {}
            if tiers:
                plat = _tier_int(tiers, "platinum")
                gold = _tier_int(tiers, "gold")
                silver = _tier_int(tiers, "silver")
                bronze = _tier_int(tiers, "bronze")
            else:
                for r in unlocked_rows:
                    t = (r.trophy_type or "").lower()
                    if t == "platinum":
                        plat += 1
                    elif t == "gold":
                        gold += 1
                    elif t == "silver":
                        silver += 1
                    elif t == "bronze":
                        bronze += 1
        elif canon == "xbox":
            mythic_unlocked = is_xbox_mythic_source(
                extra,
                completion_pct=src.completion_pct,
                achievements_unlocked=ach_unlocked,
                achievements_total=ach_total,
                gamerscore=src.points_earned,
                gamerscore_total=src.points_total,
            )
            raw_manual = extra.get("mythic_manual")
            mythic_manual = raw_manual if isinstance(raw_manual, bool) else None
            mythic_unlocked_at = _parse_iso_utc(extra.get("mythic_unlocked_at"))

        rare_count = sum(1 for r in unlocked_rows if r.is_rare is True)

        has_set_grouping = any(
            (r.is_base_game is not None) or bool(r.set_id) or bool(r.trophy_group_id)
            for r in detail_rows
        )
        group_names = extra.get("trophy_groups") if isinstance(extra.get("trophy_groups"), dict) else {}

        base_unlocked = base_total = dlc_unlocked = dlc_total = 0
        dlc_sets_count = dlc_sets_done = 0
        sets: list[AchievementSetGroup] = []

        if has_set_grouping:
            grouped: dict[str, list[AchievementRowDetail]] = defaultdict(list)
            group_is_base: dict[str, bool] = {}
            group_label: dict[str, str] = {}

            for r in detail_rows:
                raw_gid = r.set_id or r.trophy_group_id
                if r.is_base_game is not None:
                    is_base = r.is_base_game
                else:
                    is_base = raw_gid == "default"

                key = raw_gid or ("base" if is_base else "dlc")
                grouped[key].append(r)
                group_is_base[key] = is_base
                if key not in group_label:
                    if r.set_name:
                        group_label[key] = r.set_name
                    elif isinstance(group_names.get(key), str) and group_names[key].strip():
                        group_label[key] = group_names[key].strip()
                    elif is_base:
                        group_label[key] = "Base Game"
                    else:
                        group_label[key] = f"DLC Set {key}" if key != "dlc" else "DLC Set"

            for key, items in grouped.items():
                is_base = group_is_base[key]
                g_unlocked = sum(1 for item in items if item.unlocked)
                g_total = len(items)
                g_pct = round((g_unlocked / g_total) * 100.0, 1) if g_total > 0 else 0.0
                if is_base:
                    base_unlocked += g_unlocked
                    base_total += g_total
                else:
                    dlc_unlocked += g_unlocked
                    dlc_total += g_total
                    dlc_sets_count += 1
                    if g_total > 0 and g_unlocked == g_total:
                        dlc_sets_done += 1
                sets.append(
                    AchievementSetGroup(
                        set_id=key,
                        set_name=group_label[key],
                        is_base_game=is_base,
                        unlocked=g_unlocked,
                        total=g_total,
                        completion_pct=g_pct,
                        achievements=items,
                    )
                )

            sets.sort(key=lambda s: (not s.is_base_game, s.set_id))

        base_100 = (
            (canon == "xbox" and mythic_unlocked)
            or (base_total > 0 and base_unlocked == base_total)
            or (base_total == 0 and ach_total > 0 and ach_unlocked == ach_total)
        )

        dated_unlocked = [r for r in unlocked_rows if r.unlocked_at is not None]
        latest_ach = (
            max(dated_unlocked, key=lambda r: r.unlocked_at or datetime.min.replace(tzinfo=timezone.utc))
            if dated_unlocked
            else None
        )
        rare_unlocked = [r for r in unlocked_rows if r.rarity_pct is not None]
        rarest_ach = (
            min(rare_unlocked, key=lambda r: float(r.rarity_pct) if r.rarity_pct is not None else 101.0)
            if rare_unlocked
            else None
        )

        platform_details.append(
            GameAchievementPlatformDetail(
                source_id=src.id,
                platform=canon,
                console_platform=src.platform if canon == "playstation" else None,
                achievements_unlocked=ach_unlocked,
                achievements_total=ach_total,
                completion_pct=completion_pct,
                points_earned=src.points_earned,
                points_total=src.points_total,
                mythic_unlocked=mythic_unlocked,
                mythic_manual=mythic_manual,
                mythic_unlocked_at=mythic_unlocked_at,
                platinum=plat,
                gold=gold,
                silver=silver,
                bronze=bronze,
                rare_count=rare_count,
                base_unlocked=base_unlocked,
                base_total=base_total,
                dlc_unlocked=dlc_unlocked,
                dlc_total=dlc_total,
                dlc_sets_count=dlc_sets_count,
                dlc_sets_done=dlc_sets_done,
                base_100=base_100,
                latest_achievement=latest_ach,
                rarest_achievement=rarest_ach,
                has_set_grouping=has_set_grouping,
                sets=sets,
                achievements=detail_rows,
            )
        )

    has_system = len(platform_details) > 0
    is_switch_only = (not has_system) and has_switch and (not has_non_switch_platform)

    return GameAchievementsDetailResponse(
        game_id=game_id,
        has_achievement_system=has_system,
        is_switch_only=is_switch_only,
        platforms=platform_details,
    )


@router.patch("/game/{game_id}/mythic", response_model=XboxMythicResponse)
def set_xbox_mythic_status(
    game_id: int,
    payload: XboxMythicUpdate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> XboxMythicResponse:
    """Manually override or reset Xbox Mythic status on an owned game."""
    ug = (
        db.query(UserGame)
        .filter(UserGame.user_id == user.id, UserGame.game_id == game_id)
        .first()
    )
    if ug is None:
        raise HTTPException(status_code=404, detail="Game not found in library")

    src = (
        db.query(UserGameSource)
        .filter(
            UserGameSource.user_game_id == ug.id,
            UserGameSource.platform == platforms.XBOX,
        )
        .first()
    )
    if src is None:
        raise HTTPException(status_code=404, detail="Xbox source not found for game")

    extra = dict(src.platform_extra) if isinstance(src.platform_extra, dict) else {}

    if isinstance(payload.mythic_unlocked, bool):
        extra["mythic_manual"] = payload.mythic_unlocked
        extra["mythic_unlocked"] = payload.mythic_unlocked
        mythic_manual: Optional[bool] = payload.mythic_unlocked
        mythic_unlocked = payload.mythic_unlocked
    else:
        extra.pop("mythic_manual", None)
        extra.pop("mythic_unlocked", None)
        auto_unlocked = is_xbox_mythic_auto(
            completion_pct=src.completion_pct,
            achievements_unlocked=src.achievements_unlocked,
            achievements_total=src.achievements_total,
            gamerscore=src.points_earned,
            gamerscore_total=src.points_total,
        )
        if not auto_unlocked:
            base_rows = (
                db.query(UserGameAchievement)
                .filter(
                    UserGameAchievement.user_game_source_id == src.id,
                    UserGameAchievement.is_base_game.is_(True),
                )
                .all()
            )
            if base_rows and all(bool(r.unlocked) for r in base_rows):
                auto_unlocked = True
        if auto_unlocked:
            extra["mythic_unlocked"] = True
        mythic_manual = None
        mythic_unlocked = auto_unlocked

    # Assign a new dict so SQLAlchemy tracks the JSON column update.
    src.platform_extra = dict(extra) if extra else None
    db.commit()
    library_changed(user.id)

    return XboxMythicResponse(
        game_id=game_id,
        mythic_unlocked=mythic_unlocked,
        mythic_manual=mythic_manual,
        mythic_unlocked_at=_parse_iso_utc(extra.get("mythic_unlocked_at")),
    )
