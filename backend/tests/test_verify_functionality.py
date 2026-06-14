"""
Comprehensive functionality verification tests.
Uses mongomock-motor to simulate async MongoDB so no live database is needed.
Tests all major API endpoints: auth, CRUD, roles, test sessions, analytics, PDF reports.
"""
import os
import sys

# Set environment BEFORE importing server
os.environ["MONGO_URL"] = "mongodb://localhost:27017"
os.environ["DB_NAME"] = "test_verifypro"
os.environ["JWT_SECRET_KEY"] = "test-secret-key-for-testing"

# Patch motor BEFORE importing server
from mongomock_motor import AsyncMongoMockClient
import motor.motor_asyncio

_mock_instance = AsyncMongoMockClient()


def _patched_client(*args, **kwargs):
    return _mock_instance


motor.motor_asyncio.AsyncIOMotorClient = _patched_client

# Now import server
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from fastapi.testclient import TestClient
from server import app, db, hash_password, create_token
import uuid

client_test = TestClient(app)

# ==================== HELPERS ====================


_counter = 0


def _auth_header(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _unique_email(prefix="user"):
    global _counter
    _counter += 1
    return f"{prefix}_{_counter}@test.com"


def _register_and_get_token(role="quality_engineer", name=None, email=None):
    """Register a user via the API and return (user_id, token)."""
    if email is None:
        email = _unique_email(role)
    if name is None:
        name = f"{role.title()} {_counter}"
    resp = client_test.post("/api/auth/register", json={
        "email": email, "password": "pass123", "name": name, "role": role,
    })
    assert resp.status_code == 200, f"Registration failed for {email}: {resp.text}"
    data = resp.json()
    return data["user"]["id"], data["token"]


# ==================== FIXTURES ====================


@pytest.fixture
def superadmin():
    uid, token = _register_and_get_token("superadmin", "Super Admin")
    return {"id": uid, "token": token}


@pytest.fixture
def admin():
    uid, token = _register_and_get_token("admin", "Admin User")
    return {"id": uid, "token": token}


@pytest.fixture
def qc_engineer():
    uid, token = _register_and_get_token("quality_engineer", "QC Engineer")
    return {"id": uid, "token": token}


@pytest.fixture
def sample_product(admin):
    """Create a product type, product, phase, and steps for testing."""
    headers = _auth_header(admin["token"])

    # Create product type with unique code
    pt_code = f"TP{_counter}"
    resp = client_test.post("/api/product-types", json={
        "name": f"Test Panel {_counter}",
        "code": pt_code,
        "description": "Test product type",
    }, headers=headers)
    assert resp.status_code == 200, f"Failed to create product type: {resp.text}"
    pt_id = resp.json()["id"]

    # Create phase with unique code
    phase_code = f"config{_counter}"
    resp = client_test.post("/api/phases", json={
        "name": f"Configuration {_counter}",
        "code": phase_code,
        "description": "Config phase",
        "color": "#3B82F6",
        "icon": "settings",
        "order": _counter,
    }, headers=headers)
    assert resp.status_code == 200, f"Failed to create phase: {resp.text}"
    phase_id = resp.json()["id"]

    # Create product
    resp = client_test.post("/api/products", json={
        "name": f"Panel A {_counter}",
        "description": "Test panel product",
        "product_type_id": pt_id,
    }, headers=headers)
    assert resp.status_code == 200, f"Failed to create product: {resp.text}"
    prod_id = resp.json()["id"]

    # Create 3 steps
    step_ids = []
    for i in range(1, 4):
        resp = client_test.post("/api/steps", json={
            "product_id": prod_id,
            "step_number": i,
            "name": f"Step {i}",
            "description": f"Verification step {i}",
            "phase": "Configuration",
            "phase_id": phase_id,
            "cv_task": "classification",
            "expected_values": {"status": "ok"},
            "pass_criteria": f"Step {i} must pass",
        }, headers=headers)
        assert resp.status_code == 200, f"Failed to create step {i}: {resp.text}"
        step_ids.append(resp.json()["id"])

    return {
        "product_type_id": pt_id,
        "product_id": prod_id,
        "phase_id": phase_id,
        "step_ids": step_ids,
    }


# ==================== 1. ROOT ENDPOINT ====================


class TestRootEndpoint:
    def test_api_root(self):
        resp = client_test.get("/api/")
        assert resp.status_code == 200
        assert resp.json()["message"] == "Product Verification System API"


# ==================== 2. AUTHENTICATION ====================


class TestAuthentication:
    def test_register_new_user(self):
        email = _unique_email("newreg")
        resp = client_test.post("/api/auth/register", json={
            "email": email,
            "password": "password123",
            "name": "New User",
            "role": "quality_engineer",
        })
        assert resp.status_code == 200
        data = resp.json()
        assert "token" in data
        assert data["user"]["email"] == email
        assert data["user"]["role"] == "quality_engineer"

    def test_register_duplicate_email(self):
        email = _unique_email("dup")
        client_test.post("/api/auth/register", json={
            "email": email, "password": "pass", "name": "User1",
        })
        resp = client_test.post("/api/auth/register", json={
            "email": email, "password": "pass", "name": "User2",
        })
        assert resp.status_code == 400

    def test_login_valid(self):
        email = _unique_email("login")
        client_test.post("/api/auth/register", json={
            "email": email, "password": "mypass", "name": "Login User",
        })
        resp = client_test.post("/api/auth/login", json={
            "email": email, "password": "mypass",
        })
        assert resp.status_code == 200
        assert "token" in resp.json()

    def test_login_wrong_password(self):
        email = _unique_email("wrongpw")
        client_test.post("/api/auth/register", json={
            "email": email, "password": "correct", "name": "User",
        })
        resp = client_test.post("/api/auth/login", json={
            "email": email, "password": "incorrect",
        })
        assert resp.status_code == 401

    def test_login_nonexistent_user(self):
        resp = client_test.post("/api/auth/login", json={
            "email": "noone@test.com", "password": "whatever",
        })
        assert resp.status_code == 401

    def test_get_me(self, superadmin):
        resp = client_test.get("/api/auth/me", headers=_auth_header(superadmin["token"]))
        assert resp.status_code == 200
        assert resp.json()["role"] == "superadmin"
        assert "@test.com" in resp.json()["email"]

    def test_get_me_no_auth(self):
        resp = client_test.get("/api/auth/me")
        assert resp.status_code == 401

    def test_logout(self):
        resp = client_test.post("/api/auth/logout")
        assert resp.status_code == 200


# ==================== 3. USER MANAGEMENT ====================


class TestUserManagement:
    def test_list_users_as_admin(self, admin):
        resp = client_test.get("/api/users", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_list_users_as_qc_forbidden(self, qc_engineer):
        resp = client_test.get("/api/users", headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 403

    def test_create_user_as_admin(self, admin):
        email = _unique_email("created")
        resp = client_test.post("/api/users", json={
            "email": email,
            "password": "pass123",
            "name": "Created User",
            "role": "quality_engineer",
        }, headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        assert "id" in resp.json()
        assert email in resp.json().get("message", "")

    def test_create_superadmin_requires_superadmin(self, admin):
        resp = client_test.post("/api/users", json={
            "email": _unique_email("newsuper"),
            "password": "pass123",
            "name": "New Super",
            "role": "superadmin",
        }, headers=_auth_header(admin["token"]))
        assert resp.status_code == 403

    def test_superadmin_can_create_superadmin(self, superadmin):
        resp = client_test.post("/api/users", json={
            "email": _unique_email("newsuper"),
            "password": "pass123",
            "name": "New Super",
            "role": "superadmin",
        }, headers=_auth_header(superadmin["token"]))
        assert resp.status_code == 200

    def test_delete_user(self, superadmin):
        resp = client_test.post("/api/users", json={
            "email": _unique_email("todelete"),
            "password": "pass",
            "name": "Delete Me",
            "role": "quality_engineer",
        }, headers=_auth_header(superadmin["token"]))
        uid = resp.json()["id"]
        resp = client_test.delete(f"/api/users/{uid}", headers=_auth_header(superadmin["token"]))
        assert resp.status_code == 200

    def test_cannot_delete_self(self, superadmin):
        resp = client_test.delete(
            f"/api/users/{superadmin['id']}",
            headers=_auth_header(superadmin["token"]),
        )
        assert resp.status_code == 400


# ==================== 4. PRODUCT TYPES ====================


class TestProductTypes:
    def test_create_product_type(self, admin):
        resp = client_test.post("/api/product-types", json={
            "name": "Relay Panel", "code": "RP", "description": "Relay panels",
        }, headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        assert resp.json()["name"] == "Relay Panel"

    def test_list_product_types(self, admin):
        client_test.post("/api/product-types", json={
            "name": "PT1", "code": "P1", "description": "d1",
        }, headers=_auth_header(admin["token"]))
        resp = client_test.get("/api/product-types", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        assert len(resp.json()) >= 1

    def test_get_single_product_type(self, admin):
        resp = client_test.post("/api/product-types", json={
            "name": "Single", "code": "SG", "description": "d",
        }, headers=_auth_header(admin["token"]))
        pt_id = resp.json()["id"]
        resp = client_test.get(f"/api/product-types/{pt_id}", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        assert resp.json()["name"] == "Single"

    def test_update_product_type(self, admin):
        resp = client_test.post("/api/product-types", json={
            "name": "Old", "code": "OLD", "description": "old",
        }, headers=_auth_header(admin["token"]))
        pt_id = resp.json()["id"]
        resp = client_test.put(f"/api/product-types/{pt_id}", json={
            "name": "Updated", "code": "UPD", "description": "updated",
        }, headers=_auth_header(admin["token"]))
        assert resp.status_code == 200

    def test_delete_product_type(self, admin):
        resp = client_test.post("/api/product-types", json={
            "name": "ToDel", "code": "TD", "description": "d",
        }, headers=_auth_header(admin["token"]))
        pt_id = resp.json()["id"]
        resp = client_test.delete(f"/api/product-types/{pt_id}", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200

    def test_qc_can_read_product_types(self, admin, qc_engineer):
        client_test.post("/api/product-types", json={
            "name": "ReadPT", "code": "RPT", "description": "d",
        }, headers=_auth_header(admin["token"]))
        resp = client_test.get("/api/product-types", headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 200

    def test_qc_cannot_create_product_type(self, qc_engineer):
        resp = client_test.post("/api/product-types", json={
            "name": "QC PT", "code": "QP", "description": "d",
        }, headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 403


# ==================== 5. PHASES ====================


class TestPhases:
    def test_create_phase(self, admin):
        resp = client_test.post("/api/phases", json={
            "name": "Wiring", "code": "wiring", "description": "Wiring phase",
            "color": "#22C55E", "icon": "cable", "order": 2,
        }, headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        assert resp.json()["name"] == "Wiring"

    def test_list_phases(self, admin):
        client_test.post("/api/phases", json={
            "name": "P1", "code": "p1", "description": "d",
            "color": "#aaa", "icon": "i", "order": 1,
        }, headers=_auth_header(admin["token"]))
        resp = client_test.get("/api/phases", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        assert len(resp.json()) >= 1

    def test_update_phase(self, admin):
        resp = client_test.post("/api/phases", json={
            "name": "Old", "code": "old", "description": "d",
            "color": "#aaa", "icon": "i", "order": 1,
        }, headers=_auth_header(admin["token"]))
        pid = resp.json()["id"]
        resp = client_test.put(f"/api/phases/{pid}", json={
            "name": "Updated", "code": "upd", "description": "updated",
            "color": "#bbb", "icon": "j", "order": 2,
        }, headers=_auth_header(admin["token"]))
        assert resp.status_code == 200

    def test_delete_phase(self, admin):
        resp = client_test.post("/api/phases", json={
            "name": "ToDelete", "code": "del", "description": "d",
            "color": "#aaa", "icon": "i", "order": 99,
        }, headers=_auth_header(admin["token"]))
        pid = resp.json()["id"]
        resp = client_test.delete(f"/api/phases/{pid}", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200

    def test_qc_cannot_create_phase(self, qc_engineer):
        resp = client_test.post("/api/phases", json={
            "name": "X", "code": "x", "description": "x",
            "color": "#x", "icon": "x", "order": 1,
        }, headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 403


# ==================== 6. PRODUCTS ====================


class TestProducts:
    def test_create_product(self, admin):
        resp = client_test.post("/api/product-types", json={
            "name": "PT", "code": "PT", "description": "d",
        }, headers=_auth_header(admin["token"]))
        pt_id = resp.json()["id"]

        resp = client_test.post("/api/products", json={
            "name": "Product A", "description": "Test product",
            "product_type_id": pt_id,
        }, headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        assert resp.json()["name"] == "Product A"

    def test_list_products(self, admin):
        resp = client_test.get("/api/products", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200

    def test_get_single_product(self, admin, sample_product):
        resp = client_test.get(
            f"/api/products/{sample_product['product_id']}",
            headers=_auth_header(admin["token"]),
        )
        assert resp.status_code == 200
        assert "Panel A" in resp.json()["name"]

    def test_delete_product(self, admin):
        resp = client_test.post("/api/product-types", json={
            "name": "DP", "code": "DP", "description": "d",
        }, headers=_auth_header(admin["token"]))
        pt_id = resp.json()["id"]
        resp = client_test.post("/api/products", json={
            "name": "ToDelete", "description": "d", "product_type_id": pt_id,
        }, headers=_auth_header(admin["token"]))
        prod_id = resp.json()["id"]
        resp = client_test.delete(f"/api/products/{prod_id}", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200

    def test_qc_cannot_create_product(self, qc_engineer):
        resp = client_test.post("/api/products", json={
            "name": "QC Product", "description": "d", "product_type_id": "x",
        }, headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 403


# ==================== 7. VERIFICATION STEPS ====================


class TestVerificationSteps:
    def test_create_step(self, admin, sample_product):
        resp = client_test.post("/api/steps", json={
            "product_id": sample_product["product_id"],
            "step_number": 10,
            "name": "Extra Step",
            "description": "Additional step",
            "phase": "Configuration",
            "phase_id": sample_product["phase_id"],
            "cv_task": "object_detection",
            "expected_values": {},
            "pass_criteria": "Must detect",
        }, headers=_auth_header(admin["token"]))
        assert resp.status_code == 200

    def test_list_steps_by_product(self, admin, sample_product):
        resp = client_test.get(
            f"/api/steps?product_id={sample_product['product_id']}",
            headers=_auth_header(admin["token"]),
        )
        assert resp.status_code == 200
        assert len(resp.json()) >= 3

    def test_get_single_step(self, admin, sample_product):
        step_id = sample_product["step_ids"][0]
        resp = client_test.get(f"/api/steps/{step_id}", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        assert resp.json()["name"] == "Step 1"

    def test_update_step(self, admin, sample_product):
        step_id = sample_product["step_ids"][0]
        resp = client_test.put(f"/api/steps/{step_id}", json={
            "product_id": sample_product["product_id"],
            "step_number": 1,
            "name": "Updated Step 1",
            "description": "Updated desc",
            "phase": "Configuration",
            "phase_id": sample_product["phase_id"],
            "cv_task": "classification",
            "expected_values": {"status": "updated"},
            "pass_criteria": "Updated criteria",
        }, headers=_auth_header(admin["token"]))
        assert resp.status_code == 200

    def test_delete_step(self, admin, sample_product):
        step_id = sample_product["step_ids"][2]
        resp = client_test.delete(f"/api/steps/{step_id}", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200

    def test_qc_can_read_steps(self, qc_engineer, admin, sample_product):
        resp = client_test.get("/api/steps", headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 200

    def test_qc_cannot_create_step(self, qc_engineer):
        resp = client_test.post("/api/steps", json={
            "product_id": "x", "step_number": 1, "name": "X",
            "description": "x", "phase": "x", "cv_task": "classification",
            "expected_values": {}, "pass_criteria": "x",
        }, headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 403


# ==================== 8. PARAMETERS ====================


class TestParameters:
    def test_create_parameter(self, admin):
        resp = client_test.post("/api/parameters", json={
            "name": "Voltage", "unit": "V",
            "min_value": 0, "max_value": 240,
            "description": "Voltage parameter",
        }, headers=_auth_header(admin["token"]))
        assert resp.status_code == 200

    def test_list_parameters(self, admin):
        client_test.post("/api/parameters", json={
            "name": "Current", "unit": "A",
            "min_value": 0, "max_value": 100,
            "description": "Current",
        }, headers=_auth_header(admin["token"]))
        resp = client_test.get("/api/parameters", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        assert len(resp.json()) >= 1

    def test_update_parameter(self, admin):
        resp = client_test.post("/api/parameters", json={
            "name": "Temp", "unit": "C",
            "min_value": 0, "max_value": 100,
            "description": "Temperature",
        }, headers=_auth_header(admin["token"]))
        pid = resp.json()["id"]
        resp = client_test.put(f"/api/parameters/{pid}", json={
            "name": "Temperature", "unit": "C",
            "min_value": -10, "max_value": 200,
            "description": "Updated",
        }, headers=_auth_header(admin["token"]))
        assert resp.status_code == 200

    def test_delete_parameter(self, admin):
        resp = client_test.post("/api/parameters", json={
            "name": "Del", "unit": "X",
            "min_value": 0, "max_value": 1,
            "description": "to delete",
        }, headers=_auth_header(admin["token"]))
        pid = resp.json()["id"]
        resp = client_test.delete(f"/api/parameters/{pid}", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200

    def test_qc_cannot_create_parameter(self, qc_engineer):
        resp = client_test.post("/api/parameters", json={
            "name": "X", "unit": "X",
            "min_value": 0, "max_value": 1, "description": "x",
        }, headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 403


# ==================== 9. COMPRESSION SETTINGS ====================


class TestCompressionSettings:
    def test_get_default_settings(self, admin):
        resp = client_test.get("/api/settings/compression", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        data = resp.json()
        assert "max_width" in data
        assert "quality" in data

    def test_update_settings_admin(self, admin):
        resp = client_test.put("/api/settings/compression", json={
            "max_width": 800, "max_height": 600,
            "quality": 75, "max_size_kb": 500,
        }, headers=_auth_header(admin["token"]))
        assert resp.status_code == 200

    def test_settings_persist(self, admin):
        client_test.put("/api/settings/compression", json={
            "max_width": 1024, "max_height": 768,
            "quality": 80, "max_size_kb": 1000,
        }, headers=_auth_header(admin["token"]))
        resp = client_test.get("/api/settings/compression", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        data = resp.json()
        assert data["max_width"] == 1024
        assert data["quality"] == 80

    def test_update_settings_qc_forbidden(self, qc_engineer):
        resp = client_test.put("/api/settings/compression", json={
            "max_width": 800, "max_height": 600,
            "quality": 75, "max_size_kb": 500,
        }, headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 403


# ==================== 10. CV TASK TEMPLATES ====================


class TestCVTemplates:
    def test_get_all_templates(self, admin):
        resp = client_test.get("/api/cv-templates", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200

    def test_get_classification_template(self, admin):
        resp = client_test.get("/api/cv-templates/classification", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200

    def test_get_invalid_template(self, admin):
        resp = client_test.get("/api/cv-templates/nonexistent", headers=_auth_header(admin["token"]))
        assert resp.status_code == 404

    def test_qc_can_access_templates(self, qc_engineer):
        resp = client_test.get("/api/cv-templates", headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 200


# ==================== 11. TEST SESSIONS (CORE VERIFICATION) ====================


class TestTestSessions:
    def test_create_test_session(self, qc_engineer, admin, sample_product):
        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "4",
            "power_supply": "AC",
            "serial_number": "SN-001",
        }, headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "in_progress"
        assert data["serial_number"] == "SN-001"
        assert len(data["step_results"]) == 3
        # All steps should be pending initially
        for step in data["step_results"]:
            assert step["status"] == "pending"

    def test_list_test_sessions(self, qc_engineer, admin, sample_product):
        client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "4", "power_supply": "AC",
            "serial_number": "SN-LIST",
        }, headers=_auth_header(qc_engineer["token"]))

        resp = client_test.get("/api/tests", headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 200
        assert len(resp.json()) >= 1

    def test_get_single_test_session(self, qc_engineer, admin, sample_product):
        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "4", "power_supply": "AC",
            "serial_number": "SN-SINGLE",
        }, headers=_auth_header(qc_engineer["token"]))
        test_id = resp.json()["id"]

        resp = client_test.get(f"/api/tests/{test_id}", headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 200
        assert resp.json()["id"] == test_id
        assert "Panel A" in resp.json()["product_name"]

    def test_complete_test_session(self, qc_engineer, admin, sample_product):
        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "4", "power_supply": "AC",
            "serial_number": "SN-COMPLETE",
        }, headers=_auth_header(qc_engineer["token"]))
        test_id = resp.json()["id"]

        resp = client_test.post(f"/api/tests/{test_id}/complete",
                                headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] in ["passed", "failed"]

    def test_mandatory_step_blocks_completion(self, qc_engineer, admin):
        """A mandatory OCR step that has not passed must block test completion."""
        headers = _auth_header(admin["token"])

        pt = client_test.post("/api/product-types", json={
            "name": f"Mandatory PT {_counter}", "code": f"MPT{_counter}",
            "description": "mandatory test type",
        }, headers=headers).json()
        phase = client_test.post("/api/phases", json={
            "name": f"Phase {_counter}", "code": f"mph{_counter}",
            "description": "p", "color": "#3B82F6", "icon": "settings", "order": _counter,
        }, headers=headers).json()
        prod = client_test.post("/api/products", json={
            "name": f"Mandatory Panel {_counter}", "description": "d",
            "product_type_id": pt["id"],
        }, headers=headers).json()

        # One mandatory OCR step (e.g. controller part label) + one normal step
        resp = client_test.post("/api/steps", json={
            "product_id": prod["id"], "step_number": 1, "name": "Check Controller Number",
            "description": "Read controller part label", "phase": "Configuration",
            "phase_id": phase["id"], "cv_task": "OCR", "pass_criteria": "readable + pattern",
            "mandatory": True, "expected_pattern": r"^AB[A-Z]{2}-?\d{2}-?\d{2}-?[A-Z]{2}$",
        }, headers=headers)
        assert resp.status_code == 200, resp.text
        assert resp.json().get("mandatory") is True

        client_test.post("/api/steps", json={
            "product_id": prod["id"], "step_number": 2, "name": "Normal Step",
            "description": "d", "phase": "Configuration", "phase_id": phase["id"],
            "cv_task": "Classification", "pass_criteria": "ok",
        }, headers=headers)

        # Start a session and try to complete it without passing the mandatory step
        test_id = client_test.post("/api/tests", json={
            "product_id": prod["id"], "sensor_count": "2", "power_supply": "AC",
            "serial_number": "SN-MANDATORY",
        }, headers=_auth_header(qc_engineer["token"])).json()["id"]

        resp = client_test.post(f"/api/tests/{test_id}/complete",
                                headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 400, f"Expected completion to be blocked, got {resp.status_code}: {resp.text}"
        assert "mandatory" in resp.json()["detail"].lower()
        assert "Check Controller Number" in resp.json()["detail"]

    def test_correct_ocr_saves_training_point(self, qc_engineer, admin, sample_product):
        """Correcting a wrongly-read OCR result updates the stored value and saves a training point."""
        test_id = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "2", "power_supply": "AC", "serial_number": "SN-OCR",
        }, headers=_auth_header(qc_engineer["token"])).json()["id"]

        step_id = sample_product["step_ids"][0]
        resp = client_test.post(f"/api/tests/{test_id}/correct-ocr", json={
            "step_id": step_id, "corrected_text": "ABSC-02-01-AC", "notes": "AI misread S as 5",
        }, headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["status"] == "corrected"
        assert data["ocr_text"] == "ABSC-02-01-AC"
        assert data["training_point_id"]

        # The corrected value is now stored on the step result
        sess = client_test.get(f"/api/tests/{test_id}", headers=_auth_header(qc_engineer["token"])).json()
        sr = next(s for s in sess["step_results"] if s["step_id"] == step_id)
        assert sr["ocr_text"] == "ABSC-02-01-AC"
        assert sr["ocr_corrected"] is True

        # And it is retrievable as OCR training data (admin)
        td = client_test.get("/api/ocr-training-data", headers=_auth_header(admin["token"]))
        assert td.status_code == 200
        assert any(t["corrected_value"] == "ABSC-02-01-AC" for t in td.json()["training_data"])

    def test_qc_only_sees_own_tests(self, admin, sample_product):
        """QC engineer should only see their own tests."""
        _, qc1_token = _register_and_get_token("quality_engineer", "QC1")
        _, qc2_token = _register_and_get_token("quality_engineer", "QC2")

        client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "4", "power_supply": "AC",
            "serial_number": "SN-QC1",
        }, headers=_auth_header(qc1_token))

        client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "4", "power_supply": "AC",
            "serial_number": "SN-QC2",
        }, headers=_auth_header(qc2_token))

        # QC1 should only see their own test
        resp = client_test.get("/api/tests", headers=_auth_header(qc1_token))
        assert resp.status_code == 200
        tests = resp.json()
        for t in tests:
            assert t.get("tester_name") == "QC1"

    def test_admin_sees_all_tests(self, admin, sample_product):
        """Admin should see all test sessions."""
        _, qc_token = _register_and_get_token("quality_engineer", "QC All")
        client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "4", "power_supply": "AC",
            "serial_number": "SN-ALL",
        }, headers=_auth_header(qc_token))

        resp = client_test.get("/api/tests", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        # Admin should see at least the test QC created
        assert len(resp.json()) >= 1


# ==================== 12. ANALYTICS ====================


class TestAnalytics:
    def test_get_analytics_empty(self, admin):
        resp = client_test.get("/api/analytics", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        data = resp.json()
        assert "total_tests" in data
        assert "pass_rate" in data
        assert "tests_by_date" in data

    def test_analytics_with_data(self, admin, qc_engineer, sample_product):
        client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "4", "power_supply": "AC",
            "serial_number": "SN-ANALYTICS",
        }, headers=_auth_header(qc_engineer["token"]))

        resp = client_test.get("/api/analytics", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        assert resp.json()["total_tests"] >= 1

    def test_analytics_unauthenticated(self):
        resp = client_test.get("/api/analytics")
        assert resp.status_code == 401


# ==================== 13. PDF REPORTS ====================


class TestPDFReports:
    def test_pdf_report_endpoint(self, qc_engineer, admin, sample_product):
        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "4", "power_supply": "AC",
            "serial_number": "SN-PDF",
        }, headers=_auth_header(qc_engineer["token"]))
        test_id = resp.json()["id"]

        resp = client_test.get(
            f"/api/tests/{test_id}/report/pdf?include_images=false",
            headers=_auth_header(qc_engineer["token"]),
        )
        # PDF generation may fail gracefully if logo URL is unreachable, but endpoint should exist
        assert resp.status_code in [200, 500]
        if resp.status_code == 200:
            assert len(resp.content) > 0


# ==================== 14. COMPARISON REPORTS ====================


class TestComparisonReports:
    def test_compare_tests(self, admin, qc_engineer, sample_product):
        headers_qc = _auth_header(qc_engineer["token"])
        headers_admin = _auth_header(admin["token"])

        test_ids = []
        for i in range(2):
            resp = client_test.post("/api/tests", json={
                "product_id": sample_product["product_id"],
                "sensor_count": "4", "power_supply": "AC",
                "serial_number": f"SN-CMP-{i}",
            }, headers=headers_qc)
            assert resp.status_code == 200
            test_ids.append(resp.json()["id"])

        resp = client_test.post("/api/tests/compare", json={
            "test_ids": test_ids,
        }, headers=headers_admin)
        assert resp.status_code == 200

    def test_compare_minimum_required(self, admin):
        resp = client_test.post("/api/tests/compare", json={
            "test_ids": ["single-id"],
        }, headers=_auth_header(admin["token"]))
        assert resp.status_code in [400, 422]


# ==================== 15. OPERATION LOGS (SUPERADMIN) ====================


class TestOperationLogs:
    def test_superadmin_access_logs(self, superadmin):
        resp = client_test.get("/api/operation-logs", headers=_auth_header(superadmin["token"]))
        assert resp.status_code == 200

    def test_superadmin_access_stats(self, superadmin):
        resp = client_test.get("/api/operation-logs/stats", headers=_auth_header(superadmin["token"]))
        assert resp.status_code == 200

    def test_admin_cannot_access_logs(self, admin):
        resp = client_test.get("/api/operation-logs", headers=_auth_header(admin["token"]))
        assert resp.status_code == 403

    def test_qc_cannot_access_logs(self, qc_engineer):
        resp = client_test.get("/api/operation-logs", headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 403

    def test_clear_logs(self, superadmin):
        resp = client_test.delete("/api/operation-logs/clear?days_old=30",
                                  headers=_auth_header(superadmin["token"]))
        assert resp.status_code == 200


# ==================== 16. STEP TESTING LOGS (SUPERADMIN) ====================


class TestStepTestingLogs:
    def test_superadmin_access_step_logs(self, superadmin):
        resp = client_test.get("/api/step-testing-logs", headers=_auth_header(superadmin["token"]))
        assert resp.status_code == 200

    def test_admin_cannot_access_step_logs(self, admin):
        resp = client_test.get("/api/step-testing-logs", headers=_auth_header(admin["token"]))
        assert resp.status_code == 403

    def test_step_detail_not_found(self, superadmin):
        resp = client_test.get("/api/step-testing-logs/nonexistent/detail",
                               headers=_auth_header(superadmin["token"]))
        assert resp.status_code == 404


# ==================== 17. INITIALIZATION / SEED ENDPOINTS ====================


class TestInitEndpoints:
    def test_init_creates_admin_users(self):
        resp = client_test.post("/api/init")
        assert resp.status_code == 200
        data = resp.json()
        assert "message" in data

    def test_seed_phases(self):
        resp = client_test.post("/api/seed-phases")
        assert resp.status_code == 200

    def test_seed_data(self):
        resp = client_test.post("/api/seed")
        assert resp.status_code == 200

    def test_migrate_images_to_s3_requires_admin_and_s3(self, admin, qc_engineer):
        """Migration endpoint is admin-only and reports when S3 is not configured."""
        # QC engineer is forbidden
        resp = client_test.post("/api/admin/migrate-images-to-s3", headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 403
        # Admin: in the test env S3 creds are unset, so it returns 400 (not configured)
        resp = client_test.post("/api/admin/migrate-images-to-s3", headers=_auth_header(admin["token"]))
        assert resp.status_code in (400, 200)
        if resp.status_code == 400:
            assert "S3" in resp.json()["detail"]

    def test_seed_product_2_with_mandatory_and_mirroring(self, admin):
        """seed-product-2 creates the dual-channel product with 21 steps, marks the
        controller label + tag plate as mandatory, and mirrors Product 1 finetuning."""
        client_test.post("/api/seed")  # ensure Product 1 + phases exist
        resp = client_test.post("/api/seed-product-2?force=true", headers=_auth_header(admin["token"]))
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["total_steps"] == 21
        assert data["mandatory_ocr_steps"] == [2, 12]
        assert "finetuning_mirrored" in data
        assert data["finetuning_mirrored"]["train_separately"] == [4, 6, 7, 8, 9, 10, 11, 16]

        # The two mandatory steps are persisted as mandatory with a pattern
        steps = client_test.get(
            f"/api/steps?product_id={data['product_id']}", headers=_auth_header(admin["token"])
        ).json()
        mandatory = [s for s in steps if s.get("mandatory")]
        assert {s["step_number"] for s in mandatory} == {2, 12}
        assert all(s.get("expected_pattern") for s in mandatory)


# ==================== 18. ROLE-BASED ACCESS MATRIX ====================


class TestRoleBasedAccessMatrix:
    """Verify unauthenticated access is properly denied."""

    def test_unauthenticated_users_endpoint(self):
        resp = client_test.get("/api/users")
        assert resp.status_code == 401

    def test_unauthenticated_products_endpoint(self):
        resp = client_test.get("/api/products")
        assert resp.status_code == 401

    def test_unauthenticated_steps_endpoint(self):
        resp = client_test.get("/api/steps")
        assert resp.status_code == 401

    def test_unauthenticated_tests_endpoint(self):
        resp = client_test.get("/api/tests")
        assert resp.status_code == 401

    def test_unauthenticated_analytics_endpoint(self):
        resp = client_test.get("/api/analytics")
        assert resp.status_code == 401

    def test_unauthenticated_auth_me_endpoint(self):
        resp = client_test.get("/api/auth/me")
        assert resp.status_code == 401


# ==================== 19. FULL VERIFICATION PROCESS (END-TO-END) ====================


# Create a small 1x1 red PNG as a fake test image
import base64 as _b64

_TINY_PNG = _b64.b64encode(
    b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01'
    b'\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00'
    b'\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00'
    b'\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82'
).decode()


def _poll_step_status(test_id, step_id, headers, max_attempts=15):
    """Poll the step-status endpoint until AI analysis completes (not 'analyzing')."""
    import time
    for _ in range(max_attempts):
        resp = client_test.get(
            f"/api/tests/{test_id}/step-status/{step_id}",
            headers=headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        if data["status"] != "analyzing":
            return data
        time.sleep(0.5)
    return data  # Return last result even if still analyzing


class TestVerificationProcessE2E:
    """End-to-end test of the full verification workflow with background AI processing."""

    def test_full_verification_flow(self, admin, qc_engineer, sample_product):
        """
        Full flow: create session -> verify all steps (with background AI) -> poll -> complete -> analytics -> PDF.
        """
        qc_headers = _auth_header(qc_engineer["token"])
        admin_headers = _auth_header(admin["token"])

        # === STEP 1: Create a test session ===
        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "4",
            "power_supply": "AC 230V",
            "serial_number": "SN-E2E-001",
        }, headers=qc_headers)
        assert resp.status_code == 200
        session = resp.json()
        test_id = session["id"]
        assert session["status"] == "in_progress"
        assert session["total_steps"] == 3
        assert session["current_step"] == 1
        assert all(sr["status"] == "pending" for sr in session["step_results"])

        step_ids = [sr["step_id"] for sr in session["step_results"]]

        # === STEP 2: Verify step 1 — returns immediately with "analyzing" ===
        resp = client_test.post(f"/api/tests/{test_id}/verify-step", json={
            "step_id": step_ids[0],
            "captured_image_base64": _TINY_PNG,
            "notes": "Step 1 verified",
        }, headers=qc_headers)
        assert resp.status_code == 200
        session = resp.json()
        sr0 = session["step_results"][0]
        # With background processing, initial status is "analyzing"
        assert sr0["status"] in ["analyzing", "pass", "fail", "warning"]
        assert sr0["captured_image_base64"] == _TINY_PNG

        # Poll until AI analysis completes
        poll_result = _poll_step_status(test_id, step_ids[0], qc_headers)
        assert poll_result["status"] in ["pass", "fail", "warning"]

        # === STEP 3: Verify step 2 ===
        resp = client_test.post(f"/api/tests/{test_id}/verify-step", json={
            "step_id": step_ids[1],
            "captured_image_base64": _TINY_PNG,
            "notes": "Step 2 verified",
        }, headers=qc_headers)
        assert resp.status_code == 200
        _poll_step_status(test_id, step_ids[1], qc_headers)

        # === STEP 4: Verify step 3 (last step) ===
        resp = client_test.post(f"/api/tests/{test_id}/verify-step", json={
            "step_id": step_ids[2],
            "captured_image_base64": _TINY_PNG,
            "notes": "Step 3 verified",
        }, headers=qc_headers)
        assert resp.status_code == 200
        _poll_step_status(test_id, step_ids[2], qc_headers)

        # === STEP 5: Complete the test (forces final status) ===
        resp = client_test.post(f"/api/tests/{test_id}/complete", headers=qc_headers)
        assert resp.status_code == 200
        final = resp.json()
        assert final["status"] in ["passed", "failed"]
        assert final["completed_at"] is not None

        # === STEP 6: Check analytics reflect the test ===
        resp = client_test.get("/api/analytics", headers=admin_headers)
        assert resp.status_code == 200
        analytics = resp.json()
        assert analytics["total_tests"] >= 1

        # === STEP 7: Generate PDF report ===
        resp = client_test.get(
            f"/api/tests/{test_id}/report/pdf?include_images=false",
            headers=qc_headers,
        )
        assert resp.status_code == 200
        assert resp.headers.get("content-type") == "application/pdf"
        assert len(resp.content) > 100
        assert resp.content[:4] == b"%PDF"

    def test_verify_nonexistent_test(self, qc_engineer):
        """Verify-step should fail for a nonexistent test session."""
        resp = client_test.post("/api/tests/nonexistent-id/verify-step", json={
            "step_id": "some-step",
            "captured_image_base64": _TINY_PNG,
        }, headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 404

    def test_step_status_polling_endpoint(self, qc_engineer, admin, sample_product):
        """The new step-status polling endpoint should work."""
        qc_headers = _auth_header(qc_engineer["token"])
        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "2", "power_supply": "DC",
            "serial_number": "SN-POLL",
        }, headers=qc_headers)
        session = resp.json()
        test_id = session["id"]
        step_id = session["step_results"][0]["step_id"]

        # Submit step
        client_test.post(f"/api/tests/{test_id}/verify-step", json={
            "step_id": step_id,
            "captured_image_base64": _TINY_PNG,
        }, headers=qc_headers)

        # Poll status
        resp = client_test.get(
            f"/api/tests/{test_id}/step-status/{step_id}",
            headers=qc_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "status" in data
        assert "test" in data

    def test_step_status_nonexistent(self, qc_engineer):
        """Polling nonexistent test should 404."""
        resp = client_test.get(
            "/api/tests/fake-id/step-status/fake-step",
            headers=_auth_header(qc_engineer["token"]),
        )
        assert resp.status_code == 404

    def test_verify_nonexistent_step(self, qc_engineer, admin, sample_product):
        """Verify-step should fail for a nonexistent step ID."""
        qc_headers = _auth_header(qc_engineer["token"])

        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "2", "power_supply": "DC",
            "serial_number": "SN-BAD-STEP",
        }, headers=qc_headers)
        test_id = resp.json()["id"]

        resp = client_test.post(f"/api/tests/{test_id}/verify-step", json={
            "step_id": "nonexistent-step-id",
            "captured_image_base64": _TINY_PNG,
        }, headers=qc_headers)
        assert resp.status_code == 404

    def test_reverify_step_overwrites(self, qc_engineer, admin, sample_product):
        """Re-verifying a step should overwrite previous results."""
        qc_headers = _auth_header(qc_engineer["token"])

        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "2", "power_supply": "DC",
            "serial_number": "SN-REVERIFY",
        }, headers=qc_headers)
        session = resp.json()
        test_id = session["id"]
        step_id = session["step_results"][0]["step_id"]

        # Verify step once
        resp = client_test.post(f"/api/tests/{test_id}/verify-step", json={
            "step_id": step_id,
            "captured_image_base64": _TINY_PNG,
            "notes": "First attempt",
        }, headers=qc_headers)
        assert resp.status_code == 200
        first_time = resp.json()["step_results"][0]["verified_at"]

        # Verify same step again
        resp = client_test.post(f"/api/tests/{test_id}/verify-step", json={
            "step_id": step_id,
            "captured_image_base64": _TINY_PNG,
            "notes": "Second attempt",
        }, headers=qc_headers)
        assert resp.status_code == 200
        updated = resp.json()["step_results"][0]
        assert updated["notes"] == "Second attempt"
        assert updated["verified_at"] >= first_time  # Should be newer

    def test_complete_partially_verified_session(self, qc_engineer, admin, sample_product):
        """Completing a session with pending steps should mark it as failed."""
        qc_headers = _auth_header(qc_engineer["token"])

        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "2", "power_supply": "DC",
            "serial_number": "SN-PARTIAL",
        }, headers=qc_headers)
        test_id = resp.json()["id"]

        # Only verify 1 of 3 steps
        step_id = resp.json()["step_results"][0]["step_id"]
        client_test.post(f"/api/tests/{test_id}/verify-step", json={
            "step_id": step_id,
            "captured_image_base64": _TINY_PNG,
        }, headers=qc_headers)

        # Complete with pending steps
        resp = client_test.post(f"/api/tests/{test_id}/complete", headers=qc_headers)
        assert resp.status_code == 200
        assert resp.json()["status"] == "failed"  # Cannot pass with pending steps

    def test_session_step_results_match_product_steps(self, qc_engineer, admin, sample_product):
        """Step results in a new session should exactly match the product's verification steps."""
        qc_headers = _auth_header(qc_engineer["token"])

        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "4", "power_supply": "AC",
            "serial_number": "SN-MATCH",
        }, headers=qc_headers)
        assert resp.status_code == 200
        session = resp.json()

        # Get the actual steps for this product
        resp = client_test.get(
            f"/api/steps?product_id={sample_product['product_id']}",
            headers=_auth_header(admin["token"]),
        )
        product_steps = resp.json()

        # Verify counts match
        assert len(session["step_results"]) == len(product_steps)

        # Verify step_ids match
        session_step_ids = {sr["step_id"] for sr in session["step_results"]}
        product_step_ids = {s["id"] for s in product_steps}
        assert session_step_ids == product_step_ids

        # Verify step names match
        for sr in session["step_results"]:
            matching_step = next(s for s in product_steps if s["id"] == sr["step_id"])
            assert sr["step_name"] == matching_step["name"]
            assert sr["step_number"] == matching_step["step_number"]


class TestVerifyStepAIAnalysis:
    """Test the AI analysis path of verify-step (without real Gemini API)."""

    def test_ai_result_structure(self, qc_engineer, admin, sample_product):
        """AI analysis result should have required fields after background processing."""
        qc_headers = _auth_header(qc_engineer["token"])

        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "2", "power_supply": "DC",
            "serial_number": "SN-AI-STRUCT",
        }, headers=qc_headers)
        session = resp.json()
        test_id = session["id"]
        step_id = session["step_results"][0]["step_id"]

        resp = client_test.post(f"/api/tests/{test_id}/verify-step", json={
            "step_id": step_id,
            "captured_image_base64": _TINY_PNG,
            "notes": "Testing AI result structure",
        }, headers=qc_headers)
        assert resp.status_code == 200
        # Immediately returns "analyzing" — AI runs in background
        sr = resp.json()["step_results"][0]
        assert sr["status"] in ["analyzing", "pass", "fail", "warning"]
        assert sr["ai_analysis"] is not None  # Has at least the placeholder

        # Poll for final AI result
        poll = _poll_step_status(test_id, step_id, qc_headers)
        assert poll["status"] in ["pass", "fail", "warning"]
        ai = poll.get("ai_analysis") or {}
        assert "status" in ai
        assert "confidence" in ai or "message" in ai

    def test_verify_step_with_notes(self, qc_engineer, admin, sample_product):
        """Notes should be preserved in the step result."""
        qc_headers = _auth_header(qc_engineer["token"])

        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "2", "power_supply": "DC",
            "serial_number": "SN-NOTES",
        }, headers=qc_headers)
        test_id = resp.json()["id"]
        step_id = resp.json()["step_results"][0]["step_id"]

        resp = client_test.post(f"/api/tests/{test_id}/verify-step", json={
            "step_id": step_id,
            "captured_image_base64": _TINY_PNG,
            "notes": "Manual observation: connector slightly loose",
        }, headers=qc_headers)
        assert resp.status_code == 200
        assert resp.json()["step_results"][0]["notes"] == "Manual observation: connector slightly loose"

    def test_verify_step_without_notes(self, qc_engineer, admin, sample_product):
        """Verify step should work without notes (optional field)."""
        qc_headers = _auth_header(qc_engineer["token"])

        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "2", "power_supply": "DC",
            "serial_number": "SN-NONOTES",
        }, headers=qc_headers)
        test_id = resp.json()["id"]
        step_id = resp.json()["step_results"][0]["step_id"]

        resp = client_test.post(f"/api/tests/{test_id}/verify-step", json={
            "step_id": step_id,
            "captured_image_base64": _TINY_PNG,
        }, headers=qc_headers)
        assert resp.status_code == 200


class TestComparisonReportsDetailed:
    """Detailed tests for comparison report functionality."""

    def test_compare_completed_tests(self, admin, qc_engineer, sample_product):
        """Compare two completed test sessions."""
        qc_headers = _auth_header(qc_engineer["token"])
        admin_headers = _auth_header(admin["token"])

        test_ids = []
        for serial in ["SN-CMP-A", "SN-CMP-B"]:
            # Create session
            resp = client_test.post("/api/tests", json={
                "product_id": sample_product["product_id"],
                "sensor_count": "4", "power_supply": "AC",
                "serial_number": serial,
            }, headers=qc_headers)
            session = resp.json()
            tid = session["id"]
            test_ids.append(tid)

            # Verify all steps
            for sr in session["step_results"]:
                client_test.post(f"/api/tests/{tid}/verify-step", json={
                    "step_id": sr["step_id"],
                    "captured_image_base64": _TINY_PNG,
                }, headers=qc_headers)

            # Complete session
            client_test.post(f"/api/tests/{tid}/complete", headers=qc_headers)

        # Compare
        resp = client_test.post("/api/tests/compare", json={
            "test_ids": test_ids,
        }, headers=admin_headers)
        assert resp.status_code == 200
        comparison = resp.json()
        assert "step_comparison" in comparison
        assert len(comparison["step_comparison"]) > 0

    def test_compare_too_many_tests(self, admin):
        """Should reject comparison of more than 10 tests."""
        resp = client_test.post("/api/tests/compare", json={
            "test_ids": [f"id-{i}" for i in range(11)],
        }, headers=_auth_header(admin["token"]))
        assert resp.status_code == 400

    def test_compare_single_test(self, admin):
        """Should reject comparison of a single test."""
        resp = client_test.post("/api/tests/compare", json={
            "test_ids": ["single-id"],
        }, headers=_auth_header(admin["token"]))
        assert resp.status_code == 400


class TestPDFReportsDetailed:
    """Detailed tests for PDF report generation."""

    def test_pdf_report_with_verified_steps(self, admin, qc_engineer, sample_product):
        """Generate PDF with verified steps (images excluded)."""
        qc_headers = _auth_header(qc_engineer["token"])

        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "4", "power_supply": "AC",
            "serial_number": "SN-PDF-DETAIL",
        }, headers=qc_headers)
        session = resp.json()
        test_id = session["id"]

        # Verify all steps
        for sr in session["step_results"]:
            client_test.post(f"/api/tests/{test_id}/verify-step", json={
                "step_id": sr["step_id"],
                "captured_image_base64": _TINY_PNG,
            }, headers=qc_headers)

        # Generate PDF
        resp = client_test.get(
            f"/api/tests/{test_id}/report/pdf?include_images=false",
            headers=qc_headers,
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "application/pdf"
        assert b"%PDF" in resp.content[:10]

        # Check filename in content-disposition
        cd = resp.headers.get("content-disposition", "")
        assert "SN-PDF-DETAIL" in cd

    def test_pdf_report_nonexistent_test(self, admin):
        """PDF endpoint should 404 for nonexistent test."""
        resp = client_test.get(
            "/api/tests/nonexistent-id/report/pdf",
            headers=_auth_header(admin["token"]),
        )
        assert resp.status_code == 404


class TestReferenceImages:
    """Test reference image management for verification steps."""

    def test_get_reference_images_empty(self, admin, sample_product):
        """New step should have no reference images."""
        step_id = sample_product["step_ids"][0]
        resp = client_test.get(
            f"/api/steps/{step_id}/reference-images",
            headers=_auth_header(admin["token"]),
        )
        assert resp.status_code == 200
        assert resp.json() == []

    def test_qc_cannot_add_reference_images(self, qc_engineer, admin, sample_product):
        """QC engineer should not be able to add reference images."""
        step_id = sample_product["step_ids"][0]
        # Use multipart form data for file upload
        resp = client_test.post(
            f"/api/steps/{step_id}/reference-images",
            data={"label": "test", "description": "test", "is_positive": "true"},
            files={"file": ("test.png", _b64.b64decode(_TINY_PNG), "image/png")},
            headers=_auth_header(qc_engineer["token"]),
        )
        assert resp.status_code == 403


class TestDateFilteredTests:
    """Test date filtering on test sessions."""

    def test_filter_today(self, qc_engineer, admin, sample_product):
        """Tests created today should appear with 'today' filter."""
        qc_headers = _auth_header(qc_engineer["token"])

        client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "2", "power_supply": "DC",
            "serial_number": "SN-TODAY",
        }, headers=qc_headers)

        resp = client_test.get("/api/tests?date_filter=today", headers=qc_headers)
        assert resp.status_code == 200
        tests = resp.json()
        assert len(tests) >= 1

    def test_filter_by_status(self, qc_engineer, admin, sample_product):
        """Filter tests by status."""
        qc_headers = _auth_header(qc_engineer["token"])

        # Create an in_progress test
        client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "2", "power_supply": "DC",
            "serial_number": "SN-STATUS-FILTER",
        }, headers=qc_headers)

        resp = client_test.get("/api/tests?status=in_progress", headers=qc_headers)
        assert resp.status_code == 200
        for t in resp.json():
            assert t["status"] == "in_progress"


class TestSessionProgressCalculation:
    """Test the session progress and status calculation logic."""

    def test_current_step_advances(self, qc_engineer, admin, sample_product):
        """Current step should advance as steps are verified in order."""
        qc_headers = _auth_header(qc_engineer["token"])

        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "4", "power_supply": "AC",
            "serial_number": "SN-ADVANCE",
        }, headers=qc_headers)
        session = resp.json()
        test_id = session["id"]
        assert session["current_step"] == 1

        # Verify step 1
        step_id_1 = session["step_results"][0]["step_id"]
        resp = client_test.post(f"/api/tests/{test_id}/verify-step", json={
            "step_id": step_id_1,
            "captured_image_base64": _TINY_PNG,
        }, headers=qc_headers)
        assert resp.json()["current_step"] == 2  # Should advance to step 2

        # Verify step 2
        step_id_2 = session["step_results"][1]["step_id"]
        resp = client_test.post(f"/api/tests/{test_id}/verify-step", json={
            "step_id": step_id_2,
            "captured_image_base64": _TINY_PNG,
        }, headers=qc_headers)
        assert resp.json()["current_step"] == 3  # Should advance to step 3

    def test_out_of_order_verification(self, qc_engineer, admin, sample_product):
        """Verifying steps out of order should still work."""
        qc_headers = _auth_header(qc_engineer["token"])

        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "4", "power_supply": "AC",
            "serial_number": "SN-OOO",
        }, headers=qc_headers)
        session = resp.json()
        test_id = session["id"]

        # Verify step 3 first (out of order)
        step_id_3 = session["step_results"][2]["step_id"]
        resp = client_test.post(f"/api/tests/{test_id}/verify-step", json={
            "step_id": step_id_3,
            "captured_image_base64": _TINY_PNG,
        }, headers=qc_headers)
        assert resp.status_code == 200
        # Step 3 should be submitted (analyzing or done) but session still in_progress
        assert resp.json()["status"] == "in_progress"
        assert resp.json()["step_results"][2]["status"] in ["analyzing", "pass", "fail", "warning"]

    def test_all_steps_then_complete(self, qc_engineer, admin, sample_product):
        """Submit all steps, wait for background AI, then complete."""
        qc_headers = _auth_header(qc_engineer["token"])

        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "4", "power_supply": "AC",
            "serial_number": "SN-ALLSTEPS",
        }, headers=qc_headers)
        session = resp.json()
        test_id = session["id"]

        # Submit all 3 steps and poll for completion
        for sr in session["step_results"]:
            client_test.post(f"/api/tests/{test_id}/verify-step", json={
                "step_id": sr["step_id"],
                "captured_image_base64": _TINY_PNG,
            }, headers=qc_headers)
            _poll_step_status(test_id, sr["step_id"], qc_headers)

        # Explicitly complete the test
        resp = client_test.post(f"/api/tests/{test_id}/complete", headers=qc_headers)
        assert resp.status_code == 200
        final = resp.json()
        assert final["status"] in ["passed", "failed"]
        assert final["completed_at"] is not None


# ==================== 20. MANUAL OVERRIDE ====================


class TestManualOverride:
    def test_manual_accept(self, qc_engineer, admin, sample_product):
        qc_h = _auth_header(qc_engineer["token"])
        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "1", "power_supply": "DC",
            "serial_number": "SN-OVERRIDE",
        }, headers=qc_h)
        session = resp.json()
        test_id = session["id"]
        step_id = session["step_results"][0]["step_id"]

        client_test.post(f"/api/tests/{test_id}/verify-step", json={
            "step_id": step_id, "captured_image_base64": _TINY_PNG,
        }, headers=qc_h)
        _poll_step_status(test_id, step_id, qc_h)

        resp = client_test.post(f"/api/tests/{test_id}/manual-override", json={
            "step_id": step_id, "action": "accept", "comments": "Visually correct",
        }, headers=qc_h)
        assert resp.status_code == 200
        sr = next(s for s in resp.json()["step_results"] if s["step_id"] == step_id)
        assert sr["status"] == "pass"
        assert sr["manual_override"]["action"] == "accept"

    def test_manual_reject(self, qc_engineer, admin, sample_product):
        qc_h = _auth_header(qc_engineer["token"])
        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "1", "power_supply": "DC",
            "serial_number": "SN-REJECT",
        }, headers=qc_h)
        test_id = resp.json()["id"]
        step_id = resp.json()["step_results"][0]["step_id"]
        client_test.post(f"/api/tests/{test_id}/verify-step", json={
            "step_id": step_id, "captured_image_base64": _TINY_PNG,
        }, headers=qc_h)
        _poll_step_status(test_id, step_id, qc_h)

        resp = client_test.post(f"/api/tests/{test_id}/manual-override", json={
            "step_id": step_id, "action": "reject", "comments": "Misaligned",
        }, headers=qc_h)
        assert resp.status_code == 200
        sr = next(s for s in resp.json()["step_results"] if s["step_id"] == step_id)
        assert sr["status"] == "fail"

    def test_invalid_action(self, qc_engineer, admin, sample_product):
        qc_h = _auth_header(qc_engineer["token"])
        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "1", "power_supply": "DC",
            "serial_number": "SN-INVALID-ACT",
        }, headers=qc_h)
        test_id = resp.json()["id"]
        step_id = resp.json()["step_results"][0]["step_id"]
        resp = client_test.post(f"/api/tests/{test_id}/manual-override", json={
            "step_id": step_id, "action": "invalid", "comments": "test",
        }, headers=qc_h)
        assert resp.status_code == 400


# ==================== 21. SKIP STEP ====================


class TestSkipStep:
    def test_skip_step(self, qc_engineer, admin, sample_product):
        qc_h = _auth_header(qc_engineer["token"])
        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "1", "power_supply": "DC",
            "serial_number": "SN-SKIP-TEST",
        }, headers=qc_h)
        test_id = resp.json()["id"]
        step_id = resp.json()["step_results"][0]["step_id"]
        resp = client_test.post(f"/api/tests/{test_id}/skip-step", json={
            "step_id": step_id, "reason": "Not applicable",
        }, headers=qc_h)
        assert resp.status_code == 200
        sr = next(s for s in resp.json()["step_results"] if s["step_id"] == step_id)
        assert sr["status"] == "skipped"
        assert sr["skip_reason"] == "Not applicable"

    def test_skip_counts_as_passed(self, qc_engineer, admin, sample_product):
        qc_h = _auth_header(qc_engineer["token"])
        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "1", "power_supply": "DC",
            "serial_number": "SN-SKIP-PASS",
        }, headers=qc_h)
        test_id = resp.json()["id"]
        for sr in resp.json()["step_results"]:
            client_test.post(f"/api/tests/{test_id}/skip-step", json={
                "step_id": sr["step_id"], "reason": "Skipped",
            }, headers=qc_h)
        resp = client_test.post(f"/api/tests/{test_id}/complete", headers=qc_h)
        assert resp.status_code == 200
        assert resp.json()["status"] == "passed"


# ==================== 22. FAILURE TRENDS & CONFIDENCE ====================


class TestAnalyticsEndpoints:
    def test_failure_trends(self, admin):
        resp = client_test.get("/api/analytics/failure-trends?days=30",
                               headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_confidence_distribution(self, admin):
        resp = client_test.get("/api/analytics/confidence-distribution?days=30",
                               headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        data = resp.json()
        assert "distribution" in data
        assert "per_step" in data

    def test_export_excel(self, admin):
        resp = client_test.get("/api/analytics/export-excel",
                               headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        assert "spreadsheet" in resp.headers.get("content-type", "")

    def test_analytics_unauth(self):
        for ep in ["/api/analytics/failure-trends", "/api/analytics/confidence-distribution", "/api/analytics/export-excel"]:
            resp = client_test.get(ep)
            assert resp.status_code == 401, f"{ep} should require auth"


# ==================== 23. IMAGE SIZE & PAGINATION & SECURITY ====================


class TestImageSizeAndSecurity:
    def test_oversized_image_rejected(self, qc_engineer, admin, sample_product):
        qc_h = _auth_header(qc_engineer["token"])
        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "1", "power_supply": "DC",
            "serial_number": "SN-BIG",
        }, headers=qc_h)
        test_id = resp.json()["id"]
        step_id = resp.json()["step_results"][0]["step_id"]
        big_image = "A" * (7 * 1024 * 1024)
        resp = client_test.post(f"/api/tests/{test_id}/verify-step", json={
            "step_id": step_id, "captured_image_base64": big_image,
        }, headers=qc_h)
        assert resp.status_code == 413

    def test_pagination(self, admin):
        resp = client_test.get("/api/tests?page=1&limit=5",
                               headers=_auth_header(admin["token"]))
        assert resp.status_code == 200

    def test_init_blocked_when_admins_exist(self, admin):
        resp = client_test.post("/api/init")
        assert resp.status_code == 200
        assert "already exist" in resp.json().get("message", "")

    def test_update_steps_requires_auth(self):
        resp = client_test.post("/api/update-steps")
        assert resp.status_code == 401

    def test_update_steps_requires_admin(self, qc_engineer):
        resp = client_test.post("/api/update-steps",
                                headers=_auth_header(qc_engineer["token"]))
        assert resp.status_code == 403

    def test_ref_history_endpoint(self, admin, sample_product):
        step_id = sample_product["step_ids"][0]
        resp = client_test.get(f"/api/steps/{step_id}/reference-history",
                               headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)


# ==================== 29. NO "UNKNOWN" IN RESPONSES ====================


class TestNoUnknownValues:
    def test_step_detail_no_unknown_phase(self, superadmin, admin, sample_product):
        """Step detail should never return 'Unknown' for phase_name."""
        sa_h = _auth_header(superadmin["token"])
        qc_uid, qc_token = _register_and_get_token("quality_engineer", "QC NoUnknown")
        qc_h = _auth_header(qc_token)

        resp = client_test.post("/api/tests", json={
            "product_id": sample_product["product_id"],
            "sensor_count": "1", "power_supply": "DC",
            "serial_number": "SN-NO-UNKNOWN",
        }, headers=qc_h)
        test_id = resp.json()["id"]

        resp = client_test.get(f"/api/step-testing-logs/{test_id}/detail", headers=sa_h)
        assert resp.status_code == 200
        for sr in resp.json()["step_results"]:
            assert sr.get("phase_name") != "Unknown", f"Step {sr['step_name']} has Unknown phase_name"
            assert sr.get("cv_task") != "Unknown", f"Step {sr['step_name']} has Unknown cv_task"
            assert sr.get("phase") != "Unknown", f"Step {sr['step_name']} has Unknown phase"


# ==================== 30. RETRY ANALYTICS ====================


class TestRetryAnalytics:
    def test_retry_analytics_endpoint(self, admin):
        resp = client_test.get("/api/analytics/retry-history?days=30",
                               headers=_auth_header(admin["token"]))
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_retry_analytics_unauth(self):
        resp = client_test.get("/api/analytics/retry-history")
        assert resp.status_code == 401


# ==================== 31. HELP ASSISTANT CHAT ====================


class TestHelpChat:
    def test_help_chat_requires_auth(self):
        resp = client_test.post("/api/help/chat", json={"message": "hi"})
        assert resp.status_code == 401

    def test_help_chat_rejects_empty_message(self, qc_engineer):
        resp = client_test.post(
            "/api/help/chat", json={"message": "   "},
            headers=_auth_header(qc_engineer["token"]),
        )
        assert resp.status_code == 400

    def test_help_chat_returns_reply(self, qc_engineer, monkeypatch):
        async def _fake_chat(message, history=None):
            return f"ANSWER for: {message} (turns={len(history or [])})"

        import server as _server
        monkeypatch.setattr(_server, "chat_with_ai", _fake_chat)

        resp = client_test.post(
            "/api/help/chat",
            json={"message": "How do I skip a step?",
                  "history": [{"role": "assistant", "content": "hello"}]},
            headers=_auth_header(qc_engineer["token"]),
        )
        assert resp.status_code == 200
        body = resp.json()
        assert "ANSWER for: How do I skip a step?" in body["reply"]
        assert body["reply"].endswith("(turns=1)")

    def test_help_chat_rejects_oversized_message(self, qc_engineer):
        resp = client_test.post(
            "/api/help/chat", json={"message": "x" * 2001},
            headers=_auth_header(qc_engineer["token"]),
        )
        assert resp.status_code == 413
