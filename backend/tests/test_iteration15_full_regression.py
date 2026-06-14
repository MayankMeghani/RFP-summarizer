"""
Iteration 15 - Full Regression Test
Tests ALL endpoints and features:
1. Health, Init, Seed endpoints
2. Auth endpoints (login, me, logout) for all 3 roles
3. Products CRUD
4. Product Types CRUD
5. Test Sessions CRUD
6. Verification Steps CRUD
7. Background AI verification (verify-step, step-status)
8. Compression settings
9. Steps and reference images
10. NOC operation logs (step-testing-logs)
11. Users CRUD
12. Documentation PDFs
13. Comparison reports
14. PDF report generation
"""
import pytest
import requests
import os
import time
import io

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', '').rstrip('/')

# Test credentials
SUPERADMIN = {"email": "superadmin@axisindia.in", "password": "admin123"}
ADMIN = {"email": "admin@axisindia.in", "password": "admin123"}
TESTER = {"email": "test_qc@axisindia.in", "password": "admin123"}


class TestHealthAndInit:
    """Health, Seed, and Init endpoint tests"""
    
    def test_health_endpoint(self):
        """GET /api/health returns healthy status"""
        response = requests.get(f"{BASE_URL}/api/health")
        assert response.status_code == 200, f"Health check failed: {response.text}"
        
        data = response.json()
        assert data["status"] == "healthy"
        assert "mongodb" in data["checks"]
        assert data["checks"]["mongodb"] == "connected"
        print(f"✓ Health endpoint working - DB: {data['checks'].get('DB_NAME', 'N/A')}")
    
    def test_seed_endpoint(self):
        """POST /api/seed returns 200"""
        response = requests.post(f"{BASE_URL}/api/seed")
        assert response.status_code == 200, f"Seed failed: {response.text}"
        print(f"✓ Seed endpoint working")
    
    def test_init_endpoint(self):
        """POST /api/init creates admin users"""
        response = requests.post(f"{BASE_URL}/api/init")
        assert response.status_code == 200, f"Init failed: {response.text}"
        print(f"✓ Init endpoint working")


class TestAuthEndpoints:
    """Authentication endpoint tests with httpOnly cookies"""
    
    def test_superadmin_login(self):
        """POST /api/auth/login with superadmin credentials"""
        session = requests.Session()
        response = session.post(f"{BASE_URL}/api/auth/login", json=SUPERADMIN)
        assert response.status_code == 200, f"Superadmin login failed: {response.text}"
        
        data = response.json()
        assert "token" in data
        assert "user" in data
        assert data["user"]["email"] == SUPERADMIN["email"]
        assert data["user"]["role"] == "superadmin"
        print(f"✓ Superadmin login successful")
    
    def test_admin_login(self):
        """POST /api/auth/login with admin credentials"""
        session = requests.Session()
        response = session.post(f"{BASE_URL}/api/auth/login", json=ADMIN)
        assert response.status_code == 200, f"Admin login failed: {response.text}"
        
        data = response.json()
        assert data["user"]["email"] == ADMIN["email"]
        assert data["user"]["role"] == "admin"
        print(f"✓ Admin login successful")
    
    def test_tester_login(self):
        """POST /api/auth/login with tester credentials"""
        session = requests.Session()
        response = session.post(f"{BASE_URL}/api/auth/login", json=TESTER)
        assert response.status_code == 200, f"Tester login failed: {response.text}"
        
        data = response.json()
        assert data["user"]["email"] == TESTER["email"]
        assert data["user"]["role"] == "quality_engineer"
        print(f"✓ Tester login successful")
    
    def test_auth_me_endpoint(self):
        """GET /api/auth/me returns current user from cookie"""
        session = requests.Session()
        login_resp = session.post(f"{BASE_URL}/api/auth/login", json=SUPERADMIN)
        assert login_resp.status_code == 200
        
        me_resp = session.get(f"{BASE_URL}/api/auth/me")
        assert me_resp.status_code == 200, f"Auth/me failed: {me_resp.text}"
        
        data = me_resp.json()
        assert data["email"] == SUPERADMIN["email"]
        print(f"✓ Auth/me endpoint working")
    
    def test_logout_endpoint(self):
        """POST /api/auth/logout clears cookie"""
        session = requests.Session()
        session.post(f"{BASE_URL}/api/auth/login", json=SUPERADMIN)
        
        logout_resp = session.post(f"{BASE_URL}/api/auth/logout")
        assert logout_resp.status_code == 200, f"Logout failed: {logout_resp.text}"
        
        me_resp = session.get(f"{BASE_URL}/api/auth/me")
        assert me_resp.status_code == 401, f"Expected 401 after logout, got {me_resp.status_code}"
        print(f"✓ Logout endpoint working")


class TestProductEndpoints:
    """Product and Product Type endpoint tests"""
    
    @pytest.fixture(autouse=True)
    def setup(self):
        self.session = requests.Session()
        self.session.post(f"{BASE_URL}/api/auth/login", json=ADMIN)
    
    def test_get_products(self):
        """GET /api/products returns product list"""
        response = self.session.get(f"{BASE_URL}/api/products")
        assert response.status_code == 200, f"Get products failed: {response.text}"
        
        data = response.json()
        assert isinstance(data, list)
        print(f"✓ Products endpoint working - {len(data)} products")
    
    def test_get_product_types(self):
        """GET /api/product-types returns product types"""
        response = self.session.get(f"{BASE_URL}/api/product-types")
        assert response.status_code == 200, f"Get product types failed: {response.text}"
        
        data = response.json()
        assert isinstance(data, list)
        print(f"✓ Product types endpoint working - {len(data)} types")
    
    def test_create_product(self):
        """POST /api/products creates a product"""
        # First get a product type
        types_resp = self.session.get(f"{BASE_URL}/api/product-types")
        types = types_resp.json()
        if not types:
            pytest.skip("No product types available")
        
        product_type_id = types[0]["id"]
        
        # Create product
        product_data = {
            "name": "TEST_Product_Iteration15",
            "description": "Test product for iteration 15",
            "product_type_id": product_type_id,
            "sensor_options": [1, 2],
            "power_options": ["24W DC"]
        }
        
        response = self.session.post(f"{BASE_URL}/api/products", json=product_data)
        assert response.status_code == 200, f"Create product failed: {response.text}"
        
        data = response.json()
        assert data["name"] == product_data["name"]
        print(f"✓ Create product working - ID: {data['id']}")
        
        # Cleanup - delete the test product
        self.session.delete(f"{BASE_URL}/api/products/{data['id']}")


class TestTestSessionEndpoints:
    """Test session endpoint tests"""
    
    @pytest.fixture(autouse=True)
    def setup(self):
        self.session = requests.Session()
        self.session.post(f"{BASE_URL}/api/auth/login", json=TESTER)
    
    def test_get_tests(self):
        """GET /api/tests returns test sessions"""
        response = self.session.get(f"{BASE_URL}/api/tests")
        assert response.status_code == 200, f"Get tests failed: {response.text}"
        
        data = response.json()
        assert isinstance(data, list)
        print(f"✓ Tests endpoint working - {len(data)} sessions")
    
    def test_create_test_session(self):
        """POST /api/tests creates a test session"""
        # Get a product first
        products_resp = self.session.get(f"{BASE_URL}/api/products")
        products = products_resp.json()
        if not products:
            pytest.skip("No products available")
        
        product = products[0]
        
        test_data = {
            "product_id": product["id"],
            "sensor_count": product.get("sensor_options", [1])[0],
            "power_supply": product.get("power_options", ["24W DC"])[0],
            "serial_number": f"TEST-IT15-{int(time.time())}"
        }
        
        response = self.session.post(f"{BASE_URL}/api/tests", json=test_data)
        assert response.status_code == 200, f"Create test failed: {response.text}"
        
        data = response.json()
        assert "id" in data
        assert data["serial_number"] == test_data["serial_number"]
        print(f"✓ Create test session working - ID: {data['id']}")
        return data


class TestBackgroundAIVerification:
    """Tests for background AI verification flow"""
    
    @pytest.fixture(autouse=True)
    def setup(self):
        self.session = requests.Session()
        self.session.post(f"{BASE_URL}/api/auth/login", json=TESTER)
    
    def test_verify_step_returns_analyzing(self):
        """POST /api/tests/{test_id}/verify-step returns 'analyzing' status"""
        tests_resp = self.session.get(f"{BASE_URL}/api/tests")
        tests = tests_resp.json()
        
        # Find a test with pending steps
        test_session = None
        step_to_verify = None
        for test in tests:
            for sr in test.get("step_results", []):
                if sr.get("status") in ["pending", "analyzing"]:
                    test_session = test
                    step_to_verify = sr
                    break
            if test_session:
                break
        
        if not test_session or not step_to_verify:
            pytest.skip("No pending steps to verify")
        
        # Minimal test image
        test_image = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
        
        verify_resp = self.session.post(
            f"{BASE_URL}/api/tests/{test_session['id']}/verify-step",
            json={
                "step_id": step_to_verify["step_id"],
                "captured_image_base64": test_image,
                "notes": "Test from iteration 15"
            }
        )
        
        assert verify_resp.status_code == 200, f"Verify step failed: {verify_resp.text}"
        
        data = verify_resp.json()
        step_result = next((sr for sr in data.get("step_results", []) if sr["step_id"] == step_to_verify["step_id"]), None)
        assert step_result is not None
        assert step_result["status"] == "analyzing"
        print(f"✓ Verify-step returns 'analyzing' status immediately")
    
    def test_step_status_poll_endpoint(self):
        """GET /api/tests/{test_id}/step-status/{step_id} returns status"""
        tests_resp = self.session.get(f"{BASE_URL}/api/tests")
        tests = tests_resp.json()
        
        test_session = None
        step_result = None
        for test in tests:
            if test.get("step_results"):
                test_session = test
                step_result = test["step_results"][0]
                break
        
        if not test_session or not step_result:
            pytest.skip("No test sessions with step results")
        
        status_resp = self.session.get(
            f"{BASE_URL}/api/tests/{test_session['id']}/step-status/{step_result['step_id']}"
        )
        
        assert status_resp.status_code == 200, f"Step status poll failed: {status_resp.text}"
        
        data = status_resp.json()
        assert "status" in data
        assert "ai_analysis" in data
        assert "test" in data
        print(f"✓ Step-status poll endpoint working - status: {data['status']}")


class TestCompleteTest:
    """Test completing a test session"""
    
    @pytest.fixture(autouse=True)
    def setup(self):
        self.session = requests.Session()
        self.session.post(f"{BASE_URL}/api/auth/login", json=TESTER)
    
    def test_complete_test(self):
        """POST /api/tests/{test_id}/complete completes a test"""
        tests_resp = self.session.get(f"{BASE_URL}/api/tests")
        tests = tests_resp.json()
        
        # Find an in_progress test
        test_session = None
        for test in tests:
            if test.get("status") == "in_progress":
                test_session = test
                break
        
        if not test_session:
            pytest.skip("No in_progress test sessions")
        
        complete_resp = self.session.post(f"{BASE_URL}/api/tests/{test_session['id']}/complete")
        assert complete_resp.status_code == 200, f"Complete test failed: {complete_resp.text}"
        
        data = complete_resp.json()
        assert data["status"] in ["passed", "failed"]
        print(f"✓ Complete test working - status: {data['status']}")


class TestPDFReport:
    """Test PDF report generation"""
    
    @pytest.fixture(autouse=True)
    def setup(self):
        self.session = requests.Session()
        self.session.post(f"{BASE_URL}/api/auth/login", json=ADMIN)
    
    def test_get_pdf_report(self):
        """GET /api/tests/{test_id}/report/pdf downloads PDF"""
        tests_resp = self.session.get(f"{BASE_URL}/api/tests")
        tests = tests_resp.json()
        
        if not tests:
            pytest.skip("No test sessions available")
        
        test_id = tests[0]["id"]
        
        pdf_resp = self.session.get(f"{BASE_URL}/api/tests/{test_id}/report/pdf")
        assert pdf_resp.status_code == 200, f"PDF report failed: {pdf_resp.text}"
        assert pdf_resp.headers.get("content-type") == "application/pdf"
        assert len(pdf_resp.content) > 0
        print(f"✓ PDF report generation working - size: {len(pdf_resp.content)} bytes")


class TestComparisonReport:
    """Tests for comparison report"""
    
    @pytest.fixture(autouse=True)
    def setup(self):
        self.session = requests.Session()
        self.session.post(f"{BASE_URL}/api/auth/login", json=ADMIN)
    
    def test_comparison_report(self):
        """POST /api/tests/compare handles comparison"""
        tests_resp = self.session.get(f"{BASE_URL}/api/tests")
        tests = tests_resp.json()
        
        if len(tests) < 2:
            pytest.skip("Need at least 2 test sessions")
        
        test_ids = [tests[0]["id"], tests[1]["id"]]
        
        compare_resp = self.session.post(
            f"{BASE_URL}/api/tests/compare",
            json={"test_ids": test_ids}
        )
        
        assert compare_resp.status_code == 200, f"Comparison failed: {compare_resp.text}"
        
        data = compare_resp.json()
        assert "step_comparison" in data
        print(f"✓ Comparison report working - {len(data.get('step_comparison', []))} steps compared")


class TestCompressionSettings:
    """Tests for compression settings"""
    
    @pytest.fixture(autouse=True)
    def setup(self):
        self.session = requests.Session()
        self.session.post(f"{BASE_URL}/api/auth/login", json=ADMIN)
    
    def test_get_compression_settings(self):
        """GET /api/settings/compression returns settings"""
        response = self.session.get(f"{BASE_URL}/api/settings/compression")
        assert response.status_code == 200, f"Get compression failed: {response.text}"
        print(f"✓ Compression settings GET working")
    
    def test_update_compression_settings(self):
        """PUT /api/settings/compression updates settings"""
        settings = {
            "max_width": 1920,
            "max_height": 1080,
            "quality": 0.85,
            "max_size_kb": 500
        }
        
        response = self.session.put(f"{BASE_URL}/api/settings/compression", json=settings)
        assert response.status_code == 200, f"Update compression failed: {response.text}"
        print(f"✓ Compression settings PUT working")


class TestStepsEndpoints:
    """Tests for verification steps"""
    
    @pytest.fixture(autouse=True)
    def setup(self):
        self.session = requests.Session()
        self.session.post(f"{BASE_URL}/api/auth/login", json=ADMIN)
    
    def test_get_steps(self):
        """GET /api/steps returns verification steps"""
        response = self.session.get(f"{BASE_URL}/api/steps")
        assert response.status_code == 200, f"Get steps failed: {response.text}"
        
        data = response.json()
        assert isinstance(data, list)
        print(f"✓ Steps endpoint working - {len(data)} steps")
    
    def test_get_reference_images(self):
        """GET /api/steps/{step_id}/reference-images returns images"""
        steps_resp = self.session.get(f"{BASE_URL}/api/steps")
        steps = steps_resp.json()
        
        if not steps:
            pytest.skip("No steps available")
        
        step_id = steps[0]["id"]
        
        response = self.session.get(f"{BASE_URL}/api/steps/{step_id}/reference-images")
        assert response.status_code == 200, f"Get reference images failed: {response.text}"
        
        data = response.json()
        assert isinstance(data, list)
        print(f"✓ Reference images endpoint working - {len(data)} images")


class TestNOCEndpoints:
    """Tests for NOC operation logs (superadmin only)"""
    
    @pytest.fixture(autouse=True)
    def setup(self):
        self.session = requests.Session()
        self.session.post(f"{BASE_URL}/api/auth/login", json=SUPERADMIN)
    
    def test_get_step_testing_logs(self):
        """GET /api/step-testing-logs returns logs"""
        response = self.session.get(f"{BASE_URL}/api/step-testing-logs")
        assert response.status_code == 200, f"Get step testing logs failed: {response.text}"
        
        data = response.json()
        assert "logs" in data
        assert "total" in data
        print(f"✓ Step testing logs working - {data['total']} total logs")


class TestUserManagement:
    """Tests for user management (admin only)"""
    
    @pytest.fixture(autouse=True)
    def setup(self):
        self.session = requests.Session()
        self.session.post(f"{BASE_URL}/api/auth/login", json=ADMIN)
    
    def test_get_users(self):
        """GET /api/users returns user list"""
        response = self.session.get(f"{BASE_URL}/api/users")
        assert response.status_code == 200, f"Get users failed: {response.text}"
        
        data = response.json()
        assert isinstance(data, list)
        print(f"✓ Users endpoint working - {len(data)} users")
    
    def test_create_user(self):
        """POST /api/users creates a user"""
        user_data = {
            "email": f"test_user_{int(time.time())}@test.com",
            "password": "testpass123",
            "name": "Test User IT15",
            "role": "quality_engineer"
        }
        
        response = self.session.post(f"{BASE_URL}/api/users", json=user_data)
        assert response.status_code == 200, f"Create user failed: {response.text}"
        
        data = response.json()
        assert "id" in data
        print(f"✓ Create user working - ID: {data['id']}")
        
        # Cleanup - delete the test user
        self.session.delete(f"{BASE_URL}/api/users/{data['id']}")


class TestDocumentationPDFs:
    """Tests for documentation PDF downloads"""
    
    @pytest.fixture(autouse=True)
    def setup(self):
        self.session = requests.Session()
        self.session.post(f"{BASE_URL}/api/auth/login", json=ADMIN)
    
    def test_technical_pdf(self):
        """GET /api/documentation/technical-pdf downloads PDF"""
        response = self.session.get(f"{BASE_URL}/api/documentation/technical-pdf")
        assert response.status_code == 200, f"Technical PDF failed: {response.text}"
        assert response.headers.get("content-type") == "application/pdf"
        print(f"✓ Technical PDF download working - {len(response.content)} bytes")
    
    def test_deployment_pdf(self):
        """GET /api/documentation/deployment-pdf downloads PDF"""
        response = self.session.get(f"{BASE_URL}/api/documentation/deployment-pdf")
        assert response.status_code == 200, f"Deployment PDF failed: {response.text}"
        assert response.headers.get("content-type") == "application/pdf"
        print(f"✓ Deployment PDF download working - {len(response.content)} bytes")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
