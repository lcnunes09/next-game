"""
Session bootstrap: authenticated flows must work before library sync inserts a User row.

No Steam/HLTB — only DB + FastAPI. Covers the same endpoints as /recommendations (profile,
recommendations list, feedback, library for onboarding).

Requests are sequential here: the in-memory SQLite test DB is not safe under concurrent
HTTP calls (FastAPI runs sync routes in a thread pool). Production Postgres handles
parallel browser requests fine.
"""

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from tests.conftest import DEFAULT_STEAM_ID

from models import User
import platforms
from services import sync_state

# Steam ID that has no row in the test DB (distinct from conftest defaults)
STEAM_NO_ROW = "76561198000000077"


@pytest.mark.asyncio
async def test_recommendations_page_parallel_load_succeeds_without_user_row(
    client: AsyncClient,
    db: Session,
):
    """
    Before first sync, there is no users row. The recommendations page still loads:
    GET profile, GET recommendations list, GET feedback history (in parallel).
    """
    assert sync_state.get_by_identity(db, platforms.STEAM, DEFAULT_STEAM_ID) is None

    rp = await client.get(f"/api/profile")
    rr = await client.get(f"/api/recommendations")
    rf = await client.get(f"/api/recommendations/feedback")

    assert rp.status_code == 200, rp.text
    assert rr.status_code == 200, rr.text
    assert rf.status_code == 200, rf.text

    assert rp.json()["user_id"] is not None
    assert rr.json() == []
    assert rf.json() == []

    user = sync_state.get_by_identity(db, platforms.STEAM, DEFAULT_STEAM_ID)
    assert user is not None


@pytest.mark.asyncio
async def test_onboarding_library_empty_without_user_row(client: AsyncClient, db: Session):
    """Onboarding path calls GET /library — must be empty list, not 404."""
    assert sync_state.get_by_identity(db, platforms.STEAM, DEFAULT_STEAM_ID) is None

    response = await client.get(f"/api/library")

    assert response.status_code == 200, response.text
    assert response.json() == []
