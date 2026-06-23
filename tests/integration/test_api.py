"""Integration tests for API endpoints.

Requires a running backend server and test database.
Run with: pytest -xvs tests/integration/

For now these are basic smoke tests.
"""

import pytest
import httpx

BASE_URL = "http://localhost:8000/api/v1"


@pytest.mark.integration
class TestHealth:
    def test_health_endpoint(self):
        response = httpx.get(f"{BASE_URL.replace('/api/v1', '')}/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"


@pytest.mark.integration
class TestAuth:
    def test_login_admin(self):
        response = httpx.post(
            f"{BASE_URL}/auth/login",
            json={"email": "admin@upahaar.app", "password": "Admin@123456"},
        )
        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data
        assert "refresh_token" in data

    def test_login_fails_wrong_password(self):
        response = httpx.post(
            f"{BASE_URL}/auth/login",
            json={"email": "admin@upahaar.app", "password": "wrong_password"},
        )
        assert response.status_code == 401


@pytest.mark.integration
class TestCatalog:
    def test_list_categories(self):
        response = httpx.get(f"{BASE_URL}/catalog/categories")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
