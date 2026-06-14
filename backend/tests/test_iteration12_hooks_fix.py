"""
Iteration 12 - Code Quality Phase 1 Testing
Tests for React hook dependency fixes and server.py variable shadowing fixes
"""
import pytest
import requests
import os

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', '').rstrip('/')

class TestAuthEndpoints:
    """Test authentication with all 3 user roles"""
    
    def test_superadmin_login(self):
        """Test superadmin login"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": "superadmin@axisindia.in",
            "password": "admin123"
        })
        assert response.status_code == 200, f"Superadmin login failed: {response.text}"
        data = response.json()
        assert "user" in data
        assert data["user"]["role"] == "superadmin"
        return response.cookies
    
    def test_admin_login(self):
        """Test admin login"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": "admin@axisindia.in",
            "password": "admin123"
        })
        assert response.status_code == 200, f"Admin login failed: {response.text}"
        data = response.json()
        assert "user" in data
        assert data["user"]["role"] == "admin"
    
    def test_tester_login(self):
        """Test tester/QC login"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": "test_qc@axisindia.in",
            "password": "admin123"
        })
        assert response.status_code == 200, f"Tester login failed: {response.text}"
        data = response.json()
        assert "user" in data
        assert data["user"]["role"] == "quality_engineer"


class TestProductsEndpoint:
    """Test /api/products endpoint - critical for dashboard and finetuning pages"""
    
    @pytest.fixture
    def auth_cookies(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": "admin@axisindia.in",
            "password": "admin123"
        })
        return response.cookies
    
    def test_get_products(self, auth_cookies):
        """Test GET /api/products returns data"""
        response = requests.get(f"{BASE_URL}/api/products", cookies=auth_cookies)
        assert response.status_code == 200, f"Products fetch failed: {response.text}"
        data = response.json()
        assert isinstance(data, list)
        # Verify product structure if data exists
        if len(data) > 0:
            product = data[0]
            assert "id" in product
            assert "name" in product


class TestAnalyticsEndpoint:
    """Test /api/analytics endpoint - used by AdminDashboard"""
    
    @pytest.fixture
    def auth_cookies(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": "admin@axisindia.in",
            "password": "admin123"
        })
        return response.cookies
    
    def test_get_analytics(self, auth_cookies):
        """Test GET /api/analytics returns data"""
        response = requests.get(f"{BASE_URL}/api/analytics", cookies=auth_cookies)
        assert response.status_code == 200, f"Analytics fetch failed: {response.text}"
        data = response.json()
        # Verify analytics structure
        assert "total_tests" in data or isinstance(data, dict)


class TestStepsEndpoint:
    """Test /api/steps endpoint - used by StepsPage and FinetuningPage"""
    
    @pytest.fixture
    def auth_cookies(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": "admin@axisindia.in",
            "password": "admin123"
        })
        return response.cookies
    
    def test_get_steps(self, auth_cookies):
        """Test GET /api/steps returns data"""
        response = requests.get(f"{BASE_URL}/api/steps", cookies=auth_cookies)
        assert response.status_code == 200, f"Steps fetch failed: {response.text}"
        data = response.json()
        assert isinstance(data, list)


class TestPhasesEndpoint:
    """Test /api/phases endpoint - used by PhasesPage"""
    
    @pytest.fixture
    def auth_cookies(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": "admin@axisindia.in",
            "password": "admin123"
        })
        return response.cookies
    
    def test_get_phases(self, auth_cookies):
        """Test GET /api/phases returns data"""
        response = requests.get(f"{BASE_URL}/api/phases", cookies=auth_cookies)
        assert response.status_code == 200, f"Phases fetch failed: {response.text}"
        data = response.json()
        assert isinstance(data, list)


class TestParametersEndpoint:
    """Test /api/parameters endpoint - used by ParametersPage"""
    
    @pytest.fixture
    def auth_cookies(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": "admin@axisindia.in",
            "password": "admin123"
        })
        return response.cookies
    
    def test_get_parameters(self, auth_cookies):
        """Test GET /api/parameters returns data"""
        response = requests.get(f"{BASE_URL}/api/parameters", cookies=auth_cookies)
        assert response.status_code == 200, f"Parameters fetch failed: {response.text}"
        data = response.json()
        assert isinstance(data, list)


class TestProductTypesEndpoint:
    """Test /api/product-types endpoint - used by ProductTypesPage"""
    
    @pytest.fixture
    def auth_cookies(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": "admin@axisindia.in",
            "password": "admin123"
        })
        return response.cookies
    
    def test_get_product_types(self, auth_cookies):
        """Test GET /api/product-types returns data"""
        response = requests.get(f"{BASE_URL}/api/product-types", cookies=auth_cookies)
        assert response.status_code == 200, f"Product types fetch failed: {response.text}"
        data = response.json()
        assert isinstance(data, list)


class TestUsersEndpoint:
    """Test /api/users endpoint - used by UserManagementPage"""
    
    @pytest.fixture
    def auth_cookies(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": "admin@axisindia.in",
            "password": "admin123"
        })
        return response.cookies
    
    def test_get_users(self, auth_cookies):
        """Test GET /api/users returns data"""
        response = requests.get(f"{BASE_URL}/api/users", cookies=auth_cookies)
        assert response.status_code == 200, f"Users fetch failed: {response.text}"
        data = response.json()
        assert isinstance(data, list)


class TestTestsEndpoint:
    """Test /api/tests endpoint - used by TestReportsPage and TesterDashboard"""
    
    @pytest.fixture
    def auth_cookies(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": "admin@axisindia.in",
            "password": "admin123"
        })
        return response.cookies
    
    def test_get_tests(self, auth_cookies):
        """Test GET /api/tests returns data"""
        response = requests.get(f"{BASE_URL}/api/tests", cookies=auth_cookies)
        assert response.status_code == 200, f"Tests fetch failed: {response.text}"
        data = response.json()
        assert isinstance(data, list)


class TestNOCEndpoints:
    """Test NOC Dashboard endpoints - superadmin only"""
    
    @pytest.fixture
    def superadmin_cookies(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": "superadmin@axisindia.in",
            "password": "admin123"
        })
        return response.cookies
    
    @pytest.fixture
    def admin_cookies(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": "admin@axisindia.in",
            "password": "admin123"
        })
        return response.cookies
    
    def test_operation_logs_superadmin(self, superadmin_cookies):
        """Test GET /api/operation-logs for superadmin"""
        response = requests.get(f"{BASE_URL}/api/operation-logs", cookies=superadmin_cookies)
        assert response.status_code == 200, f"Operation logs fetch failed: {response.text}"
    
    def test_operation_logs_admin_forbidden(self, admin_cookies):
        """Test GET /api/operation-logs returns 403 for admin"""
        response = requests.get(f"{BASE_URL}/api/operation-logs", cookies=admin_cookies)
        assert response.status_code == 403, "Admin should not access operation logs"
    
    def test_operation_logs_stats(self, superadmin_cookies):
        """Test GET /api/operation-logs/stats"""
        response = requests.get(f"{BASE_URL}/api/operation-logs/stats", cookies=superadmin_cookies)
        assert response.status_code == 200, f"Operation logs stats failed: {response.text}"
    
    def test_step_testing_logs(self, superadmin_cookies):
        """Test GET /api/step-testing-logs"""
        response = requests.get(f"{BASE_URL}/api/step-testing-logs", cookies=superadmin_cookies)
        assert response.status_code == 200, f"Step testing logs failed: {response.text}"


class TestCVTemplatesEndpoint:
    """Test /api/cv-templates endpoint - used by StepsPage"""
    
    @pytest.fixture
    def auth_cookies(self):
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": "admin@axisindia.in",
            "password": "admin123"
        })
        return response.cookies
    
    def test_get_cv_templates(self, auth_cookies):
        """Test GET /api/cv-templates returns data"""
        response = requests.get(f"{BASE_URL}/api/cv-templates", cookies=auth_cookies)
        assert response.status_code == 200, f"CV templates fetch failed: {response.text}"
        data = response.json()
        assert isinstance(data, dict)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
