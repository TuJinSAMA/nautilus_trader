# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Integration tests for Strategy CRUD API endpoints."""

# Add nautilus_trader to path BEFORE any imports
import sys
from pathlib import Path

nautilus_root = Path(__file__).parent.parent.parent.parent
if str(nautilus_root) not in sys.path:
    sys.path.insert(0, str(nautilus_root))

import uuid

import pytest
from httpx import AsyncClient, ASGITransport
from sqlalchemy import delete

from app.main import app
from app.database import async_session_maker
from app.models import Strategy, User


@pytest.fixture
async def client():
    """Create async HTTP client for testing."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", timeout=30.0
    ) as ac:
        yield ac


@pytest.fixture
async def auth_token(client):
    """Create user and return auth token."""
    unique_email = f"test_{uuid.uuid4()}@example.com"

    register_response = await client.post(
        "/api/auth/register", json={"email": unique_email, "password": "testpassword123"}
    )
    assert register_response.status_code == 201

    login_response = await client.post(
        "/api/auth/login", json={"email": unique_email, "password": "testpassword123"}
    )
    assert login_response.status_code == 200

    data = login_response.json()
    return data["access_token"]


@pytest.fixture
async def valid_strategy_code():
    """Return valid strategy code for testing."""
    return '''
from dataclasses import dataclass
from nautilus_trader.config import StrategyConfig
from nautilus_trader.trading.strategy import Strategy


@dataclass(frozen=True)
class EmaCrossConfig(StrategyConfig):
    fast_period: int = 10
    slow_period: int = 20


class EmaCrossStrategy(Strategy):
    """EMA crossover strategy."""
    
    def on_start(self):
        pass
    
    def on_bar(self, bar):
        pass
    
    def on_stop(self):
        pass
'''


@pytest.mark.asyncio
class TestStrategyAPI:
    """Tests for Strategy CRUD API endpoints."""

    async def test_create_strategy_success(self, client, auth_token, valid_strategy_code):
        """Test creating a valid strategy."""
        headers = {"Authorization": f"Bearer {auth_token}"}

        response = await client.post(
            "/api/strategy/",
            headers=headers,
            json={
                "name": "Test EMA Strategy",
                "description": "A test EMA crossover strategy",
                "source_code": valid_strategy_code,
                "config_json": {"fast_period": 10, "slow_period": 20},
            },
        )

        assert response.status_code == 201
        data = response.json()
        assert "id" in data
        assert data["name"] == "Test EMA Strategy"
        assert data["class_name"] == "EmaCrossStrategy"
        assert data["config_class_name"] == "EmaCrossConfig"
        assert data["source_code"] == valid_strategy_code

    async def test_create_strategy_invalid_code(self, client, auth_token):
        """Test creating strategy with invalid code is rejected."""
        headers = {"Authorization": f"Bearer {auth_token}"}

        invalid_code = """
import os
from nautilus_trader.trading.strategy import Strategy


class BadStrategy(Strategy):
    pass
"""

        response = await client.post(
            "/api/strategy/",
            headers=headers,
            json={
                "name": "Bad Strategy",
                "description": "Strategy with forbidden import",
                "source_code": invalid_code,
                "config_json": {},
            },
        )

        assert response.status_code == 400
        assert "Strategy validation failed" in response.json()["detail"]
        assert "Forbidden import" in response.json()["detail"]

    async def test_create_strategy_syntax_error(self, client, auth_token):
        """Test creating strategy with syntax error is rejected."""
        headers = {"Authorization": f"Bearer {auth_token}"}

        syntax_error_code = """
from nautilus_trader.trading.strategy import Strategy

class BadStrategy(Strategy)
    pass
"""

        response = await client.post(
            "/api/strategy/",
            headers=headers,
            json={
                "name": "Syntax Error Strategy",
                "description": "Strategy with syntax error",
                "source_code": syntax_error_code,
                "config_json": {},
            },
        )

        assert response.status_code == 400
        assert "Syntax error" in response.json()["detail"]

    async def test_list_strategies_empty(self, client, auth_token):
        """Test listing strategies when user has none."""
        headers = {"Authorization": f"Bearer {auth_token}"}

        response = await client.get("/api/strategy/", headers=headers)

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 0
        assert len(data["strategies"]) == 0

    async def test_list_strategies_with_data(self, client, auth_token, valid_strategy_code):
        """Test listing strategies after creating some."""
        headers = {"Authorization": f"Bearer {auth_token}"}

        # Create two strategies
        for i in range(2):
            await client.post(
                "/api/strategy/",
                headers=headers,
                json={
                    "name": f"Strategy {i}",
                    "description": f"Test strategy {i}",
                    "source_code": valid_strategy_code,
                    "config_json": {},
                },
            )

        # List strategies
        response = await client.get("/api/strategy/", headers=headers)

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 2
        assert len(data["strategies"]) == 2

    async def test_get_strategy_by_id(self, client, auth_token, valid_strategy_code):
        """Test getting a specific strategy by ID."""
        headers = {"Authorization": f"Bearer {auth_token}"}

        # Create strategy
        create_response = await client.post(
            "/api/strategy/",
            headers=headers,
            json={
                "name": "Get Test Strategy",
                "description": "Strategy for get test",
                "source_code": valid_strategy_code,
                "config_json": {"fast_period": 15},
            },
        )
        assert create_response.status_code == 201
        strategy_id = create_response.json()["id"]

        # Get strategy
        get_response = await client.get(f"/api/strategy/{strategy_id}", headers=headers)

        assert get_response.status_code == 200
        data = get_response.json()
        assert data["id"] == strategy_id
        assert data["name"] == "Get Test Strategy"
        assert data["config_json"]["fast_period"] == 15

    async def test_get_nonexistent_strategy(self, client, auth_token):
        """Test getting a non-existent strategy returns 404."""
        headers = {"Authorization": f"Bearer {auth_token}"}

        fake_id = str(uuid.uuid4())
        response = await client.get(f"/api/strategy/{fake_id}", headers=headers)

        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    async def test_update_strategy(self, client, auth_token, valid_strategy_code):
        """Test updating a strategy."""
        headers = {"Authorization": f"Bearer {auth_token}"}

        # Create strategy
        create_response = await client.post(
            "/api/strategy/",
            headers=headers,
            json={
                "name": "Original Name",
                "description": "Original description",
                "source_code": valid_strategy_code,
                "config_json": {},
            },
        )
        assert create_response.status_code == 201
        strategy_id = create_response.json()["id"]

        # Update strategy
        updated_code = '''
from dataclasses import dataclass
from nautilus_trader.config import StrategyConfig
from nautilus_trader.trading.strategy import Strategy


@dataclass(frozen=True)
class UpdatedConfig(StrategyConfig):
    param: int = 100


class UpdatedStrategy(Strategy):
    """Updated strategy."""
    
    def on_bar(self, bar):
        pass
'''
        update_response = await client.put(
            f"/api/strategy/{strategy_id}",
            headers=headers,
            json={
                "name": "Updated Name",
                "description": "Updated description",
                "source_code": updated_code,
                "config_json": {"param": 100},
            },
        )

        assert update_response.status_code == 200
        data = update_response.json()
        assert data["name"] == "Updated Name"
        assert data["description"] == "Updated description"
        assert data["class_name"] == "UpdatedStrategy"
        assert data["config_class_name"] == "UpdatedConfig"

    async def test_update_strategy_invalid_code(self, client, auth_token, valid_strategy_code):
        """Test updating strategy with invalid code is rejected."""
        headers = {"Authorization": f"Bearer {auth_token}"}

        # Create strategy
        create_response = await client.post(
            "/api/strategy/",
            headers=headers,
            json={
                "name": "Valid Strategy",
                "description": "Valid strategy",
                "source_code": valid_strategy_code,
                "config_json": {},
            },
        )
        strategy_id = create_response.json()["id"]

        # Try to update with invalid code
        invalid_code = """
import subprocess
from nautilus_trader.trading.strategy import Strategy

class BadStrategy(Strategy):
    pass
"""
        update_response = await client.put(
            f"/api/strategy/{strategy_id}",
            headers=headers,
            json={
                "name": "Invalid Update",
                "description": "Invalid update",
                "source_code": invalid_code,
                "config_json": {},
            },
        )

        assert update_response.status_code == 400
        assert "Strategy validation failed" in update_response.json()["detail"]

    async def test_delete_strategy(self, client, auth_token, valid_strategy_code):
        """Test deleting a strategy."""
        headers = {"Authorization": f"Bearer {auth_token}"}

        # Create strategy
        create_response = await client.post(
            "/api/strategy/",
            headers=headers,
            json={
                "name": "To Delete",
                "description": "Strategy to delete",
                "source_code": valid_strategy_code,
                "config_json": {},
            },
        )
        strategy_id = create_response.json()["id"]

        # Delete strategy
        delete_response = await client.delete(f"/api/strategy/{strategy_id}", headers=headers)
        assert delete_response.status_code == 204

        # Verify it's deleted
        get_response = await client.get(f"/api/strategy/{strategy_id}", headers=headers)
        assert get_response.status_code == 404

    async def test_user_isolation(self, client, valid_strategy_code):
        """Test that users cannot access each other's strategies."""
        # Create first user
        user1_email = f"user1_{uuid.uuid4()}@example.com"
        await client.post(
            "/api/auth/register", json={"email": user1_email, "password": "password123"}
        )
        login1_response = await client.post(
            "/api/auth/login", json={"email": user1_email, "password": "password123"}
        )
        token1 = login1_response.json()["access_token"]
        headers1 = {"Authorization": f"Bearer {token1}"}

        # Create second user
        user2_email = f"user2_{uuid.uuid4()}@example.com"
        await client.post(
            "/api/auth/register", json={"email": user2_email, "password": "password123"}
        )
        login2_response = await client.post(
            "/api/auth/login", json={"email": user2_email, "password": "password123"}
        )
        token2 = login2_response.json()["access_token"]
        headers2 = {"Authorization": f"Bearer {token2}"}

        # User 1 creates strategy
        create_response = await client.post(
            "/api/strategy/",
            headers=headers1,
            json={
                "name": "User1 Strategy",
                "description": "User 1's strategy",
                "source_code": valid_strategy_code,
                "config_json": {},
            },
        )
        strategy_id = create_response.json()["id"]

        # User 2 tries to access User 1's strategy
        get_response = await client.get(f"/api/strategy/{strategy_id}", headers=headers2)
        assert get_response.status_code == 404

        # User 2 lists their strategies
        list_response = await client.get("/api/strategy/", headers=headers2)
        assert list_response.status_code == 200
        assert list_response.json()["total"] == 0

    async def test_validate_endpoint(self, client, auth_token):
        """Test the validate endpoint."""
        headers = {"Authorization": f"Bearer {auth_token}"}

        # Test valid code
        valid_code = """
from nautilus_trader.trading.strategy import Strategy


class TestStrategy(Strategy):
    pass
"""
        response = await client.post(
            "/api/strategy/validate", headers=headers, json={"source_code": valid_code}
        )

        assert response.status_code == 200
        data = response.json()
        assert data["valid"] is True
        assert "valid" in data["message"].lower()

        # Test invalid code
        invalid_code = """
import os
from nautilus_trader.trading.strategy import Strategy


class TestStrategy(Strategy):
    pass
"""
        response = await client.post(
            "/api/strategy/validate", headers=headers, json={"source_code": invalid_code}
        )

        assert response.status_code == 200
        data = response.json()
        assert data["valid"] is False
        assert "Forbidden import" in data["error"]
