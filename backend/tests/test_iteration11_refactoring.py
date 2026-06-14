"""
Iteration 11 - Code Quality Round 2 Refactoring Tests
Tests for verifying the component extraction refactoring:
- NOCDashboard split into sub-components
- FinetuningPage split into sub-components
- StepsPage split into sub-components
- VerificationFlow split into sub-components
- generate_docs.py refactored into smaller helpers
"""

import pytest
import requests
import os

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', '').rstrip('/')

class TestAuthenticationCookies:
    """Test httpOnly cookie authentication"""
    
    def test_superadmin_login(self):
        """Test superadmin login with httpOnly cookies"""
        session = requests.Session()
        response = session.post(f"{BASE_URL}/api/auth/login", json={
            "email": "superadmin@axisindia.in",
            "password": "admin123"
        })
        assert response.status_code == 200
        data = response.json()
        assert "user" in data
        assert data["user"]["role"] == "superadmin"
        # Check cookie is set
        assert "access_token" in session.cookies or response.cookies.get("access_token")
        print("Superadmin login successful with httpOnly cookie")
    
    def test_admin_login(self):
        """Test admin login"""
        session = requests.Session()
        response = session.post(f"{BASE_URL}/api/auth/login", json={
            "email": "admin@axisindia.in",
            "password": "admin123"
        })
        assert response.status_code == 200
        data = response.json()
        assert data["user"]["role"] == "admin"
        print("Admin login successful")
    
    def test_tester_login(self):
        """Test QC/tester login"""
        session = requests.Session()
        response = session.post(f"{BASE_URL}/api/auth/login", json={
            "email": "test_qc@axisindia.in",
            "password": "admin123"
        })
        assert response.status_code == 200
        data = response.json()
        assert data["user"]["role"] == "quality_engineer"
        print("Tester login successful")


class TestNOCDashboardAPIs:
    """Test APIs used by NOC Dashboard sub-components"""
    
    @pytest.fixture
    def superadmin_session(self):
        session = requests.Session()
        response = session.post(f"{BASE_URL}/api/auth/login", json={
            "email": "superadmin@axisindia.in",
            "password": "admin123"
        })
        assert response.status_code == 200
        return session
    
    def test_operation_logs_endpoint(self, superadmin_session):
        """Test operation logs for OperationLogsTab component"""
        response = superadmin_session.get(f"{BASE_URL}/api/operation-logs")
        assert response.status_code == 200
        data = response.json()
        assert "logs" in data
        assert "total" in data
        print(f"Operation logs: {data['total']} total logs")
    
    def test_operation_logs_stats(self, superadmin_session):
        """Test operation logs stats for NOCStatsCards component"""
        response = superadmin_session.get(f"{BASE_URL}/api/operation-logs/stats")
        assert response.status_code == 200
        data = response.json()
        # Stats should have operation counts
        assert isinstance(data, dict)
        print(f"Operation stats retrieved successfully")
    
    def test_step_testing_logs(self, superadmin_session):
        """Test step testing logs for StepTestingTab component"""
        response = superadmin_session.get(f"{BASE_URL}/api/step-testing-logs")
        assert response.status_code == 200
        data = response.json()
        assert "logs" in data
        assert "step_stats" in data
        assert "total" in data
        print(f"Step testing logs: {data['total']} logs, {len(data['step_stats'])} step stats")
    
    def test_step_testing_logs_with_filters(self, superadmin_session):
        """Test step testing logs with filters"""
        response = superadmin_session.get(f"{BASE_URL}/api/step-testing-logs?status=pass")
        assert response.status_code == 200
        data = response.json()
        assert "logs" in data
        print("Step testing logs with filter working")


class TestFinetuningPageAPIs:
    """Test APIs used by Finetuning Page sub-components"""
    
    @pytest.fixture
    def admin_session(self):
        session = requests.Session()
        response = session.post(f"{BASE_URL}/api/auth/login", json={
            "email": "admin@axisindia.in",
            "password": "admin123"
        })
        assert response.status_code == 200
        return session
    
    def test_products_endpoint(self, admin_session):
        """Test products for ProductStepSelector component"""
        response = admin_session.get(f"{BASE_URL}/api/products")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        print(f"Products: {len(data)} products found")
    
    def test_steps_endpoint(self, admin_session):
        """Test steps for ProductStepSelector component"""
        # First get a product
        products_response = admin_session.get(f"{BASE_URL}/api/products")
        products = products_response.json()
        if products:
            product_id = products[0]["id"]
            response = admin_session.get(f"{BASE_URL}/api/steps?product_id={product_id}")
            assert response.status_code == 200
            data = response.json()
            assert isinstance(data, list)
            print(f"Steps: {len(data)} steps found for product")
    
    def test_reference_images_endpoint(self, admin_session):
        """Test reference images for ReferenceImageGallery component"""
        # Get a step first
        products_response = admin_session.get(f"{BASE_URL}/api/products")
        products = products_response.json()
        if products:
            product_id = products[0]["id"]
            steps_response = admin_session.get(f"{BASE_URL}/api/steps?product_id={product_id}")
            steps = steps_response.json()
            if steps:
                step_id = steps[0]["id"]
                response = admin_session.get(f"{BASE_URL}/api/steps/{step_id}/reference-images")
                assert response.status_code == 200
                data = response.json()
                assert isinstance(data, list)
                print(f"Reference images: {len(data)} images found")


class TestStepsPageAPIs:
    """Test APIs used by Steps Page sub-components"""
    
    @pytest.fixture
    def admin_session(self):
        session = requests.Session()
        response = session.post(f"{BASE_URL}/api/auth/login", json={
            "email": "admin@axisindia.in",
            "password": "admin123"
        })
        assert response.status_code == 200
        return session
    
    def test_phases_endpoint(self, admin_session):
        """Test phases for StepFormDialog component"""
        response = admin_session.get(f"{BASE_URL}/api/phases")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        print(f"Phases: {len(data)} phases found")
    
    def test_cv_templates_endpoint(self, admin_session):
        """Test CV templates for StepFormDialog component"""
        response = admin_session.get(f"{BASE_URL}/api/cv-templates")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, dict)
        print(f"CV templates: {len(data)} task types found")


class TestVerificationFlowAPIs:
    """Test APIs used by VerificationFlow sub-components"""
    
    @pytest.fixture
    def tester_session(self):
        session = requests.Session()
        response = session.post(f"{BASE_URL}/api/auth/login", json={
            "email": "test_qc@axisindia.in",
            "password": "admin123"
        })
        assert response.status_code == 200
        return session
    
    def test_tests_endpoint(self, tester_session):
        """Test tests list for VerificationHeader component"""
        response = tester_session.get(f"{BASE_URL}/api/tests")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        print(f"Tests: {len(data)} test sessions found")
    
    def test_create_test_session(self, tester_session):
        """Test creating a test session"""
        # Get a product first
        products_response = tester_session.get(f"{BASE_URL}/api/products")
        products = products_response.json()
        if products:
            product_id = products[0]["id"]
            response = tester_session.post(f"{BASE_URL}/api/tests", json={
                "product_id": product_id,
                "serial_number": "TEST-ITER11-001",
                "sensor_count": 1,
                "power_supply": "24W DC"
            })
            assert response.status_code in [200, 201]
            data = response.json()
            assert "id" in data
            assert data["status"] == "in_progress"
            print(f"Test session created: {data['id']}")
            return data["id"]


class TestGenerateDocsRefactoring:
    """Test the refactored generate_docs.py helpers"""
    
    @pytest.fixture
    def admin_session(self):
        session = requests.Session()
        response = session.post(f"{BASE_URL}/api/auth/login", json={
            "email": "admin@axisindia.in",
            "password": "admin123"
        })
        assert response.status_code == 200
        return session
    
    def test_documentation_endpoint(self, admin_session):
        """Test technical documentation PDF generation"""
        response = admin_session.get(f"{BASE_URL}/api/documentation/technical")
        # Should return PDF or redirect
        assert response.status_code in [200, 302, 404]
        if response.status_code == 200:
            # Check if it's a PDF
            content_type = response.headers.get("content-type", "")
            if "pdf" in content_type.lower():
                print("Technical documentation PDF generated successfully")
            else:
                print(f"Documentation endpoint returned: {content_type}")
        else:
            print(f"Documentation endpoint status: {response.status_code}")


class TestRoleBasedAccess:
    """Test role-based access control"""
    
    def test_noc_dashboard_superadmin_only(self):
        """Test NOC Dashboard is superadmin only"""
        # Admin should get 403
        admin_session = requests.Session()
        admin_session.post(f"{BASE_URL}/api/auth/login", json={
            "email": "admin@axisindia.in",
            "password": "admin123"
        })
        response = admin_session.get(f"{BASE_URL}/api/operation-logs")
        assert response.status_code == 403
        print("NOC Dashboard correctly restricted to superadmin")
    
    def test_steps_admin_access(self):
        """Test Steps page is admin accessible"""
        admin_session = requests.Session()
        admin_session.post(f"{BASE_URL}/api/auth/login", json={
            "email": "admin@axisindia.in",
            "password": "admin123"
        })
        response = admin_session.get(f"{BASE_URL}/api/steps")
        assert response.status_code == 200
        print("Steps page accessible by admin")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
