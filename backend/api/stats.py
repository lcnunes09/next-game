import json
import logging
from collections import Counter
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func, case, and_, cast, Float, extract

from database import get_db
from api.deps import current_user
from models import User, UserGame, Game, UserGameAchievement, UserGameSource
from schemas import LibraryStats, PlayedGameEntry, PatternsRead
from services import activity
from services.patterns import build_patterns

router = APIRouter()
logger = logging.getLogger(__name__)

_CACHE_KEY_PREFIX = "stats:v8:"  # v8: avg_rarity_score from real achievement rarity_pct
_STATS_TTL = 300  # 5 minutes
# Bump the version whenever PatternsRead's shape changes — a stale cached
# payload would otherwise fail response validation for up to _STATS_TTL.
_PATTERNS_KEY_PREFIX = "patterns:v3:"  # v3: reality_check + loyalty_and_era


def _get_redis():
    try:
        from config import get_settings
        from services.redis_client import safe_redis_from_url

        return safe_redis_from_url(get_settings().redis_url, decode_responses=True)
    except Exception:
        return None


def _invalidate(user_id: int) -> None:
    """Both stats and patterns derive from the same UserGame rows, so every
    caller that busts one must bust the other."""
    rc = _get_redis()
    if not rc:
        return
    for key in (f"{_CACHE_KEY_PREFIX}{user_id}", f"{_PATTERNS_KEY_PREFIX}{user_id}"):
        try:
            rc.delete(key)
        except Exception:
            pass


@router.get("/patterns", response_model=PatternsRead)
def get_patterns(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Data-analyst findings from the whole library (Insights → Patterns).
    Same 5-minute cache discipline as GET /stats, own key."""
    cache_key = f"{_PATTERNS_KEY_PREFIX}{user.id}"
    rc = _get_redis()
    if rc:
        try:
            hit = rc.get(cache_key)
            if hit:
                return json.loads(hit)
        except Exception:
            pass

    result = build_patterns(user, db)

    if rc:
        try:
            rc.setex(cache_key, _STATS_TTL, result.model_dump_json())
        except Exception:
            pass

    return result


@router.get("", response_model=LibraryStats)
def get_stats(user: User = Depends(current_user), db: Session = Depends(get_db)):
    cache_key = f"{_CACHE_KEY_PREFIX}{user.id}"
    rc = _get_redis()
    if rc:
        try:
            hit = rc.get(cache_key)
            if hit:
                return json.loads(hit)
        except Exception:
            pass

    current_year = date.today().year

    # ── Single aggregate query ────────────────────────────────────────────────
    agg = db.query(
        func.count().label("total_games"),
        func.coalesce(func.sum(UserGame.playtime_minutes), 0).label("total_playtime"),
        func.avg(
            case((UserGame.playtime_minutes > 0, UserGame.playtime_minutes), else_=None)
        ).label("avg_playtime"),
        func.sum(case((UserGame.playtime_2weeks > 0, 1), else_=0)).label("recently_active"),
        # Status
        func.sum(case((UserGame.status == "played",    1), else_=0)).label("played_count"),
        func.sum(case((UserGame.status == "playing",   1), else_=0)).label("playing_count"),
        func.sum(case((UserGame.status == "backlog",   1), else_=0)).label("backlog_count"),
        func.sum(case((UserGame.status == "paused",    1), else_=0)).label("paused_count"),
        func.sum(case((UserGame.status == "abandoned", 1), else_=0)).label("abandoned_count"),
        # Achievements
        func.coalesce(func.sum(UserGame.achievement_unlocked), 0).label("total_unlocked"),
        func.coalesce(
            func.sum(case((UserGame.achievement_count > 0, UserGame.achievement_count), else_=0)),
            0,
        ).label("total_possible"),
        func.sum(
            case(
                (and_(UserGame.achievement_count > 0,
                      UserGame.achievement_unlocked == UserGame.achievement_count), 1),
                else_=0,
            )
        ).label("perfect_games"),
        func.coalesce(
            func.sum(
                case(
                    (and_(UserGame.achievement_count > 0,
                          UserGame.achievement_unlocked == UserGame.achievement_count),
                     UserGame.achievement_count),
                    else_=0,
                )
            ),
            0,
        ).label("perfect_ach_count"),
        func.sum(case((UserGame.achievement_count > 0, 1), else_=0)).label("games_with_ach"),
        # Games you actually played that Steam confirmed have no achievement system
        func.sum(
            case(
                (and_(UserGame.playtime_minutes > 0, UserGame.achievement_count == 0), 1),
                else_=0,
            )
        ).label("games_no_ach_system"),
        # Mean per-game completion % among games you have opened (playtime > 0) with achievements.
        func.avg(
            case(
                (
                    and_(
                        UserGame.achievement_count > 0,
                        UserGame.playtime_minutes > 0,
                    ),
                    cast(UserGame.achievement_unlocked, Float) / UserGame.achievement_count * 100,
                ),
                else_=None,
            )
        ).label("avg_completion_pct"),
    ).filter(UserGame.user_id == user.id, UserGame.hidden.is_(False)).first()

    avg_rarity = (
        db.query(func.avg(UserGameAchievement.rarity_pct))
        .join(UserGameSource, UserGameAchievement.user_game_source_id == UserGameSource.id)
        .join(UserGame, UserGameSource.user_game_id == UserGame.id)
        .filter(
            UserGame.user_id == user.id,
            UserGame.hidden.is_(False),
            UserGameAchievement.unlocked.is_(True),
            UserGameAchievement.rarity_pct.isnot(None),
        )
        .scalar()
    )

    # ── First played year ─────────────────────────────────────────────────────
    oldest = (
        db.query(func.min(UserGame.last_played))
        .filter(
            UserGame.user_id == user.id,
            UserGame.hidden.is_(False),
            UserGame.last_played.isnot(None),
        )
        .scalar()
    )
    library_since_year = oldest.year if oldest else None

    # ── Top 5 most played all-time ────────────────────────────────────────────
    top_rows = (
        db.query(UserGame, Game)
        .join(Game, UserGame.game_id == Game.id)
        .filter(
            UserGame.user_id == user.id,
            UserGame.hidden.is_(False),
            UserGame.playtime_minutes > 0,
        )
        .order_by(UserGame.playtime_minutes.desc())
        .limit(5)
        .all()
    )
    top_played = [
        PlayedGameEntry(
            game_id=g.id,
            name=g.name,
            steam_appid=g.steam_appid,
            playtime_minutes=ug.playtime_minutes,
            header_image=g.header_image,
            igdb_cover_url=g.igdb_cover_url,
        )
        for ug, g in top_rows
    ]

    # ── Top 5 most played this year ───────────────────────────────────────────
    # Best approximation with Steam data: games whose last_played is in current
    # year, ranked by total playtime. Steam doesn't give per-year playtime.
    year_rows = (
        db.query(UserGame, Game)
        .join(Game, UserGame.game_id == Game.id)
        .filter(
            UserGame.user_id == user.id,
            UserGame.hidden.is_(False),
            UserGame.playtime_minutes > 0,
            extract("year", UserGame.last_played) == current_year,
        )
        .order_by(UserGame.playtime_minutes.desc())
        .limit(5)
        .all()
    )
    top_played_this_year = [
        PlayedGameEntry(
            game_id=g.id,
            name=g.name,
            steam_appid=g.steam_appid,
            playtime_minutes=ug.playtime_minutes,
            header_image=g.header_image,
            igdb_cover_url=g.igdb_cover_url,
        )
        for ug, g in year_rows
    ]

    # ── Genre distribution ────────────────────────────────────────────────────
    genre_rows = (
        db.query(Game.genres)
        .join(UserGame, UserGame.game_id == Game.id)
        .filter(
            UserGame.user_id == user.id,
            UserGame.hidden.is_(False),
            Game.genres.isnot(None),
        )
        .all()
    )
    genre_counter: Counter = Counter()
    for (genres,) in genre_rows:
        if genres:
            genre_counter.update(genres)
    top_genres = [{"genre": g, "count": c} for g, c in genre_counter.most_common(10)]

    # ── Actively Playing count (rolling user-configured window) ───────────────
    act_settings = activity.load_settings(db, user.id)
    last_played_rows = (
        db.query(UserGame.last_played)
        .filter(
            UserGame.user_id == user.id,
            UserGame.hidden.is_(False),
            UserGame.last_played.isnot(None),
        )
        .all()
    )
    active_count = sum(
        1
        for (lp,) in last_played_rows
        if activity.is_active(lp, window_days=act_settings.active_window_days)
    )

    # ── Assemble ──────────────────────────────────────────────────────────────
    result = LibraryStats(
        total_games=agg.total_games or 0,
        total_playtime_hours=round((agg.total_playtime or 0) / 60, 1),
        avg_playtime_hours=round(float(agg.avg_playtime or 0) / 60, 1),
        library_since_year=library_since_year,
        recently_active_count=agg.recently_active or 0,
        active_count=active_count,
        active_window_days=act_settings.active_window_days,
        played_count=agg.played_count or 0,
        playing_count=agg.playing_count or 0,
        backlog_count=agg.backlog_count or 0,
        paused_count=agg.paused_count or 0,
        abandoned_count=agg.abandoned_count or 0,
        total_achievements_unlocked=agg.total_unlocked or 0,
        total_achievements_possible=agg.total_possible or 0,
        perfect_games=agg.perfect_games or 0,
        perfect_games_achievement_count=agg.perfect_ach_count or 0,
        games_with_achievements=agg.games_with_ach or 0,
        games_no_achievement_system=agg.games_no_ach_system or 0,
        avg_achievement_completion=round(float(agg.avg_completion_pct or 0), 1),
        avg_rarity_score=round(float(avg_rarity or 0), 1),
        top_played=top_played,
        top_played_this_year=top_played_this_year,
        top_genres=top_genres,
    )

    if rc:
        try:
            rc.setex(cache_key, _STATS_TTL, result.model_dump_json())
        except Exception:
            pass

    return result
