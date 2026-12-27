"""
Dataset management API — collect Steam reviews, generate training pairs, export.

Endpoints:
  POST /{steam_id}/pull-library   Pull reviews for all games in user's library
  POST /expand                    Pull reviews for top Steam/IGDB games (no auth needed)
  GET  /stats                     Overall dataset statistics
  GET  /search?q=                 Check if a game is covered
  GET  /export                    Download training data as JSONL (Alpaca format)
  GET  /model-status              Ollama model info + download status
"""
import json
import logging
import asyncio
from io import StringIO
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Body, Depends, BackgroundTasks, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import func, distinct

from database import get_db
from api.deps import current_steam_id, current_user
from api.igdb import apply_manual_igdb_match, IgdbUrlError
from models import User, Game, UserGame, GameReview
from schemas import GameRead
from services import call_policy
from services.rate_limiter import RateLimitTimeout
from services.steam_reviews import fetch_reviews, build_training_pair
from config import get_settings

router = APIRouter()
logger = logging.getLogger(__name__)
settings = get_settings()

# In-memory job tracker
_pull_jobs: dict[str, dict] = {}  # steam_id → {status, total, done, errors}


# ── Pull library reviews ─────────────────────────────────────────────────────

@router.post("/pull-library")
def pull_library_reviews(
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    force: bool = False,
    steam_id: str = Depends(current_steam_id),
    user: User = Depends(current_user),
):
    if not user:
        return {"error": "User not found"}
    if _pull_jobs.get(steam_id, {}).get("status") == "running":
        job = dict(_pull_jobs[steam_id])
        job["status"] = "already_running"
        return job

    all_games = (
        db.query(Game)
        .join(UserGame)
        .filter(UserGame.user_id == user.id)
        .all()
    )

    if not force:
        # Only pull games that have no reviews yet
        covered = {r.steam_appid for r in db.query(GameReview.steam_appid).distinct().all()}
        games = [g for g in all_games if g.steam_appid not in covered]
        skipped = len(all_games) - len(games)
    else:
        games = all_games
        skipped = 0

    if not games:
        return {
            "status": "nothing_new",
            "total": 0,
            "done": 0,
            "errors": 0,
            "skipped": skipped,
            "message": "All games in your library already have reviews in the dataset.",
        }

    _pull_jobs[steam_id] = {
        "status": "running",
        "total": len(games),
        "done": 0,
        "errors": 0,
        "skipped": skipped,
        "cancel": False,
    }
    background_tasks.add_task(_pull_library_bg, steam_id, [(g.steam_appid, g.name, g) for g in games])
    return {"status": "started", "total": len(games), "skipped": skipped}


@router.post("/cancel-pull")
def cancel_pull(steam_id: str = Depends(current_steam_id)):
    job = _pull_jobs.get(steam_id)
    if not job or job.get("status") != "running":
        return {"status": "not_running"}
    job["cancel"] = True
    return {"status": "cancelling"}


@router.get("/pull-status")
def pull_status(steam_id: str = Depends(current_steam_id)):
    return _pull_jobs.get(steam_id, {"status": "idle"})


_STOP_REASONS = {
    call_policy.SYNC_CAP: "This run reached its limit of Steam requests; run it again later to continue.",
    call_policy.DAILY_CAP: "Today's limit of Steam requests is used up; run it again tomorrow to continue.",
    call_policy.PAUSED: "Steam asked to slow down, so requests are resting; run it again later to continue.",
    call_policy.BREAKER_OPEN: "Steam kept failing, so requests are paused for a while; run it again later.",
    call_policy.THROTTLED: "Steam asked to slow down; run it again later to continue.",
    call_policy.FAILED: "Steam did not answer properly; run it again later to continue.",
}


def _stop_reason(exc: Exception) -> str:
    """Why a pull stopped early, in plain words, so it never looks like a person cancelled it."""
    return _STOP_REASONS.get(getattr(exc, "reason", None), "Steam requests were not available; run it again later.")


@call_policy.in_metadata_run
def _pull_library_bg(steam_id: str, games: list[tuple[int, str, object]]):
    from database import SessionLocal
    from services.rate_limiter import RateLimitTimeout
    db = SessionLocal()
    job = _pull_jobs[steam_id]
    job["log"] = []        # per-game results
    job["no_reviews"] = [] # games with 0 reviews on Steam (not an error)
    try:
        for i, (appid, name, game) in enumerate(games):
            if job.get("cancel"):
                job["status"] = "cancelled"
                logger.info("Pull cancelled for %s after %d/%d games", steam_id, job["done"], job["total"])
                return
            try:
                reviews = asyncio.run(fetch_reviews(appid, num=25))
                saved = _save_reviews(db, appid, name, reviews, "library", game)
                if saved == 0 and not reviews:
                    job["no_reviews"].append({"appid": appid, "name": name, "reason": "no reviews on Steam"})
                    job["log"].append({"appid": appid, "name": name, "status": "no_reviews", "count": 0})
                elif saved == 0:
                    job["log"].append({"appid": appid, "name": name, "status": "already_saved", "count": 0})
                else:
                    job["log"].append({"appid": appid, "name": name, "status": "ok", "count": saved})
                job["done"] += 1
            except RateLimitTimeout as exc:
                # Budget exhausted, not just this game — every remaining
                # game would wait on the same drained bucket. Stop cleanly;
                # a re-run picks up the games still missing reviews.
                logger.info("Library review pull stopping early — rate limit budget exhausted "
                            "(%d/%d processed)", job["done"], job["total"])
                job["status"] = "cancelled"
                job["stopped_reason"] = _stop_reason(exc)
                return
            except Exception as exc:
                short = str(exc).split("\n")[0][:120]
                logger.warning("Review pull failed for %s (%s): %s", name, appid, exc)
                db.rollback()  # reset poisoned session so next game can proceed
                job["log"].append({"appid": appid, "name": name, "status": "error", "count": 0, "reason": short})
                job["errors"] += 1
                job["done"] += 1
        job["status"] = "done"
        # Auto-trigger embedding generation for any new reviews
        if job["done"] > 0:
            import threading
            threading.Thread(target=_embed_reviews_bg, daemon=True).start()
    except Exception:
        logger.exception("Library review pull failed for %s", steam_id)
        job["status"] = "error"
    finally:
        db.close()


# ── Expand to popular games ──────────────────────────────────────────────────

_expand_job: dict = {"status": "idle"}

@router.post("/expand")
def expand_dataset(
    background_tasks: BackgroundTasks,
    limit: int = Query(default=100, le=500),
    db: Session = Depends(get_db),
):
    if _expand_job.get("status") == "running":
        job = dict(_expand_job)
        job["status"] = "already_running"
        return job
    _expand_job.update({"status": "running", "total": limit, "done": 0, "errors": 0})
    background_tasks.add_task(_expand_bg, limit)
    return {"status": "started", "limit": limit}


@router.get("/expand-status")
def expand_status():
    return _expand_job


@call_policy.in_metadata_run
def _expand_bg(limit: int):
    """
    Pull reviews for top-rated games on IGDB that are NOT already covered.
    Falls back to a curated Steam top-sellers list if IGDB is unavailable.
    """
    from database import SessionLocal
    from services.rate_limiter import RateLimitTimeout
    db = SessionLocal()
    try:
        # Games already in our DB (don't re-pull)
        existing_appids = {r.steam_appid for r in db.query(GameReview.steam_appid).distinct()}

        # Try to get top games via IGDB
        candidates = _get_top_games_igdb(db, limit * 2)

        if not candidates:
            # Fallback: use popular Steam appids (curated list of well-known games)
            candidates = _POPULAR_STEAM_APPIDS[:limit * 2]

        to_fetch = [(aid, name) for aid, name in candidates if aid not in existing_appids][:limit]
        _expand_job["total"] = len(to_fetch)

        for appid, name in to_fetch:
            try:
                reviews = asyncio.run(fetch_reviews(appid, num=25))
                if reviews:
                    game = db.query(Game).filter(Game.steam_appid == appid).first()
                    _save_reviews(db, appid, name, reviews, "expanded", game)
                _expand_job["done"] += 1
            except RateLimitTimeout as exc:
                logger.info("Expand dataset job stopping early — rate limit budget exhausted "
                            "(%d/%d processed)", _expand_job["done"], _expand_job["total"])
                _expand_job["status"] = "done"
                _expand_job["stopped_reason"] = _stop_reason(exc)
                return
            except Exception as exc:
                logger.warning("Expand pull failed for %s: %s", name, exc)
                db.rollback()  # reset session after any failure
                _expand_job["errors"] += 1
                _expand_job["done"] += 1

        _expand_job["status"] = "done"
    except Exception:
        logger.exception("Expand dataset job failed")
        _expand_job["status"] = "error"
    finally:
        db.close()


def _get_top_games_igdb(db: Session, limit: int) -> list[tuple[int, str]]:
    """Return top-rated IGDB-enriched games (steam_appid, name) not yet in library."""
    rows = (
        db.query(Game.steam_appid, Game.name)
        .filter(Game.igdb_rating >= 75, Game.igdb_rating_count >= 50)
        .order_by(Game.igdb_rating.desc())
        .limit(limit)
        .all()
    )
    return [(r.steam_appid, r.name) for r in rows]


# Curated fallback: well-known Steam game appids worth having reviews for
_POPULAR_STEAM_APPIDS = [
    (1245620, "Elden Ring"),
    (570, "Dota 2"),
    (730, "Counter-Strike 2"),
    (1091500, "Cyberpunk 2077"),
    (271590, "GTA V"),
    (1172470, "Apex Legends"),
    (252950, "Rocket League"),
    (435150, "Divinity: Original Sin 2"),
    (292030, "The Witcher 3"),
    (367520, "Hollow Knight"),
    (814380, "Sekiro"),
    (1174180, "Red Dead Redemption 2"),
    (578080, "PUBG"),
    (1938090, "Baldur's Gate 3"),
]


# ── Helper: save reviews + generate pairs ───────────────────────────────────

def _save_reviews(db, appid: int, name: str, reviews: list[dict], source: str, game=None):
    # Check globally — Steam review_ids are globally unique across all games.
    # Checking per-appid would miss cross-game duplicates and trigger the constraint.
    existing_ids = {r.review_id for r in db.query(GameReview.review_id).all()}

    game_meta = {}
    if game:
        game_meta = {
            "genres": game.genres or [],
            "themes": game.themes or [],
            "game_modes": game.game_modes or [],
            "developer": game.developer or "",
        }

    new_count = 0
    for rev in reviews:
        if rev["review_id"] in existing_ids:
            continue
        t_in, t_out = build_training_pair(name, game_meta, rev)
        db.add(GameReview(
            steam_appid=appid,
            game_name=name,
            review_id=rev["review_id"],
            review_text=rev["review_text"],
            voted_up=rev["voted_up"],
            votes_helpful=rev["votes_helpful"],
            author_playtime_hours=rev["author_playtime_hours"],
            source=source,
            fetched_at=datetime.now(timezone.utc),
            training_input=t_in,
            training_output=t_out,
        ))
        existing_ids.add(rev["review_id"])  # prevent intra-batch duplicates too
        new_count += 1

    if new_count:
        db.commit()
    return new_count


# ── Stats ────────────────────────────────────────────────────────────────────

@router.get("/stats")
def dataset_stats(db: Session = Depends(get_db)):
    total_reviews = db.query(func.count(GameReview.id)).scalar() or 0
    library_reviews = db.query(func.count(GameReview.id)).filter(GameReview.source == "library").scalar() or 0
    expanded_reviews = db.query(func.count(GameReview.id)).filter(GameReview.source == "expanded").scalar() or 0
    games_covered = db.query(func.count(distinct(GameReview.steam_appid))).scalar() or 0
    training_pairs = db.query(func.count(GameReview.id)).filter(GameReview.training_input.isnot(None)).scalar() or 0
    positive_reviews = db.query(func.count(GameReview.id)).filter(GameReview.voted_up.is_(True)).scalar() or 0
    # Total games the user owns (via UserGame → Game join)
    library_games = db.query(func.count(distinct(Game.steam_appid))).join(
        UserGame, UserGame.game_id == Game.id
    ).scalar() or 0

    # How many of those owned games already have at least one library review
    library_covered = db.query(func.count(distinct(GameReview.steam_appid))).filter(
        GameReview.source == "library"
    ).scalar() or 0

    # HLTB enrichment stats
    total_catalog_games = db.query(func.count(Game.id)).scalar() or 0
    hltb_enriched_games = db.query(func.count(Game.id)).filter(Game.hltb_enriched_at.isnot(None)).scalar() or 0
    # Count games with actual HLTB data (not just checked)
    hltb_with_data = db.query(func.count(Game.id)).filter(
        Game.hltb_enriched_at.isnot(None),
        (Game.hltb_main.isnot(None) | Game.hltb_extra.isnot(None) | Game.hltb_completionist.isnot(None))
    ).scalar() or 0
    
    return {
        "total_reviews": total_reviews,
        "library_reviews": library_reviews,
        "expanded_reviews": expanded_reviews,
        "games_covered": games_covered,
        "library_games": library_games,
        "library_covered": library_covered,
        "training_pairs": training_pairs,
        "positive_reviews": positive_reviews,
        "negative_reviews": total_reviews - positive_reviews,
        "total_catalog_games": total_catalog_games,
        "hltb_enriched_games": hltb_enriched_games,
        "hltb_with_data": hltb_with_data,
    }


# ── Search ───────────────────────────────────────────────────────────────────

@router.get("/search")
def search_game(q: str = Query(..., min_length=1), db: Session = Depends(get_db)):
    q_lower = f"%{q.lower()}%"
    rows = (
        db.query(
            GameReview.steam_appid,
            GameReview.game_name,
            GameReview.source,
            func.count(GameReview.id).label("review_count"),
            func.avg(GameReview.author_playtime_hours).label("avg_playtime"),
        )
        .filter(func.lower(GameReview.game_name).like(q_lower))
        .group_by(GameReview.steam_appid, GameReview.game_name, GameReview.source)
        .order_by(func.count(GameReview.id).desc())
        .limit(10)
        .all()
    )
    return [
        {
            "steam_appid": r.steam_appid,
            "game_name": r.game_name,
            "source": r.source,
            "review_count": r.review_count,
            "avg_playtime_hours": round(r.avg_playtime or 0, 1),
        }
        for r in rows
    ]


# ── Export ───────────────────────────────────────────────────────────────────

@router.get("/export")
def export_training_data(
    format: str = Query(default="alpaca", pattern="^(alpaca|sharegpt)$"),
    source: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """
    Export training pairs as JSONL.
    alpaca format: {"instruction": ..., "input": ..., "output": ...}
    sharegpt format: {"conversations": [{"from": "human", "value": ...}, {"from": "gpt", "value": ...}]}
    """
    query = db.query(GameReview).filter(
        GameReview.training_input.isnot(None),
        GameReview.training_output.isnot(None),
    )
    if source:
        query = query.filter(GameReview.source == source)

    reviews = query.all()

    def generate():
        for r in reviews:
            if format == "alpaca":
                row = {
                    "instruction": "You are a gaming expert. Write a concise, honest insight about this game based on the provided player data.",
                    "input": r.training_input,
                    "output": r.training_output,
                }
            else:  # sharegpt
                row = {
                    "conversations": [
                        {"from": "human",  "value": r.training_input},
                        {"from": "gpt",    "value": r.training_output},
                    ]
                }
            yield json.dumps(row, ensure_ascii=False) + "\n"

    filename = f"nextgame_training_{format}_{datetime.now(timezone.utc).strftime('%Y%m%d')}.jsonl"
    return StreamingResponse(
        generate(),
        media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Semantic embeddings ──────────────────────────────────────────────────────

_embed_job: dict = {"status": "idle", "total": 0, "done": 0, "errors": 0}


@router.post("/embed")
def trigger_embed(background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    """Generate embeddings for all reviews that don't have one yet."""
    if _embed_job.get("status") == "running":
        job = dict(_embed_job)
        job["status"] = "already_running"
        return job

    pending = db.query(GameReview).filter(GameReview.embedding.is_(None)).count()
    if pending == 0:
        total = db.query(func.count(GameReview.id)).scalar() or 0
        return {"status": "nothing_new", "total": total, "done": total, "errors": 0}

    _embed_job.update({"status": "running", "total": pending, "done": 0, "errors": 0})
    background_tasks.add_task(_embed_reviews_bg)
    return {"status": "started", "total": pending}


@router.get("/embed-status")
def embed_status():
    return _embed_job


def _embed_reviews_bg():
    """Background task: embed all reviews without an embedding in batches."""
    from database import SessionLocal
    from services.embeddings import embed_batch, vec_to_bytes

    db = SessionLocal()
    BATCH = 64
    try:
        reviews = db.query(GameReview).filter(GameReview.embedding.is_(None)).all()
        _embed_job["total"] = len(reviews)

        for i in range(0, len(reviews), BATCH):
            batch = reviews[i : i + BATCH]
            texts = [r.review_text for r in batch]
            try:
                vecs = embed_batch(texts)
                for rev, vec in zip(batch, vecs):
                    rev.embedding = vec_to_bytes(vec)
                db.commit()
                _embed_job["done"] += len(batch)
            except Exception as exc:
                logger.warning("Embedding batch %d failed: %s", i, exc)
                db.rollback()
                _embed_job["errors"] += len(batch)
                _embed_job["done"] += len(batch)

        _embed_job["status"] = "done"
    except Exception:
        logger.exception("Embedding generation failed")
        _embed_job["status"] = "error"
    finally:
        db.close()


# ── Model status ─────────────────────────────────────────────────────────────

@router.get("/model-status")
async def model_status():
    """Return info about the configured Ollama model and whether it's downloaded."""
    if not settings.ai_enabled:
        # Nothing is running to ask; do not try to reach Ollama.
        return {"configured": settings.ollama_model, "status": "disabled"}
    try:
        import httpx
        
        # Use async httpx with a 5-second timeout instead of blocking ollama client
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{settings.ollama_base_url}/api/tags")
            resp.raise_for_status()
            models_resp = resp.json()
        
        available = {m["model"]: m for m in models_resp.get("models", [])}

        configured = settings.ollama_model
        configured_base = configured.split(":")[0]

        # Find if configured model (or base name match) is available
        matched_key = next(
            (k for k in available if k.split(":")[0] == configured_base), None
        )

        if matched_key:
            m = available[matched_key]
            size_gb = round(m.get("size", 0) / 1e9, 1)
            return {
                "configured": configured,
                "active": matched_key,
                "downloaded": True,
                "size_gb": size_gb,
                "status": "ready",
            }
        else:
            return {
                "configured": configured,
                "active": "mistral:7b",
                "downloaded": False,
                "status": "downloading",
                "note": f"{configured} is still downloading. Using mistral:7b as fallback.",
            }
    except httpx.TimeoutException:
        return {"configured": settings.ollama_model, "status": "timeout", "error": "Ollama request timed out after 5s"}
    except Exception as exc:
        return {"configured": settings.ollama_model, "status": "unreachable", "error": str(exc)}


# ── HLTB Enrichment ──────────────────────────────────────────────────────────
#
# No manual "start" endpoint on purpose: enrich_hltb_task already runs hourly
# on its own (see celery_app.py's beat_schedule), always at the same
# rate-limited pace regardless of who queues it — a manual trigger couldn't
# get a specific game done sooner (that's what the on-demand path in
# catalog.py's enrich_catalog_game is for, via the INTERACTIVE lane) or
# raise the overall throughput (still capped at the same shared bucket), so
# it would only ever change *when* the next scheduled batch happens, not
# what it does. Still cancellable below, since the scheduled run itself can
# be mid-flight when a user wants it stopped.

@router.post("/cancel-hltb-enrichment")
def cancel_hltb_enrichment():
    """Signals a running enrich_hltb_task to stop after its current game —
    the task checks this flag once per iteration, same as MasterDatabaseSection's
    own cancel flow."""
    from services.redis_client import safe_redis_from_url
    redis_client = safe_redis_from_url(settings.redis_url)
    if redis_client:
        redis_client.set("hltb_enrichment_cancel", "1", ex=3600)
    return {"status": "cancelling"}


@router.get("/hltb-enrichment-status")
def hltb_enrichment_status(db: Session = Depends(get_db)):
    """
    Return HLTB enrichment progress: total unenriched, currently processing, and task ID.
    Uses Redis to track real-time progress from the Celery task.

    Always includes `last_checked_at` — the most recent hltb_enriched_at
    across the whole catalog, from ANY source (this task, the hourly Beat
    schedule that runs it, Recheck Unmatched's retry pass, or someone
    opening a game). Between runs there is deliberately nothing "in
    progress" to show — enrich_hltb_task only runs manually or once an hour
    (:30 past) — so this is the one signal that proves background work is
    actually happening rather than the whole system having gone silent.
    """
    from services.redis_client import safe_redis_from_url

    # Get total unenriched count
    total_unenriched = db.query(Game).filter(Game.hltb_enriched_at.is_(None)).count()
    last_checked_at = db.query(func.max(Game.hltb_enriched_at)).scalar()
    last_checked_at_iso = last_checked_at.isoformat() if last_checked_at else None

    # Check Redis for active task progress
    try:
        redis_client = safe_redis_from_url(settings.redis_url)
        progress_data = redis_client.get("hltb_enrichment_progress") if redis_client else None

        if progress_data:
            # Format: "done:total:task_id"
            parts = progress_data.decode().split(":")
            if len(parts) == 3:
                done, batch_total, task_id = parts
                return {
                    "status": "running",
                    "done": int(done),
                    "total": int(batch_total),
                    "task_id": task_id,
                    "total_unenriched": total_unenriched,
                    "last_checked_at": last_checked_at_iso,
                }
        # Not running here, but the shared HLTB bucket might be held by
        # Recheck Unmatched's own HLTB phase instead — worth surfacing so
        # "why hasn't this started" has an answer.
        bucket_holder = redis_client.get("hltb_bucket_active") if redis_client else None
        if bucket_holder and total_unenriched > 0:
            return {
                "status": "idle",
                "total_unenriched": total_unenriched,
                "message": f"{total_unenriched} games need HLTB enrichment. Waiting — "
                           f"Recheck Unmatched Games is currently using the HowLongToBeat rate limit.",
                "blocked_by": bucket_holder.decode(),
                "last_checked_at": last_checked_at_iso,
            }
    except Exception:
        pass

    # No active task
    if total_unenriched > 0:
        return {
            "status": "idle",
            "total_unenriched": total_unenriched,
            "message": f"{total_unenriched} games need HLTB enrichment. Click 'Enrich HLTB' to start.",
            "last_checked_at": last_checked_at_iso,
        }
    else:
        return {
            "status": "complete",
            "total_unenriched": 0,
            "message": "All games have HLTB data.",
            "last_checked_at": last_checked_at_iso,
        }


# ── Recheck previously-unmatched games ────────────────────────────────────────

def _unmatched_counts(db: Session) -> dict:
    igdb_no_match = db.query(Game).filter(
        Game.igdb_enriched_at.isnot(None), Game.igdb_match_method.in_(["none", None]),
    ).count()
    hltb_no_match = db.query(Game).filter(
        Game.hltb_enriched_at.isnot(None),
        Game.hltb_main.is_(None), Game.hltb_extra.is_(None), Game.hltb_completionist.is_(None),
    ).count()
    appid_no_match = db.query(Game).filter(
        Game.steam_appid.is_(None), Game.igdb_id.isnot(None), Game.steam_appid_checked_at.isnot(None),
    ).count()
    return {
        "igdb_no_match": igdb_no_match,
        "hltb_no_match": hltb_no_match,
        "appid_no_match": appid_no_match,
        "total": igdb_no_match + hltb_no_match + appid_no_match,
    }


@router.post("/recheck-unmatched")
def trigger_recheck_unmatched(batch_size: int = Query(100, le=500)):
    """
    Manually re-attempt enrichment for games checked once before that came
    up with nothing — a matching-quality fix or an upstream library update
    (a scraper adapting to a site change, say) only helps a game once it's
    asked again, and nothing does that on its own.

    A best-effort early check, not the actual guard (the task itself
    guards against a race — see RECHECK_UNMATCHED_LOCK_KEY): queuing a
    second run while one is in progress wouldn't fail, but it would spend a
    whole Celery worker slot just to immediately no-op, and a double-click
    or a second open tab is common enough to worth telling apart from a
    real error.
    """
    try:
        from services.redis_client import safe_redis_from_url
        from tasks.sync_tasks import recheck_unmatched_task, RECHECK_UNMATCHED_LOCK_KEY
        redis_client = safe_redis_from_url(settings.redis_url)
        if redis_client and redis_client.get(RECHECK_UNMATCHED_LOCK_KEY):
            return {"status": "already_running", "message": "A recheck is already in progress."}
        recheck_unmatched_task.delay(batch_size=batch_size)
        return {"status": "queued", "message": f"Recheck queued (batch size: {batch_size})"}
    except Exception as e:
        logger.warning("Failed to queue unmatched recheck: %s", e)
        raise HTTPException(status_code=503, detail="Could not queue recheck. Is Celery running?")


@router.post("/cancel-recheck-unmatched")
def cancel_recheck_unmatched():
    """Signals a running recheck_unmatched_task to stop after its current
    game, across whichever of the three phases (IGDB/HLTB/Steam appid)
    it's in."""
    from services.redis_client import safe_redis_from_url
    redis_client = safe_redis_from_url(settings.redis_url)
    if redis_client:
        redis_client.set("recheck_unmatched_cancel", "1", ex=3600)
    return {"status": "cancelling"}


@router.get("/recheck-unmatched-status")
def recheck_unmatched_status(db: Session = Depends(get_db)):
    """Same shape as /hltb-enrichment-status: idle/running/complete, backed
    by the same "done:total:task_id" Redis progress-key convention."""
    from services.redis_client import safe_redis_from_url

    counts = _unmatched_counts(db)

    try:
        redis_client = safe_redis_from_url(settings.redis_url)
        progress_data = redis_client.get("recheck_unmatched_progress") if redis_client else None

        if progress_data:
            parts = progress_data.decode().split(":")
            if len(parts) == 3:
                done, batch_total, task_id = parts
                return {
                    "status": "running",
                    # done/batch_total describe the in-progress run itself;
                    # counts["total"] (below) is the overall still-unmatched
                    # count, a different number — keep both, don't let one
                    # silently clobber the other via the counts spread.
                    "done": int(done),
                    "batch_total": int(batch_total),
                    "task_id": task_id,
                    **counts,
                }
    except Exception:
        pass

    if counts["total"] > 0:
        return {
            "status": "idle",
            "message": f"{counts['total']} games came up empty on a previous check. Click 'Recheck' to try again.",
            **counts,
        }
    return {"status": "complete", "message": "Nothing to recheck.", **counts}


@router.get("/unmatched-igdb-games")
def unmatched_igdb_games(db: Session = Depends(get_db)):
    """
    The games behind the "N with no IGDB match" count above — source list for
    the manual-match modal. These already went through automatic search/
    scoring (via `enrich_game` or `recheck_unmatched_task`) and came up with
    nothing confident enough; a human pasting the real igdb.com link is the
    fallback for exactly this case.
    """
    games = (
        db.query(Game)
        .filter(Game.igdb_enriched_at.isnot(None), Game.igdb_match_method.in_(["none", None]))
        .order_by(Game.name)
        .all()
    )
    return {
        "games": [
            {
                "id": g.id,
                "name": g.name,
                "steam_appid": g.steam_appid,
                "release_year": g.release_year,
                "header_image": g.header_image,
            }
            for g in games
        ],
        "total": len(games),
    }


@router.post("/manual-igdb-match/{game_id}")
async def manual_igdb_match(game_id: int, url: str = Body(..., embed=True), db: Session = Depends(get_db)):
    game = db.query(Game).filter(Game.id == game_id).first()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    try:
        game = await apply_manual_igdb_match(game, db, url)
    except IgdbUrlError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RateLimitTimeout:
        raise HTTPException(status_code=503, detail="IGDB is busy right now — try again in a moment.")
    return {"game": GameRead.model_validate(game).model_dump(mode="json")}


@router.post("/ignore-igdb-match/{game_id}")
def ignore_igdb_match(game_id: int, db: Session = Depends(get_db)):
    """
    Permanently dismiss a game from the manual-match backlog — for things
    that genuinely will never be on IGDB (a launcher/companion app synced
    from Steam as if it were a game, a mod, a demo IGDB doesn't index
    separately). "ignored" is deliberately a distinct value from "none":
    both are excluded from `unmatched_igdb_games`/`igdb_no_match`/
    `recheck_unmatched_task`'s candidates (all three only ever select
    "none"/NULL), but recheck_unmatched_task resets "none" back to NULL to
    retry it — it never touches "ignored", so this game is never re-queued
    the way a genuine "checked, came up empty" game is.
    """
    game = db.query(Game).filter(Game.id == game_id).first()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    game.igdb_match_method = "ignored"
    db.commit()
    return {"status": "ignored", "game_id": game_id}
