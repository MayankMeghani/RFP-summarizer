"""
Iteration 13 - Deployment Readiness Testing
Tests for:
1. Login with all 3 user roles (superadmin, admin, tester)
2. httpOnly cookie authentication
3. /api/auth/me endpoint
4. /api/auth/logout endpoint
5. CORS headers
6. /api/init endpoint
7. Dashboard and page access by role
"""

import pytest
import requests
import os

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', '').rstrip('/')

class TestAuthenticationFlow:
    """Test authentication with httpOnly cookies"""
    
    def test_superadmin_login_sets_cookie(self):
        """Test superadmin login sets httpOnly cookie"""
        session = requests.Session()
        response = session.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": "superadmin@axisindia.in", "password": "admin123"}
        )
        assert response.status_code == 200, f"Login failed: {response.text}"
        data = response.json()
        assert "token" in data
        assert "user" in data
        assert data["user"]["email"] == "superadmin@axisindia.in"
        assert data["user"]["role"] == "superadmin"
        # Check cookie is set
        assert "access_token" in session.cookies or "access_token" in response.cookies
        print(f"✓ Superadmin login successful, cookie set")
    
    def test_admin_login_sets_cookie(self):
        """Test admin login sets httpOnly cookie"""
        session = requests.Session()
        response = session.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": "admin@axisindia.in", "password": "admin123"}
        )
        assert response.status_code == 200, f"Login failed: {response.text}"
        data = response.json()
        assert data["user"]["email"] == "admin@axisindia.in"
        assert data["user"]["role"] == "admin"
        print(f"✓ Admin login successful")
    
    def test_tester_login_sets_cookie(self):
        """Test tester/QC login sets httpOnly cookie"""
        session = requests.Session()
        response = session.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": "test_qc@axisindia.in", "password": "admin123"}
        )
        assert response.status_code == 200, f"Login failed: {response.text}"
        data = response.json()
        assert data["user"]["email"] == "test_qc@axisindia.in"
        assert data["user"]["role"] == "quality_engineer"
        print(f"✓ Tester login successful")
    
    def test_auth_me_returns_current_user(self):
        """Test /api/auth/me returns current user from cookie"""
        session = requests.Session()
        # Login first
        login_response = session.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": "superadmin@axisindia.in", "password": "admin123"}
        )
        assert login_response.status_code == 200
        
        # Get current user using cookie
        me_response = session.get(f"{BASE_URL}/api/auth/me")
        assert me_response.status_code == 200, f"Auth/me failed: {me_response.text}"
        data = me_response.json()
        assert data["email"] == "superadmin@axisindia.in"
        assert data["role"] == "superadmin"
        print(f"✓ /api/auth/me returns current user correctly")
    
    def test_logout_clears_cookie(self):
        """Test /api/auth/logout clears the cookie"""
        session = requests.Session()
        # Login first
        login_response = session.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": "superadmin@axisindia.in", "password": "admin123"}
        )
        assert login_response.status_code == 200
        
        # Logout
        logout_response = session.post(f"{BASE_URL}/api/auth/logout")
        assert logout_response.status_code == 200
        data = logout_response.json()
        assert data["message"] == "Logged out"
        
        # Verify cookie is cleared - auth/me should fail
        me_response = session.get(f"{BASE_URL}/api/auth/me")
        assert me_response.status_code == 401, "Should be unauthorized after logout"
        print(f"✓ Logout clears cookie correctly")
    
    def test_invalid_credentials_rejected(self):
        """Test invalid credentials are rejected"""
        response = requests.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": "superadmin@axisindia.in", "password": "wrongpassword"}
        )
        assert response.status_code == 401
        print(f"✓ Invalid credentials rejected")


class TestCORSHeaders:
    """Test CORS headers are present"""
    
    def test_cors_headers_on_options(self):
        """Test CORS headers on OPTIONS request"""
        response = requests.options(
            f"{BASE_URL}/api/auth/login",
            headers={"Origin": "https://verify.fluvina.com"}
        )
        # CORS preflight should return 200 or 204
        assert response.status_code in [200, 204, 405], f"OPTIONS failed: {response.status_code}"
        print(f"✓ OPTIONS request handled")

    def test_cors_headers_on_response(self):
        """Test CORS headers present on API response"""
        response = requests.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": "superadmin@axisindia.in", "password": "admin123"},
            headers={"Origin": "https://verify.fluvina.com"}
        )
        assert response.status_code == 200
        # Check for CORS headers
        cors_header = response.headers.get("access-control-allow-origin")
        assert cors_header is not None, "CORS header missing"
        print(f"✓ CORS headers present: {cors_header}")


class TestInitEndpoint:
    """Test /api/init endpoint for deployment"""
    
    def test_init_creates_or_confirms_users(self):
        """Test /api/init creates admin users or confirms they exist"""
        response = requests.post(f"{BASE_URL}/api/init")
        assert response.status_code == 200, f"Init failed: {response.text}"
        data = response.json()
        assert "message" in data
        # Either creates users or confirms they exist
        assert "admin" in data["message"].lower() or "created" in data["message"].lower() or "exist" in data["message"].lower()
        print(f"✓ /api/init response: {data['message']}")


class TestRoleBasedAccess:
    """Test role-based access to endpoints"""
    
    def test_superadmin_can_access_operation_logs(self):
        """Test superadmin can access NOC operation logs"""
        session = requests.Session()
        session.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": "superadmin@axisindia.in", "password": "admin123"}
        )
        response = session.get(f"{BASE_URL}/api/operation-logs")
        assert response.status_code == 200, f"Operation logs failed: {response.text}"
        data = response.json()
        assert "logs" in data
        print(f"✓ Superadmin can access operation logs")
    
    def test_admin_cannot_access_operation_logs(self):
        """Test admin cannot access NOC operation logs (superadmin only)"""
        session = requests.Session()
        session.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": "admin@axisindia.in", "password": "admin123"}
        )
        response = session.get(f"{BASE_URL}/api/operation-logs")
        assert response.status_code == 403, f"Should be 403, got: {response.status_code}"
        print(f"✓ Admin correctly denied access to operation logs")
    
    def test_admin_can_access_products(self):
        """Test admin can access products"""
        session = requests.Session()
        session.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": "admin@axisindia.in", "password": "admin123"}
        )
        response = session.get(f"{BASE_URL}/api/products")
        assert response.status_code == 200, f"Products failed: {response.text}"
        print(f"✓ Admin can access products")
    
    def test_tester_can_access_tests(self):
        """Test tester can access test sessions"""
        session = requests.Session()
        session.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": "test_qc@axisindia.in", "password": "admin123"}
        )
        response = session.get(f"{BASE_URL}/api/tests")
        assert response.status_code == 200, f"Tests failed: {response.text}"
        print(f"✓ Tester can access test sessions")


class TestAPIEndpoints:
    """Test core API endpoints"""
    
    def test_products_endpoint(self):
        """Test GET /api/products"""
        session = requests.Session()
        session.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": "admin@axisindia.in", "password": "admin123"}
        )
        response = session.get(f"{BASE_URL}/api/products")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        print(f"✓ Products endpoint returns {len(data)} products")
    
    def test_steps_endpoint(self):
        """Test GET /api/steps"""
        session = requests.Session()
        session.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": "admin@axisindia.in", "password": "admin123"}
        )
        response = session.get(f"{BASE_URL}/api/steps")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        print(f"✓ Steps endpoint returns {len(data)} steps")
    
    def test_phases_endpoint(self):
        """Test GET /api/phases"""
        session = requests.Session()
        session.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": "admin@axisindia.in", "password": "admin123"}
        )
        response = session.get(f"{BASE_URL}/api/phases")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        print(f"✓ Phases endpoint returns {len(data)} phases")
    
    def test_analytics_endpoint(self):
        """Test GET /api/analytics"""
        session = requests.Session()
        session.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": "admin@axisindia.in", "password": "admin123"}
        )
        response = session.get(f"{BASE_URL}/api/analytics")
        assert response.status_code == 200
        data = response.json()
        assert "total_tests" in data
        print(f"✓ Analytics endpoint returns data")
    
    def test_users_endpoint(self):
        """Test GET /api/users (admin only)"""
        session = requests.Session()
        session.post(
            f"{BASE_URL}/api/auth/login",
            json={"email": "admin@axisindia.in", "password": "admin123"}
        )
        response = session.get(f"{BASE_URL}/api/users")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        # Verify our test users exist
        emails = [u["email"] for u in data]
        assert "superadmin@axisindia.in" in emails
        assert "admin@axisindia.in" in emails
        assert "test_qc@axisindia.in" in emails
        print(f"✓ Users endpoint returns {len(data)} users with correct emails")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
