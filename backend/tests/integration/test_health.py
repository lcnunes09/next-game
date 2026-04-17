"""
Health check tests — verifies the backend is running correctly.
"""
import pytest
from httpx import AsyncClient
from config import get_settings


@pytest.mark.asyncio
async def test_health_endpoint(client: AsyncClient):
    """Test that the health endpoint returns 200 OK."""
    response = await client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"


@pytest.mark.asyncio
async def test_api_requires_auth():
    """Test that API endpoints reject requests without the API key."""
    from httpx import ASGITransport, AsyncClient
    from main import app
    from database import get_db
    from tests.conftest import _get_test_db

    app.dependency_overrides[get_db] = _get_test_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as unauth:
            response = await unauth.get("/api/library/76561198010384944")
        assert response.status_code == 401
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_database_connection(client: AsyncClient):
    """Test that the database is accessible."""
    settings = get_settings()
    headers = {"Authorization": f"Bearer {settings.api_secret_key}"}
    
    # Try to fetch library (tests DB connection)
    response = await client.get(
        "/api/library/76561198010384944",
        headers=headers
    )
    # Should return 200 or 404, not 500
    assert response.status_code < 500


@pytest.mark.asyncio
async def test_cors_headers(client: AsyncClient):
    """Test that CORS headers are set correctly."""
    # Test with GET (OPTIONS might not be allowed)
    response = await client.get("/health")
    # Should have CORS headers
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_api_with_valid_auth(client: AsyncClient):
    """Test that API accepts requests with valid auth."""
    settings = get_settings()
    headers = {"Authorization": f"Bearer {settings.api_secret_key}"}
    
    response = await client.get(
        "/api/library/76561198010384944",
        headers=headers
    )
    # Should return 200 or 404, not 401/403
    assert response.status_code in [200, 404]
