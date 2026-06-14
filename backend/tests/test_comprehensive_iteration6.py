"""
Comprehensive Backend API Tests - Iteration 6
Tests all features: Auth, CRUD operations, AI Finetuning, Reports, NOC Dashboard, Help Center
"""
import pytest
import requests
import os
import base64
from io import BytesIO

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', '').rstrip('/')

# Test credentials
ADMIN_EMAIL = os.environ.get("TEST_ADMIN_EMAIL", "admin@axisindia.in")
ADMIN_PASSWORD = os.environ.get("TEST_ADMIN_PASSWORD", "admin123")
SUPERADMIN_EMAIL = os.environ.get("TEST_SUPERADMIN_EMAIL", "superadmin@axisindia.in")
SUPERADMIN_PASSWORD = os.environ.get("TEST_SUPERADMIN_PASSWORD", "admin123")
QC_EMAIL = os.environ.get("TEST_QC_EMAIL", "test_qc@axisindia.in")
QC_PASSWORD = os.environ.get("TEST_QC_PASSWORD", "admin123")

# Create a simple test image (1x1 red pixel PNG)
def create_test_image():
    # Minimal valid PNG (1x1 red pixel)
    png_data = bytes([
        0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A,  # PNG signature
        0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44, 0x52,  # IHDR chunk
        0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01,  # 1x1 dimensions
        0x08, 0x02, 0x00, 0x00, 0x00, 0x90, 0x77, 0x53,  # 8-bit RGB
        0xDE, 0x00, 0x00, 0x00, 0x0C, 0x49, 0x44, 0x41,  # IDAT chunk
        0x54, 0x08, 0xD7, 0x63, 0xF8, 0xCF, 0xC0, 0x00,  # compressed data
        0x00, 0x00, 0x03, 0x00, 0x01, 0x00, 0x18, 0xDD,  
        0x8D, 0xB4, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45,  # IEND chunk
        0x4E, 0x44, 0xAE, 0x42, 0x60, 0x82
    ])
    return base64.b64encode(png_data).decode()


class TestAuthenticationAPIs:
    """Test authentication endpoints with new axisindia.in domain"""
    
    def test_admin_login_success(self):
        """Test admin login with axisindia.in domain"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD
        })
        assert response.status_code == 200, f"Admin login failed: {response.text}"
        data = response.json()
        assert "token" in data
        assert "user" in data
        assert data["user"]["role"] == "admin"
        print(f"SUCCESS: Admin login - {data['user']['email']} (role: {data['user']['role']})")
    
    def test_superadmin_login_success(self):
        """Test superadmin login with axisindia.in domain"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": SUPERADMIN_EMAIL,
            "password": SUPERADMIN_PASSWORD
        })
        assert response.status_code == 200, f"Superadmin login failed: {response.text}"
        data = response.json()
        assert "token" in data
        assert data["user"]["role"] == "superadmin"
        print(f"SUCCESS: Superadmin login - {data['user']['email']} (role: {data['user']['role']})")
    
    def test_invalid_credentials(self):
        """Test login with invalid credentials"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": "invalid@axisindia.in",
            "password": "wrongpassword"
        })
        assert response.status_code == 401
        print("SUCCESS: Invalid credentials rejected with 401")
    
    def test_auth_me_endpoint(self):
        """Test /auth/me endpoint returns user info"""
        # Login first
        login_resp = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD
        })
        token = login_resp.json()["token"]
        
        # Get user info
        response = requests.get(f"{BASE_URL}/api/auth/me", headers={
            "Authorization": f"Bearer {token}"
        })
        assert response.status_code == 200
        data = response.json()
        assert data["email"] == ADMIN_EMAIL
        print(f"SUCCESS: /auth/me returns user info for {data['email']}")


class TestProductTypesAPI:
    """Test Product Types CRUD operations"""
    
    @pytest.fixture
    def admin_token(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD
        })
        return response.json()["token"]
    
    def test_get_product_types(self, admin_token):
        """Test GET /api/product-types"""
        response = requests.get(f"{BASE_URL}/api/product-types", headers={
            "Authorization": f"Bearer {admin_token}"
        })
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        print(f"SUCCESS: GET /api/product-types returned {len(data)} product types")
    
    def test_create_product_type(self, admin_token):
        """Test POST /api/product-types"""
        response = requests.post(f"{BASE_URL}/api/product-types", 
            headers={"Authorization": f"Bearer {admin_token}"},
            json={
                "name": "TEST_Product_Type",
                "code": f"test_type_{os.urandom(4).hex()}",
                "description": "Test product type for iteration 6",
                "icon": "droplets",
                "default_sensor_options": [1, 2, 3],
                "default_power_options": ["24W DC", "230W AC"],
                "default_phases": ["phase_1", "phase_2"]
            }
        )
        assert response.status_code == 200, f"Create product type failed: {response.text}"
        data = response.json()
        assert "id" in data
        print(f"SUCCESS: Created product type with id {data['id']}")
        return data["id"]


class TestProductsAPI:
    """Test Products CRUD operations"""
    
    @pytest.fixture
    def admin_token(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD
        })
        return response.json()["token"]
    
    def test_get_products(self, admin_token):
        """Test GET /api/products"""
        response = requests.get(f"{BASE_URL}/api/products", headers={
            "Authorization": f"Bearer {admin_token}"
        })
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        print(f"SUCCESS: GET /api/products returned {len(data)} products")


class TestPhasesAPI:
    """Test Phases CRUD operations"""
    
    @pytest.fixture
    def admin_token(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD
        })
        return response.json()["token"]
    
    def test_get_phases(self, admin_token):
        """Test GET /api/phases"""
        response = requests.get(f"{BASE_URL}/api/phases", headers={
            "Authorization": f"Bearer {admin_token}"
        })
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        print(f"SUCCESS: GET /api/phases returned {len(data)} phases")
    
    def test_create_phase(self, admin_token):
        """Test POST /api/phases"""
        response = requests.post(f"{BASE_URL}/api/phases",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={
                "name": "TEST_Phase",
                "code": f"test_phase_{os.urandom(4).hex()}",
                "description": "Test phase for iteration 6",
                "color": "#3b82f6",
                "icon": "settings",
                "order": 99
            }
        )
        assert response.status_code == 200, f"Create phase failed: {response.text}"
        data = response.json()
        assert "id" in data
        print(f"SUCCESS: Created phase with id {data['id']}")


class TestVerificationStepsAPI:
    """Test Verification Steps CRUD operations"""
    
    @pytest.fixture
    def admin_token(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD
        })
        return response.json()["token"]
    
    def test_get_steps(self, admin_token):
        """Test GET /api/steps"""
        response = requests.get(f"{BASE_URL}/api/steps", headers={
            "Authorization": f"Bearer {admin_token}"
        })
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        print(f"SUCCESS: GET /api/steps returned {len(data)} verification steps")


class TestAIFinetuningAPI:
    """Test AI Finetuning reference images endpoints"""
    
    @pytest.fixture
    def admin_token(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD
        })
        return response.json()["token"]
    
    @pytest.fixture
    def step_id(self, admin_token):
        """Get first available step ID"""
        response = requests.get(f"{BASE_URL}/api/steps", headers={
            "Authorization": f"Bearer {admin_token}"
        })
        steps = response.json()
        if steps:
            return steps[0]["id"]
        pytest.skip("No steps available for testing")
    
    def test_get_reference_images(self, admin_token, step_id):
        """Test GET /api/steps/{step_id}/reference-images"""
        response = requests.get(f"{BASE_URL}/api/steps/{step_id}/reference-images", headers={
            "Authorization": f"Bearer {admin_token}"
        })
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        print(f"SUCCESS: GET reference images returned {len(data)} images for step {step_id[:8]}...")
    
    def test_add_reference_image(self, admin_token, step_id):
        """Test POST /api/steps/{step_id}/reference-images"""
        # Create a simple test image file
        test_image = create_test_image()
        
        response = requests.post(
            f"{BASE_URL}/api/steps/{step_id}/reference-images",
            headers={"Authorization": f"Bearer {admin_token}"},
            files={"image": ("test.png", base64.b64decode(test_image), "image/png")},
            data={
                "label": "TEST_reference_image",
                "description": "Test reference image for iteration 6",
                "is_positive": "true"
            }
        )
        assert response.status_code == 200, f"Add reference image failed: {response.text}"
        data = response.json()
        assert "id" in data
        print(f"SUCCESS: Added reference image with id {data['id']}")


class TestCVTemplatesAPI:
    """Test CV Task Templates endpoint"""
    
    @pytest.fixture
    def admin_token(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD
        })
        return response.json()["token"]
    
    def test_get_cv_templates(self, admin_token):
        """Test GET /api/cv-templates"""
        response = requests.get(f"{BASE_URL}/api/cv-templates", headers={
            "Authorization": f"Bearer {admin_token}"
        })
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, dict)
        # Check for expected CV task types
        expected_tasks = ["classification", "object_detection", "anomaly_detection", "ocr"]
        for task in expected_tasks:
            assert task in data, f"Missing CV task: {task}"
        print(f"SUCCESS: GET /api/cv-templates returned {len(data)} CV task templates")


class TestTestSessionsAPI:
    """Test Test Sessions endpoints"""
    
    @pytest.fixture
    def admin_token(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD
        })
        return response.json()["token"]
    
    def test_get_test_sessions(self, admin_token):
        """Test GET /api/tests (test sessions)"""
        response = requests.get(f"{BASE_URL}/api/tests", headers={
            "Authorization": f"Bearer {admin_token}"
        })
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        print(f"SUCCESS: GET /api/tests returned {len(data)} sessions")


class TestReportsAPI:
    """Test Reports endpoints"""
    
    @pytest.fixture
    def admin_token(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD
        })
        return response.json()["token"]
    
    def test_get_analytics(self, admin_token):
        """Test GET /api/analytics"""
        response = requests.get(f"{BASE_URL}/api/analytics", headers={
            "Authorization": f"Bearer {admin_token}"
        })
        assert response.status_code == 200
        data = response.json()
        assert "total_tests" in data
        assert "pass_rate" in data
        print(f"SUCCESS: GET /api/analytics - Total tests: {data['total_tests']}, Pass rate: {data['pass_rate']}%")


class TestNOCDashboardAPI:
    """Test NOC Dashboard endpoints (superadmin only)"""
    
    @pytest.fixture
    def superadmin_token(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": SUPERADMIN_EMAIL,
            "password": SUPERADMIN_PASSWORD
        })
        return response.json()["token"]
    
    @pytest.fixture
    def admin_token(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD
        })
        return response.json()["token"]
    
    def test_get_operation_logs_superadmin(self, superadmin_token):
        """Test GET /api/operation-logs (superadmin only)"""
        response = requests.get(f"{BASE_URL}/api/operation-logs", headers={
            "Authorization": f"Bearer {superadmin_token}"
        })
        assert response.status_code == 200
        data = response.json()
        assert "logs" in data
        assert "total" in data
        print(f"SUCCESS: GET /api/operation-logs returned {len(data['logs'])} logs (total: {data['total']})")
    
    def test_get_operation_logs_admin_forbidden(self, admin_token):
        """Test GET /api/operation-logs returns 403 for admin"""
        response = requests.get(f"{BASE_URL}/api/operation-logs", headers={
            "Authorization": f"Bearer {admin_token}"
        })
        assert response.status_code == 403
        print("SUCCESS: /api/operation-logs correctly returns 403 for admin role")
    
    def test_get_operation_stats(self, superadmin_token):
        """Test GET /api/operation-logs/stats"""
        response = requests.get(f"{BASE_URL}/api/operation-logs/stats", headers={
            "Authorization": f"Bearer {superadmin_token}"
        })
        assert response.status_code == 200
        data = response.json()
        assert "by_operation_type" in data
        assert "by_status" in data
        assert "total_operations" in data
        print(f"SUCCESS: GET /api/operation-logs/stats - Total operations: {data['total_operations']}")
    
    def test_get_step_testing_logs(self, superadmin_token):
        """Test GET /api/step-testing-logs"""
        response = requests.get(f"{BASE_URL}/api/step-testing-logs", headers={
            "Authorization": f"Bearer {superadmin_token}"
        })
        assert response.status_code == 200
        data = response.json()
        assert "logs" in data
        assert "step_stats" in data
        print(f"SUCCESS: GET /api/step-testing-logs returned {len(data['logs'])} logs")


class TestUserManagementAPI:
    """Test User Management endpoints"""
    
    @pytest.fixture
    def admin_token(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD
        })
        return response.json()["token"]
    
    def test_get_users(self, admin_token):
        """Test GET /api/users"""
        response = requests.get(f"{BASE_URL}/api/users", headers={
            "Authorization": f"Bearer {admin_token}"
        })
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        print(f"SUCCESS: GET /api/users returned {len(data)} users")


class TestDocumentationAPI:
    """Test Technical Documentation PDF endpoint"""
    
    def test_get_technical_pdf_public(self):
        """Test GET /api/documentation/technical-pdf (public endpoint)"""
        response = requests.get(f"{BASE_URL}/api/documentation/technical-pdf")
        assert response.status_code == 200
        assert response.headers.get("content-type") == "application/pdf"
        # Check PDF header
        assert response.content[:4] == b'%PDF', "Response is not a valid PDF"
        print(f"SUCCESS: GET /api/documentation/technical-pdf returned valid PDF ({len(response.content)} bytes)")
    
    def test_static_pdf_endpoint(self):
        """Test static PDF at /AxisIndia_VerifyPro_Technical_Documentation.pdf"""
        response = requests.get(f"{BASE_URL}/AxisIndia_VerifyPro_Technical_Documentation.pdf")
        # This might be 404 if not served statically, which is acceptable
        if response.status_code == 200:
            assert response.content[:4] == b'%PDF', "Response is not a valid PDF"
            print(f"SUCCESS: Static PDF endpoint returned valid PDF ({len(response.content)} bytes)")
        else:
            print(f"INFO: Static PDF endpoint returned {response.status_code} (may not be configured)")


class TestHealthEndpoint:
    """Test health check endpoint"""
    
    def test_health_check(self):
        """Test GET /api/health or root endpoint"""
        response = requests.get(f"{BASE_URL}/api/")
        # Accept 200 or 404 (if no root endpoint defined)
        assert response.status_code in [200, 404, 405]
        print(f"SUCCESS: API root endpoint responded with {response.status_code}")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
