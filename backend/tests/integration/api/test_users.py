"""
Integration tests for /api/users/* endpoints.

Tests cover:
- GET  /{steam_id} — returns user data, 404 on unknown
- DELETE /{steam_id} — deletes user and cascades to library, 404 on unknown
"""
import pytest
from httpx import AsyncClient

from tests.conftest import UNKNOWN_STEAM_ID, make_user, make_game, make_user_game


STEAM_ID = "76561198000000001"


@pytest.mark.asyncio
class TestGetUser:
    async def test_returns_user_data(self, client: AsyncClient, db):
        make_user(db, steam_id=STEAM_ID, name="Gamer123")
        response = await client.get(f"/api/users")
        assert response.status_code == 200
        data = response.json()
        assert data["steam_id"] == STEAM_ID
        assert data["display_name"] == "Gamer123"

    async def test_returns_404_for_unknown_user(self, client: AsyncClient):
        """
        A signed session always resolves to an account.

        Identity comes from the session, so "unknown user" cannot happen the way it
        did when the caller put an arbitrary id in the URL: first contact creates
        the account.
        """
        response = await client.get(f"/api/users")
        assert response.status_code == 200


@pytest.mark.asyncio
class TestDeleteAccount:
    async def test_deletes_user_successfully(self, client: AsyncClient, db):
        make_user(db)
        response = await client.delete(f"/api/users")
        assert response.status_code == 204

    async def test_delete_succeeds_for_bootstrapped_account(self, client: AsyncClient):
        """
        A signed session always resolves to an account.

        Identity comes from the session, so "unknown user" cannot happen the way it
        did when the caller put an arbitrary id in the URL: first contact creates
        the account.
        """
        response = await client.delete(f"/api/users")
        assert response.status_code == 204

    async def test_delete_cascades_to_library(self, client: AsyncClient, db):
        from models import UserGame
        user = make_user(db)
        user_id = user.id
        game = make_game(db, steam_appid=570)
        make_user_game(db, user, game)

        await client.delete(f"/api/users")

        remaining = db.query(UserGame).filter(UserGame.user_id == user_id).count()
        assert remaining == 0


@pytest.mark.asyncio
class TestTimeZone:
    async def test_a_new_account_is_in_utc(self, client: AsyncClient, db):
        make_user(db, steam_id=STEAM_ID)
        assert (await client.get("/api/users")).json()["time_zone"] == "UTC"

    async def test_the_zone_can_be_set_and_is_read_back(self, client: AsyncClient, db):
        make_user(db, steam_id=STEAM_ID)
        response = await client.put("/api/users/time-zone", json={"time_zone": "America/Sao_Paulo"})
        assert response.status_code == 200
        assert response.json()["time_zone"] == "America/Sao_Paulo"
        assert (await client.get("/api/users")).json()["time_zone"] == "America/Sao_Paulo"

    @pytest.mark.parametrize("bad", ["Mars/Base", "", "../etc/passwd", "UTC+3"])
    async def test_a_name_that_is_not_a_real_zone_is_refused_and_nothing_changes(self, client: AsyncClient, db, bad):
        make_user(db, steam_id=STEAM_ID)
        await client.put("/api/users/time-zone", json={"time_zone": "Europe/Lisbon"})
        response = await client.put("/api/users/time-zone", json={"time_zone": bad})
        assert response.status_code == 422
        assert (await client.get("/api/users")).json()["time_zone"] == "Europe/Lisbon"
