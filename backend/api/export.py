"""
NotebookLM export API endpoints (see specs/notebook-export.md).

Progress and generated Markdown payloads are stored in Redis with a 15-minute
TTL so all API workers share the same state without a database migration. When
Redis is unreachable (for example in isolated tests), a thread-safe in-memory
store keeps the flow working inside the current process.
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from api.deps import current_user
from config import get_settings
from models import User
from schemas import (
    NotebookExportPayloadRead,
    NotebookExportStatusRead,
)
from services.notebook_export import build_notebook_export
from services.redis_client import safe_redis_from_url

router = APIRouter()
logger = logging.getLogger(__name__)
settings = get_settings()

EXPORT_TTL_SECONDS = 900

_mem_lock = threading.Lock()
_mem_status: dict[int, dict[str, Any]] = {}
_mem_payload: dict[int, dict[str, Any]] = {}


def _status_key(user_id: int) -> str:
    return f"notebook_export:status:{user_id}"


def _payload_key(user_id: int) -> str:
    return f"notebook_export:payload:{user_id}"


def _idle_status() -> dict[str, Any]:
    return {"status": "idle", "progress": 0, "step": ""}


def _get_redis():
    return safe_redis_from_url(settings.redis_url)


def _save_status(user_id: int, data: dict[str, Any]) -> None:
    with _mem_lock:
        _mem_status[user_id] = dict(data)
    client = _get_redis()
    if client is not None:
        try:
            client.set(_status_key(user_id), json.dumps(data, ensure_ascii=False), ex=EXPORT_TTL_SECONDS)
        except Exception:
            logger.debug("Failed to persist notebook export status to Redis", exc_info=True)


def _load_status(user_id: int) -> dict[str, Any]:
    client = _get_redis()
    if client is not None:
        try:
            raw = client.get(_status_key(user_id))
            if raw:
                return json.loads(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw)
        except Exception:
            logger.debug("Failed to read notebook export status from Redis", exc_info=True)
    with _mem_lock:
        existing = _mem_status.get(user_id)
        return dict(existing) if existing else _idle_status()


def _save_payload(user_id: int, payload: dict[str, Any]) -> None:
    with _mem_lock:
        _mem_payload[user_id] = dict(payload)
    client = _get_redis()
    if client is not None:
        try:
            client.set(_payload_key(user_id), json.dumps(payload, ensure_ascii=False), ex=EXPORT_TTL_SECONDS)
        except Exception:
            logger.debug("Failed to persist notebook export payload to Redis", exc_info=True)


def _load_payload(user_id: int) -> dict[str, Any] | None:
    client = _get_redis()
    if client is not None:
        try:
            raw = client.get(_payload_key(user_id))
            if raw:
                return json.loads(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw)
        except Exception:
            logger.debug("Failed to read notebook export payload from Redis", exc_info=True)
    with _mem_lock:
        existing = _mem_payload.get(user_id)
        return dict(existing) if existing else None


def _run_notebook_export_bg(user_id: int, started_at: str) -> None:
    from database import SessionLocal

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == user_id).first()
        if user is None:
            _save_status(user_id, {
                "status": "error",
                "progress": 0,
                "step": "Export failed",
                "started_at": started_at,
                "completed_at": datetime.now(timezone.utc).isoformat(),
                "error": "Account could not be found.",
            })
            return

        def on_progress(pct: int, step: str) -> None:
            _save_status(user_id, {
                "status": "running",
                "progress": pct,
                "step": step,
                "started_at": started_at,
            })

        result = build_notebook_export(user=user, db=db, progress_cb=on_progress)
        payload = {
            "generated_at": result.generated_at,
            "total_bytes": result.total_bytes,
            "part_count": len(result.files),
            "files": [
                {
                    "filename": f.filename,
                    "content": f.content,
                    "size_bytes": f.size_bytes,
                }
                for f in result.files
            ],
        }
        _save_payload(user_id, payload)

        s = result.stats
        summary = {
            "generated_at": result.generated_at,
            "total_bytes": result.total_bytes,
            "part_count": len(result.files),
            "files": [{"filename": f.filename, "size_bytes": f.size_bytes} for f in result.files],
            "game_count": s.game_count,
            "wishlist_count": s.wishlist_count,
            "review_count": s.review_count,
            "note_count": s.note_count,
            "recommendation_count": s.recommendation_count,
            "feedback_count": s.feedback_count,
            "chat_session_count": s.chat_session_count,
            "chat_message_count": s.chat_message_count,
        }
        _save_status(user_id, {
            "status": "done",
            "progress": 100,
            "step": "Export ready",
            "started_at": started_at,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "summary": summary,
        })
    except Exception:
        logger.exception("NotebookLM export failed for user_id=%s", user_id)
        _save_status(user_id, {
            "status": "error",
            "progress": 0,
            "step": "Export failed",
            "started_at": started_at,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "error": "Could not generate the export right now. Please try again.",
        })
    finally:
        db.close()


@router.post("/notebook/start", response_model=NotebookExportStatusRead)
def start_notebook_export(
    background_tasks: BackgroundTasks,
    user: User = Depends(current_user),
):
    current = _load_status(user.id)
    if current.get("status") == "running":
        return current

    started_at = datetime.now(timezone.utc).isoformat()
    initial = {
        "status": "running",
        "progress": 0,
        "step": "Starting export...",
        "started_at": started_at,
    }
    _save_status(user.id, initial)
    background_tasks.add_task(_run_notebook_export_bg, user.id, started_at)
    return initial


@router.get("/notebook/status", response_model=NotebookExportStatusRead)
def get_notebook_export_status(user: User = Depends(current_user)):
    return _load_status(user.id)


@router.get("/notebook/download", response_model=NotebookExportPayloadRead)
def download_notebook_export(user: User = Depends(current_user)):
    payload = _load_payload(user.id)
    if payload is None:
        raise HTTPException(
            status_code=404,
            detail="No completed export is available. Generate a new export first.",
        )
    return payload
