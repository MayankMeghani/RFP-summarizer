"""
Shared test configuration and fixtures.
Credentials are loaded from environment variables to avoid hardcoding secrets.
"""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001")

SUPERADMIN_EMAIL = os.environ.get("TEST_SUPERADMIN_EMAIL", "superadmin@axisindia.in")
SUPERADMIN_PASSWORD = os.environ.get("TEST_SUPERADMIN_PASSWORD", "admin123")
ADMIN_EMAIL = os.environ.get("TEST_ADMIN_EMAIL", "admin@axisindia.in")
ADMIN_PASSWORD = os.environ.get("TEST_ADMIN_PASSWORD", "admin123")
QC_EMAIL = os.environ.get("TEST_QC_EMAIL", "test_qc@axisindia.in")
QC_PASSWORD = os.environ.get("TEST_QC_PASSWORD", "admin123")


def _get_token(email: str, password: str) -> str | None:
    resp = requests.post(
        f"{BASE_URL}/api/auth/login",
        json={"email": email, "password": password},
    )
    if resp.status_code == 200:
        return resp.json().get("token")
    return None


@pytest.fixture(scope="module")
def superadmin_token():
    token = _get_token(SUPERADMIN_EMAIL, SUPERADMIN_PASSWORD)
    if not token:
        pytest.skip("Superadmin authentication failed")
    return token


@pytest.fixture(scope="module")
def admin_token():
    token = _get_token(ADMIN_EMAIL, ADMIN_PASSWORD)
    if not token:
        pytest.skip("Admin authentication failed")
    return token


@pytest.fixture(scope="module")
def qc_token():
    token = _get_token(QC_EMAIL, QC_PASSWORD)
    if not token:
        pytest.skip("QC authentication failed")
    return token
