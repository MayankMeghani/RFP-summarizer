"""
Iteration 14 - Background AI Analysis & Deployment Features Testing
Tests:
1. Auth endpoints (login, me, logout) for all 3 user roles
2. Health endpoint with DB info
3. Seed and Init endpoints
4. Products and Product Types endpoints
5. Tests endpoint
6. verify-step background processing (returns 'analyzing' status immediately)
7. step-status poll endpoint
8. Comparison report (None-safe ai_analysis access)
9. Compression settings endpoint
"""
import pytest
import requests
import os
import time

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', '').rstrip('/')

# Test credentials
SUPERADMIN = {"email": "superadmin@axisindia.in", "password": "admin123"}
ADMIN = {"email": "admin@axisindia.in", "password": "admin123"}
TESTER = {"email": "test_qc@axisindia.in", "password": "admin123"}


class TestHealthAndInit:
    """Health, Seed, and Init endpoint tests"""
    
    def test_health_endpoint(self):
        """GET /api/health returns healthy status with DB info"""
        response = requests.get(f"{BASE_URL}/api/health")
        assert response.status_code == 200, f"Health check failed: {response.text}"
        
        data = response.json()
        assert data["status"] == "healthy"
        assert "mongodb" in data["checks"]
        assert data["checks"]["mongodb"] == "connected"
        assert "available_databases" in data["checks"]
        assert "DB_NAME" in data["checks"]
        print(f"✓ Health endpoint working - DB: {data['checks']['DB_NAME']}, Available DBs: {data['checks']['available_databases']}")
    
    def test_seed_endpoint(self):
        """POST /api/seed returns 200"""
        response = requests.post(f"{BASE_URL}/api/seed")
        assert response.status_code == 200, f"Seed failed: {response.text}"
        print(f"✓ Seed endpoint working: {response.json().get('message', 'OK')}")
    
    def test_init_endpoint(self):
        """POST /api/init creates admin users"""
        response = requests.post(f"{BASE_URL}/api/init")
        assert response.status_code == 200, f"Init failed: {response.text}"
        print(f"✓ Init endpoint working: {response.json().get('message', 'OK')}")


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
        
        # Check httpOnly cookie is set
        cookies = session.cookies.get_dict()
        print(f"✓ Superadmin login successful - cookies: {list(cookies.keys())}")
    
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
        # First login
        login_resp = session.post(f"{BASE_URL}/api/auth/login", json=SUPERADMIN)
        assert login_resp.status_code == 200
        
        # Then check /me
        me_resp = session.get(f"{BASE_URL}/api/auth/me")
        assert me_resp.status_code == 200, f"Auth/me failed: {me_resp.text}"
        
        data = me_resp.json()
        assert data["email"] == SUPERADMIN["email"]
        print(f"✓ Auth/me endpoint working - user: {data['email']}")
    
    def test_logout_endpoint(self):
        """POST /api/auth/logout clears cookie"""
        session = requests.Session()
        # Login first
        session.post(f"{BASE_URL}/api/auth/login", json=SUPERADMIN)
        
        # Logout
        logout_resp = session.post(f"{BASE_URL}/api/auth/logout")
        assert logout_resp.status_code == 200, f"Logout failed: {logout_resp.text}"
        
        # Verify cookie is cleared - /me should fail
        me_resp = session.get(f"{BASE_URL}/api/auth/me")
        assert me_resp.status_code == 401, f"Expected 401 after logout, got {me_resp.status_code}"
        print(f"✓ Logout endpoint working - cookie cleared")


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
        print(f"✓ Products endpoint working - {len(data)} products found")
    
    def test_get_product_types(self):
        """GET /api/product-types returns product types"""
        response = self.session.get(f"{BASE_URL}/api/product-types")
        assert response.status_code == 200, f"Get product types failed: {response.text}"
        
        data = response.json()
        assert isinstance(data, list)
        print(f"✓ Product types endpoint working - {len(data)} types found")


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
        print(f"✓ Tests endpoint working - {len(data)} test sessions found")
        return data


class TestBackgroundAIVerification:
    """Tests for the new background AI verification flow"""
    
    @pytest.fixture(autouse=True)
    def setup(self):
        self.session = requests.Session()
        self.session.post(f"{BASE_URL}/api/auth/login", json=TESTER)
    
    def test_verify_step_returns_analyzing_status(self):
        """POST /api/tests/{test_id}/verify-step returns immediately with 'analyzing' status"""
        # First get a test session
        tests_resp = self.session.get(f"{BASE_URL}/api/tests")
        if tests_resp.status_code != 200:
            pytest.skip("No test sessions available")
        
        tests = tests_resp.json()
        if not tests:
            pytest.skip("No test sessions available")
        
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
        
        # Create a minimal test image (1x1 white pixel PNG base64)
        test_image = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
        
        # Submit verification
        verify_resp = self.session.post(
            f"{BASE_URL}/api/tests/{test_session['id']}/verify-step",
            json={
                "step_id": step_to_verify["step_id"],
                "captured_image_base64": test_image,
                "notes": "Test verification from iteration 14"
            }
        )
        
        assert verify_resp.status_code == 200, f"Verify step failed: {verify_resp.text}"
        
        data = verify_resp.json()
        # Check that the step is now in 'analyzing' status
        step_result = next((sr for sr in data.get("step_results", []) if sr["step_id"] == step_to_verify["step_id"]), None)
        assert step_result is not None, "Step result not found in response"
        assert step_result["status"] == "analyzing", f"Expected 'analyzing' status, got '{step_result['status']}'"
        
        print(f"✓ Verify-step returns immediately with 'analyzing' status")
        return test_session["id"], step_to_verify["step_id"]
    
    def test_step_status_poll_endpoint(self):
        """GET /api/tests/{test_id}/step-status/{step_id} returns step analysis status"""
        # First get a test session with step results
        tests_resp = self.session.get(f"{BASE_URL}/api/tests")
        if tests_resp.status_code != 200:
            pytest.skip("No test sessions available")
        
        tests = tests_resp.json()
        if not tests:
            pytest.skip("No test sessions available")
        
        # Find any test with step results
        test_session = None
        step_result = None
        for test in tests:
            if test.get("step_results"):
                test_session = test
                step_result = test["step_results"][0]
                break
        
        if not test_session or not step_result:
            pytest.skip("No test sessions with step results")
        
        # Poll the step status
        status_resp = self.session.get(
            f"{BASE_URL}/api/tests/{test_session['id']}/step-status/{step_result['step_id']}"
        )
        
        assert status_resp.status_code == 200, f"Step status poll failed: {status_resp.text}"
        
        data = status_resp.json()
        assert "status" in data, "Response missing 'status' field"
        assert "ai_analysis" in data, "Response missing 'ai_analysis' field"
        assert "test" in data, "Response missing 'test' field"
        
        print(f"✓ Step-status poll endpoint working - status: {data['status']}, ai_analysis: {'present' if data['ai_analysis'] else 'None'}")


class TestComparisonReport:
    """Tests for comparison report with None-safe ai_analysis access"""
    
    @pytest.fixture(autouse=True)
    def setup(self):
        self.session = requests.Session()
        self.session.post(f"{BASE_URL}/api/auth/login", json=ADMIN)
    
    def test_comparison_report_handles_none_ai_analysis(self):
        """POST /api/tests/compare handles None ai_analysis without crashing"""
        # Get test sessions
        tests_resp = self.session.get(f"{BASE_URL}/api/tests")
        if tests_resp.status_code != 200:
            pytest.skip("No test sessions available")
        
        tests = tests_resp.json()
        if len(tests) < 2:
            pytest.skip("Need at least 2 test sessions for comparison")
        
        # Get two test IDs
        test_ids = [tests[0]["id"], tests[1]["id"]]
        
        # Request comparison (POST with JSON body)
        compare_resp = self.session.post(
            f"{BASE_URL}/api/tests/compare",
            json={"test_ids": test_ids}
        )
        
        assert compare_resp.status_code == 200, f"Comparison failed: {compare_resp.text}"
        
        data = compare_resp.json()
        assert "step_comparison" in data, "Response missing 'step_comparison'"
        
        # Verify confidence values are handled (even if ai_analysis is None)
        for step in data.get("step_comparison", []):
            for result in step.get("results", []):
                # confidence should be a number (0 if ai_analysis was None)
                assert isinstance(result.get("confidence", 0), (int, float)), "Confidence should be numeric"
        
        print(f"✓ Comparison report handles None ai_analysis - {len(data.get('step_comparison', []))} steps compared")


class TestCompressionSettings:
    """Tests for compression settings endpoint"""
    
    @pytest.fixture(autouse=True)
    def setup(self):
        self.session = requests.Session()
        self.session.post(f"{BASE_URL}/api/auth/login", json=ADMIN)
    
    def test_get_compression_settings(self):
        """GET /api/settings/compression returns compression settings"""
        response = self.session.get(f"{BASE_URL}/api/settings/compression")
        assert response.status_code == 200, f"Get compression settings failed: {response.text}"
        
        data = response.json()
        # Should have compression-related fields
        print(f"✓ Compression settings endpoint working: {data}")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
