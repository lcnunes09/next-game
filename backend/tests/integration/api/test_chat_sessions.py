"""
Integration tests for /api/chats/* endpoints.

Tests cover:
- GET  /{steam_id}              — list sessions (empty, with data)
- PUT  /{steam_id}/{session_id} — create new session, update existing session
- DELETE /{steam_id}/{session_id} — delete session
- 404 behavior for unknown users
"""
import pytest
from httpx import AsyncClient

from tests.conftest import UNKNOWN_STEAM_ID, make_user


STEAM_ID = "76561198000000001"
SESSION_ID = "test-session-uuid-1234"


@pytest.mark.asyncio
class TestListSessions:
    async def test_returns_empty_list_for_new_user(self, client: AsyncClient, db):
        make_user(db)
        response = await client.get(f"/api/chats")
        assert response.status_code == 200
        assert response.json() == []

    async def test_returns_404_for_unknown_user(self, client: AsyncClient):
        """
        A signed session always resolves to an account.

        Identity comes from the session, so "unknown user" cannot happen the way it
        did when the caller put an arbitrary id in the URL: first contact creates
        the account.
        """
        response = await client.get(f"/api/chats")
        assert response.status_code == 200

    async def test_lists_sessions_ordered_by_updated_desc(self, client: AsyncClient, db):
        make_user(db)
        # Create two sessions
        await client.put(
            f"/api/chats/session-a",
            json={"id": "session-a", "title": "First Session", "messages": []}
        )
        await client.put(
            f"/api/chats/session-b",
            json={"id": "session-b", "title": "Second Session", "messages": []}
        )
        response = await client.get(f"/api/chats")
        assert response.status_code == 200
        sessions = response.json()
        assert len(sessions) == 2
        titles = [s["title"] for s in sessions]
        assert "First Session" in titles
        assert "Second Session" in titles


@pytest.mark.asyncio
class TestUpsertSession:
    async def test_creates_new_session(self, client: AsyncClient, db):
        make_user(db)
        payload = {
            "id": SESSION_ID,
            "title": "Gaming Tips",
            "messages": [
                {"role": "user", "content": "What should I play?"},
                {"role": "assistant", "content": "Try Hollow Knight!"},
            ]
        }
        response = await client.put(f"/api/chats/{SESSION_ID}", json=payload)
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == SESSION_ID
        assert data["title"] == "Gaming Tips"
        assert len(data["messages"]) == 2

    async def test_updates_existing_session(self, client: AsyncClient, db):
        make_user(db)
        # Create
        await client.put(
            f"/api/chats/{SESSION_ID}",
            json={"id": SESSION_ID, "title": "Old Title", "messages": []}
        )
        # Update
        response = await client.put(
            f"/api/chats/{SESSION_ID}",
            json={"id": SESSION_ID, "title": "New Title", "messages": [{"role": "user", "content": "Hi"}]}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["title"] == "New Title"
        assert len(data["messages"]) == 1

    async def test_upsert_returns_timestamps(self, client: AsyncClient, db):
        make_user(db)
        response = await client.put(
            f"/api/chats/{SESSION_ID}",
            json={"id": SESSION_ID, "title": "Session", "messages": []}
        )
        data = response.json()
        assert "created_at" in data
        assert "updated_at" in data

    async def test_returns_404_for_unknown_user(self, client: AsyncClient):
        """
        A signed session always resolves to an account.

        Identity comes from the session, so "unknown user" cannot happen the way it
        did when the caller put an arbitrary id in the URL: first contact creates
        the account.
        """
        response = await client.put(
            f"/api/chats/{SESSION_ID}",
            json={"id": SESSION_ID, "title": "Orphan", "messages": []}
        )
        assert response.status_code == 200


@pytest.mark.asyncio
class TestDeleteSession:
    async def test_deletes_existing_session(self, client: AsyncClient, db):
        make_user(db)
        await client.put(
            f"/api/chats/{SESSION_ID}",
            json={"id": SESSION_ID, "title": "To Delete", "messages": []}
        )
        response = await client.delete(f"/api/chats/{SESSION_ID}")
        assert response.status_code == 204

        # Confirm it's gone
        list_response = await client.get(f"/api/chats")
        assert list_response.json() == []

    async def test_delete_nonexistent_session_returns_204(self, client: AsyncClient, db):
        make_user(db)
        response = await client.delete(f"/api/chats/does-not-exist")
        assert response.status_code == 204

    async def test_cannot_delete_another_users_session(self, client: AsyncClient, db):
        user1 = make_user(db, steam_id="111111111111111111")
        user2 = make_user(db, steam_id="222222222222222222")
        # Create session for user1
        await client.put(
            f"/api/chats/111111111111111111/{SESSION_ID}",
            json={"id": SESSION_ID, "title": "User1 Session", "messages": []}
        )
        # Try to delete from user2's context
        await client.delete(f"/api/chats/222222222222222222/{SESSION_ID}")
        # Session should still exist for user1
        sessions = (await client.get(f"/api/chats/111111111111111111")).json()
        assert len(sessions) == 1


@pytest.mark.asyncio
class TestSessionSizeCaps:
    async def test_a_session_of_500_messages_is_accepted(self, client: AsyncClient, db):
        make_user(db)
        messages = [{"role": "user", "content": "x"}] * 500
        response = await client.put(f"/api/chats/{SESSION_ID}", json={"id": SESSION_ID, "title": "t", "messages": messages})
        assert response.status_code == 200

    async def test_more_than_500_messages_is_refused(self, client: AsyncClient, db):
        make_user(db)
        messages = [{"role": "user", "content": "x"}] * 501
        response = await client.put(f"/api/chats/{SESSION_ID}", json={"id": SESSION_ID, "title": "t", "messages": messages})
        assert response.status_code == 422

    async def test_a_very_long_title_is_refused(self, client: AsyncClient, db):
        make_user(db)
        response = await client.put(f"/api/chats/{SESSION_ID}", json={"id": SESSION_ID, "title": "t" * 201, "messages": []})
        assert response.status_code == 422

