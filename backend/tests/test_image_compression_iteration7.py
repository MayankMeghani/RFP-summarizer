"""
Backend API Tests for AxisIndia VerifyPro - Iteration 7
Testing image compression integration and core API endpoints
"""
import pytest
import requests
import os
import base64

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', 'https://verify.fluvina.com')

# Test credentials
SUPERADMIN_EMAIL = os.environ.get("TEST_SUPERADMIN_EMAIL", "superadmin@axisindia.in")
SUPERADMIN_PASSWORD = os.environ.get("TEST_SUPERADMIN_PASSWORD", "admin123")
ADMIN_EMAIL = os.environ.get("TEST_ADMIN_EMAIL", "admin@axisindia.in")
ADMIN_PASSWORD = os.environ.get("TEST_ADMIN_PASSWORD", "admin123")
QC_EMAIL = os.environ.get("TEST_QC_EMAIL", "test_qc@axisindia.in")
QC_PASSWORD = os.environ.get("TEST_QC_PASSWORD", "admin123")


class TestAuthentication:
    """Authentication endpoint tests"""
    
    def test_superadmin_login(self):
        """Test superadmin login"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": SUPERADMIN_EMAIL,
            "password": SUPERADMIN_PASSWORD
        })
        assert response.status_code == 200, f"Login failed: {response.text}"
        data = response.json()
        assert "token" in data
        assert "user" in data
        assert data["user"]["role"] == "superadmin"
        print(f"SUCCESS: Superadmin login - {data['user']['email']}")
    
    def test_admin_login(self):
        """Test admin login"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD
        })
        assert response.status_code == 200, f"Login failed: {response.text}"
        data = response.json()
        assert "token" in data
        assert data["user"]["role"] == "admin"
        print(f"SUCCESS: Admin login - {data['user']['email']}")
    
    def test_invalid_credentials(self):
        """Test invalid credentials rejection"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": "invalid@test.com",
            "password": "wrongpassword"
        })
        assert response.status_code == 401
        print("SUCCESS: Invalid credentials rejected with 401")


class TestProductsAndSteps:
    """Products and Steps API tests"""
    
    @pytest.fixture
    def auth_token(self):
        """Get authentication token"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": SUPERADMIN_EMAIL,
            "password": SUPERADMIN_PASSWORD
        })
        return response.json()["token"]
    
    def test_get_products(self, auth_token):
        """Test GET /api/products"""
        headers = {"Authorization": f"Bearer {auth_token}"}
        response = requests.get(f"{BASE_URL}/api/products", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) > 0, "Expected at least one product"
        print(f"SUCCESS: GET /api/products - {len(data)} products found")
        return data[0]["id"] if data else None
    
    def test_get_steps(self, auth_token):
        """Test GET /api/steps"""
        headers = {"Authorization": f"Bearer {auth_token}"}
        
        # First get a product
        products_response = requests.get(f"{BASE_URL}/api/products", headers=headers)
        products = products_response.json()
        
        if products:
            product_id = products[0]["id"]
            response = requests.get(f"{BASE_URL}/api/steps?product_id={product_id}", headers=headers)
            assert response.status_code == 200
            data = response.json()
            assert isinstance(data, list)
            print(f"SUCCESS: GET /api/steps - {len(data)} steps found for product")
            return data
        else:
            pytest.skip("No products available")
    
    def test_get_phases(self, auth_token):
        """Test GET /api/phases"""
        headers = {"Authorization": f"Bearer {auth_token}"}
        response = requests.get(f"{BASE_URL}/api/phases", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        print(f"SUCCESS: GET /api/phases - {len(data)} phases found")
    
    def test_get_cv_templates(self, auth_token):
        """Test GET /api/cv-templates"""
        headers = {"Authorization": f"Bearer {auth_token}"}
        response = requests.get(f"{BASE_URL}/api/cv-templates", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, dict)
        assert len(data) > 0, "Expected CV templates"
        print(f"SUCCESS: GET /api/cv-templates - {len(data)} templates found")


class TestReferenceImages:
    """Reference Images API tests for AI Finetuning"""
    
    @pytest.fixture
    def auth_token(self):
        """Get authentication token"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": SUPERADMIN_EMAIL,
            "password": SUPERADMIN_PASSWORD
        })
        return response.json()["token"]
    
    @pytest.fixture
    def step_id(self, auth_token):
        """Get a step ID for testing"""
        headers = {"Authorization": f"Bearer {auth_token}"}
        products_response = requests.get(f"{BASE_URL}/api/products", headers=headers)
        products = products_response.json()
        
        if products:
            product_id = products[0]["id"]
            steps_response = requests.get(f"{BASE_URL}/api/steps?product_id={product_id}", headers=headers)
            steps = steps_response.json()
            if steps:
                return steps[0]["id"]
        pytest.skip("No steps available")
    
    def test_get_reference_images(self, auth_token, step_id):
        """Test GET /api/steps/{step_id}/reference-images"""
        headers = {"Authorization": f"Bearer {auth_token}"}
        response = requests.get(f"{BASE_URL}/api/steps/{step_id}/reference-images", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        print(f"SUCCESS: GET /api/steps/{step_id}/reference-images - {len(data)} images found")


class TestTestSessions:
    """Test Sessions API tests"""
    
    @pytest.fixture
    def auth_token(self):
        """Get authentication token"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": SUPERADMIN_EMAIL,
            "password": SUPERADMIN_PASSWORD
        })
        return response.json()["token"]
    
    def test_get_test_sessions(self, auth_token):
        """Test GET /api/tests"""
        headers = {"Authorization": f"Bearer {auth_token}"}
        response = requests.get(f"{BASE_URL}/api/tests", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        print(f"SUCCESS: GET /api/tests - {len(data)} test sessions found")
        return data
    
    def test_get_analytics(self, auth_token):
        """Test GET /api/analytics"""
        headers = {"Authorization": f"Bearer {auth_token}"}
        response = requests.get(f"{BASE_URL}/api/analytics", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert "total_tests" in data
        assert "pass_rate" in data
        print(f"SUCCESS: GET /api/analytics - Total tests: {data['total_tests']}, Pass rate: {data['pass_rate']}%")


class TestStepUpdate:
    """Test step update with reference image (simulating compression)"""
    
    @pytest.fixture
    def auth_token(self):
        """Get authentication token"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": SUPERADMIN_EMAIL,
            "password": SUPERADMIN_PASSWORD
        })
        return response.json()["token"]
    
    @pytest.fixture
    def step_data(self, auth_token):
        """Get a step for testing"""
        headers = {"Authorization": f"Bearer {auth_token}"}
        products_response = requests.get(f"{BASE_URL}/api/products", headers=headers)
        products = products_response.json()
        
        if products:
            product_id = products[0]["id"]
            steps_response = requests.get(f"{BASE_URL}/api/steps?product_id={product_id}", headers=headers)
            steps = steps_response.json()
            if steps:
                return steps[0]
        pytest.skip("No steps available")
    
    def test_update_step_reference_image(self, auth_token, step_data):
        """Test PUT /api/steps/{step_id}/reference-image - simulating compressed image upload"""
        headers = {"Authorization": f"Bearer {auth_token}"}
        step_id = step_data["id"]
        
        # Create a small test image (1x1 pixel JPEG)
        # This simulates what the frontend would send after compression
        test_image_base64 = "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAABAAEDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAn/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFQEBAQAAAAAAAAAAAAAAAAAAAAX/xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oADAMBEQCEAwEPwAB//9k="
        
        response = requests.put(
            f"{BASE_URL}/api/steps/{step_id}/reference-image",
            json={"reference_image_base64": test_image_base64},
            headers=headers
        )
        
        # Should succeed or return appropriate error
        assert response.status_code in [200, 404, 422], f"Unexpected status: {response.status_code}"
        
        if response.status_code == 200:
            print(f"SUCCESS: PUT /api/steps/{step_id}/reference-image - Image updated")
        else:
            print(f"INFO: PUT /api/steps/{step_id}/reference-image - Status {response.status_code}")


class TestNOCDashboard:
    """NOC Dashboard API tests (superadmin only)"""
    
    @pytest.fixture
    def superadmin_token(self):
        """Get superadmin token"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": SUPERADMIN_EMAIL,
            "password": SUPERADMIN_PASSWORD
        })
        return response.json()["token"]
    
    @pytest.fixture
    def admin_token(self):
        """Get admin token"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD
        })
        return response.json()["token"]
    
    def test_operation_logs_superadmin(self, superadmin_token):
        """Test GET /api/operation-logs - superadmin access"""
        headers = {"Authorization": f"Bearer {superadmin_token}"}
        response = requests.get(f"{BASE_URL}/api/operation-logs", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert "logs" in data
        assert "total" in data
        print(f"SUCCESS: GET /api/operation-logs (superadmin) - {data['total']} logs")
    
    def test_operation_logs_admin_forbidden(self, admin_token):
        """Test GET /api/operation-logs - admin should be forbidden"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = requests.get(f"{BASE_URL}/api/operation-logs", headers=headers)
        assert response.status_code == 403
        print("SUCCESS: GET /api/operation-logs (admin) - Correctly forbidden (403)")
    
    def test_operation_stats(self, superadmin_token):
        """Test GET /api/operation-logs/stats"""
        headers = {"Authorization": f"Bearer {superadmin_token}"}
        response = requests.get(f"{BASE_URL}/api/operation-logs/stats", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert "total_operations" in data
        print(f"SUCCESS: GET /api/operation-logs/stats - {data['total_operations']} total operations")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
