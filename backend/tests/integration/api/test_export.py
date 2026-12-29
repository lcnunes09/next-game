"""Integration tests for /api/export/notebook/* endpoints (see specs/notebook-export.md)."""
import pytest
from httpx import ASGITransport, AsyncClient

from api import export as export_api
from main import app
from tests.conftest import make_game, make_user, make_user_game


@pytest.fixture(autouse=True)
def clear_export_memory():
    with export_api._mem_lock:
        export_api._mem_status.clear()
        export_api._mem_payload.clear()
    yield
    with export_api._mem_lock:
        export_api._mem_status.clear()
        export_api._mem_payload.clear()


@pytest.mark.asyncio
class TestNotebookExportApi:
    async def test_requires_api_key(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
            resp = await anon.get("/api/export/notebook/status")
        assert resp.status_code == 401

    async def test_status_defaults_to_idle(self, client: AsyncClient, db):
        make_user(db)
        resp = await client.get("/api/export/notebook/status")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "idle"
        assert body["progress"] == 0

    async def test_download_returns_404_before_export_exists(self, client: AsyncClient, db):
        make_user(db)
        resp = await client.get("/api/export/notebook/download")
        assert resp.status_code == 404

    async def test_start_runs_export_and_download_returns_markdown(self, client: AsyncClient, db):
        user = make_user(db, steam_id="76561198000000001")
        game = make_game(db, steam_appid=555, name="Hollow Citadel", genres=["Indie"])
        make_user_game(db, user, game, playtime_minutes=90, status="playing", personal_rating=8)

        start_resp = await client.post("/api/export/notebook/start")
        assert start_resp.status_code == 200
        assert start_resp.json()["status"] in ("running", "done")

        status_resp = await client.get("/api/export/notebook/status")
        assert status_resp.status_code == 200
        status_body = status_resp.json()
        assert status_body["status"] == "done"
        assert status_body["progress"] == 100
        assert status_body["summary"]["game_count"] == 1
        assert status_body["summary"]["part_count"] == 1

        dl_resp = await client.get("/api/export/notebook/download")
        assert dl_resp.status_code == 200
        dl_body = dl_resp.json()
        assert dl_body["part_count"] == 1
        assert dl_body["files"][0]["filename"] == "next-game-notebook-export.md"
        assert "Hollow Citadel" in dl_body["files"][0]["content"]
        assert "76561198000000001" not in dl_body["files"][0]["content"]

    async def test_start_returns_existing_state_when_already_running(self, client: AsyncClient, db):
        user = make_user(db)
        export_api._save_status(user.id, {
            "status": "running",
            "progress": 42,
            "step": "Exporting library games",
            "started_at": "2026-12-29T00:00:00+00:00",
        })

        resp = await client.post("/api/export/notebook/start")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "running"
        assert body["progress"] == 42
        assert body["step"] == "Exporting library games"
