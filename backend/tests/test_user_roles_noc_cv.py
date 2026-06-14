"""
Backend API Tests for New Features (Iteration 4):
- Three User Roles: SuperAdmin, Admin, QC Engineer
- NOC Dashboard with Operation Logging (SuperAdmin only)
- CV Task Templates API
- Step Finetuning with Multiple Reference Images
"""
import pytest
import requests
import os

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', 'http://localhost:8001')

# Test credentials for three roles
SUPERADMIN_EMAIL = os.environ.get("TEST_SUPERADMIN_EMAIL", "superadmin@axisindia.in")
SUPERADMIN_PASSWORD = os.environ.get("TEST_SUPERADMIN_PASSWORD", "admin123")
ADMIN_EMAIL = os.environ.get("TEST_ADMIN_EMAIL", "admin@axisindia.in")
ADMIN_PASSWORD = os.environ.get("TEST_ADMIN_PASSWORD", "admin123")
QC_EMAIL = os.environ.get("TEST_QC_EMAIL", "test_qc@axisindia.in")
QC_PASSWORD = os.environ.get("TEST_QC_PASSWORD", "admin123")


@pytest.fixture(scope="module")
def superadmin_token():
    """Get superadmin authentication token"""
    response = requests.post(f"{BASE_URL}/api/auth/login", json={
        "email": SUPERADMIN_EMAIL,
        "password": SUPERADMIN_PASSWORD
    })
    if response.status_code == 200:
        return response.json().get("token")
    pytest.skip("SuperAdmin authentication failed - may need to seed data first")


@pytest.fixture(scope="module")
def admin_token():
    """Get admin authentication token"""
    response = requests.post(f"{BASE_URL}/api/auth/login", json={
        "email": ADMIN_EMAIL,
        "password": ADMIN_PASSWORD
    })
    if response.status_code == 200:
        return response.json().get("token")
    pytest.skip("Admin authentication failed")


@pytest.fixture(scope="module")
def qc_token():
    """Get QC Engineer authentication token"""
    response = requests.post(f"{BASE_URL}/api/auth/login", json={
        "email": QC_EMAIL,
        "password": QC_PASSWORD
    })
    if response.status_code == 200:
        return response.json().get("token")
    pytest.skip("QC Engineer authentication failed")


@pytest.fixture
def superadmin_headers(superadmin_token):
    """Headers with superadmin auth"""
    return {"Authorization": f"Bearer {superadmin_token}", "Content-Type": "application/json"}


@pytest.fixture
def admin_headers(admin_token):
    """Headers with admin auth"""
    return {"Authorization": f"Bearer {admin_token}", "Content-Type": "application/json"}


@pytest.fixture
def qc_headers(qc_token):
    """Headers with QC Engineer auth"""
    return {"Authorization": f"Bearer {qc_token}", "Content-Type": "application/json"}


class TestSeedData:
    """Ensure seed data exists before running tests"""
    
    def test_seed_data_exists_or_create(self):
        """Check if seed data exists, create if not"""
        # Try to login as superadmin
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": SUPERADMIN_EMAIL,
            "password": SUPERADMIN_PASSWORD
        })
        
        if response.status_code != 200:
            # Seed data doesn't exist, create it
            seed_response = requests.post(f"{BASE_URL}/api/seed")
            assert seed_response.status_code == 200
            print(f"SUCCESS: Seed data created - {seed_response.json()}")
        else:
            print("SUCCESS: Seed data already exists")


class TestUserRolesAuthentication:
    """Test authentication for all three user roles"""
    
    def test_superadmin_login(self):
        """Test SuperAdmin login with valid credentials"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": SUPERADMIN_EMAIL,
            "password": SUPERADMIN_PASSWORD
        })
        assert response.status_code == 200
        data = response.json()
        assert "token" in data
        assert "user" in data
        assert data["user"]["role"] == "superadmin"
        assert data["user"]["email"] == SUPERADMIN_EMAIL
        print(f"SUCCESS: SuperAdmin login - role: {data['user']['role']}, name: {data['user']['name']}")
    
    def test_admin_login(self):
        """Test Admin login with valid credentials"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD
        })
        assert response.status_code == 200
        data = response.json()
        assert "token" in data
        assert data["user"]["role"] == "admin"
        print(f"SUCCESS: Admin login - role: {data['user']['role']}, name: {data['user']['name']}")
    
    def test_qc_engineer_login(self):
        """Test QC Engineer login with valid credentials"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": QC_EMAIL,
            "password": QC_PASSWORD
        })
        assert response.status_code == 200
        data = response.json()
        assert "token" in data
        assert data["user"]["role"] == "quality_engineer"
        print(f"SUCCESS: QC Engineer login - role: {data['user']['role']}, name: {data['user']['name']}")
    
    def test_invalid_credentials(self):
        """Test login with invalid credentials"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": "invalid@test.com",
            "password": "wrongpassword"
        })
        assert response.status_code == 401
        print("SUCCESS: Invalid credentials correctly rejected")


class TestNOCDashboardAccess:
    """Test NOC Dashboard access control - SuperAdmin only"""
    
    def test_superadmin_can_access_operation_logs(self, superadmin_headers):
        """Test SuperAdmin can access operation logs"""
        response = requests.get(f"{BASE_URL}/api/operation-logs", headers=superadmin_headers)
        assert response.status_code == 200
        data = response.json()
        assert "logs" in data
        assert "total" in data
        print(f"SUCCESS: SuperAdmin accessed operation logs - total: {data['total']}, returned: {len(data['logs'])}")
    
    def test_superadmin_can_access_operation_stats(self, superadmin_headers):
        """Test SuperAdmin can access operation statistics"""
        response = requests.get(f"{BASE_URL}/api/operation-logs/stats", headers=superadmin_headers)
        assert response.status_code == 200
        data = response.json()
        assert "total_operations" in data
        assert "by_operation_type" in data
        assert "by_status" in data
        assert "by_user" in data
        assert "recent_errors" in data
        assert "average_execution_time_ms" in data
        print(f"SUCCESS: SuperAdmin accessed stats - total ops: {data['total_operations']}, avg time: {data['average_execution_time_ms']}ms")
    
    def test_admin_cannot_access_operation_logs(self, admin_headers):
        """Test Admin CANNOT access operation logs (403 Forbidden)"""
        response = requests.get(f"{BASE_URL}/api/operation-logs", headers=admin_headers)
        assert response.status_code == 403
        print("SUCCESS: Admin correctly forbidden from accessing operation logs")
    
    def test_admin_cannot_access_operation_stats(self, admin_headers):
        """Test Admin CANNOT access operation stats (403 Forbidden)"""
        response = requests.get(f"{BASE_URL}/api/operation-logs/stats", headers=admin_headers)
        assert response.status_code == 403
        print("SUCCESS: Admin correctly forbidden from accessing operation stats")
    
    def test_qc_cannot_access_operation_logs(self, qc_headers):
        """Test QC Engineer CANNOT access operation logs (403 Forbidden)"""
        response = requests.get(f"{BASE_URL}/api/operation-logs", headers=qc_headers)
        assert response.status_code == 403
        print("SUCCESS: QC Engineer correctly forbidden from accessing operation logs")
    
    def test_operation_logs_filtering(self, superadmin_headers):
        """Test operation logs filtering by type and status"""
        # Test filtering by operation type
        response = requests.get(f"{BASE_URL}/api/operation-logs?operation_type=API_CALL&limit=10", headers=superadmin_headers)
        assert response.status_code == 200
        data = response.json()
        print(f"SUCCESS: Filtered by API_CALL - found {len(data['logs'])} logs")
        
        # Test filtering by status
        response = requests.get(f"{BASE_URL}/api/operation-logs?status=SUCCESS&limit=10", headers=superadmin_headers)
        assert response.status_code == 200
        data = response.json()
        print(f"SUCCESS: Filtered by SUCCESS status - found {len(data['logs'])} logs")


class TestCVTaskTemplates:
    """Test CV Task Templates API"""
    
    def test_get_all_cv_templates(self, superadmin_headers):
        """Test getting all CV task templates"""
        response = requests.get(f"{BASE_URL}/api/cv-templates", headers=superadmin_headers)
        assert response.status_code == 200
        templates = response.json()
        
        # Should have 12 templates
        assert len(templates) == 12
        
        # Verify expected template keys
        expected_keys = [
            "classification", "object_detection", "anomaly_detection", 
            "pattern_matching", "instance_counting", "color_segmentation",
            "keypoint_detection", "geometric_analysis", "luminance_analysis",
            "ocr", "temporal_analysis", "api_call"
        ]
        for key in expected_keys:
            assert key in templates, f"Missing template: {key}"
        
        print(f"SUCCESS: Got all 12 CV templates: {list(templates.keys())}")
    
    def test_cv_template_structure(self, superadmin_headers):
        """Test CV template has correct structure"""
        response = requests.get(f"{BASE_URL}/api/cv-templates", headers=superadmin_headers)
        templates = response.json()
        
        # Check structure of classification template
        classification = templates.get("classification")
        assert classification is not None
        assert "name" in classification
        assert "description" in classification
        assert "use_case" in classification
        assert "ai_prompt_template" in classification
        assert "example" in classification
        
        print(f"SUCCESS: Template structure verified - name: {classification['name']}")
        print(f"  Description: {classification['description'][:50]}...")
        print(f"  Example: {classification['example']}")
    
    def test_get_single_cv_template(self, superadmin_headers):
        """Test getting a single CV template by key"""
        response = requests.get(f"{BASE_URL}/api/cv-templates/ocr", headers=superadmin_headers)
        assert response.status_code == 200
        data = response.json()
        assert "ocr" in data
        template = data["ocr"]
        assert template["name"] == "OCR (Optical Character Recognition)"
        print(f"SUCCESS: Got single template - {template['name']}")
    
    def test_get_invalid_cv_template(self, superadmin_headers):
        """Test getting non-existent CV template returns 404"""
        response = requests.get(f"{BASE_URL}/api/cv-templates/invalid_template", headers=superadmin_headers)
        assert response.status_code == 404
        print("SUCCESS: Invalid template correctly returns 404")
    
    def test_qc_can_access_cv_templates(self, qc_headers):
        """Test QC Engineer can access CV templates"""
        response = requests.get(f"{BASE_URL}/api/cv-templates", headers=qc_headers)
        assert response.status_code == 200
        templates = response.json()
        assert len(templates) == 12
        print("SUCCESS: QC Engineer can access CV templates")


class TestStepFinetuning:
    """Test Step Finetuning with Multiple Reference Images"""
    
    def test_get_step_reference_images(self, admin_headers):
        """Test getting reference images for a step"""
        # First get a step
        steps_response = requests.get(f"{BASE_URL}/api/steps", headers=admin_headers)
        steps = steps_response.json()
        
        if len(steps) > 0:
            step_id = steps[0]["id"]
            response = requests.get(f"{BASE_URL}/api/steps/{step_id}/reference-images", headers=admin_headers)
            assert response.status_code == 200
            images = response.json()
            assert isinstance(images, list)
            print(f"SUCCESS: Got {len(images)} reference images for step {steps[0]['name']}")
        else:
            pytest.skip("No steps available for testing")
    
    def test_bulk_finetune_endpoint_exists(self, admin_headers):
        """Test bulk finetune endpoint exists"""
        # Get a step first
        steps_response = requests.get(f"{BASE_URL}/api/steps", headers=admin_headers)
        steps = steps_response.json()
        
        if len(steps) > 0:
            step_id = steps[0]["id"]
            # Test endpoint exists (will fail without actual files, but should not 404)
            response = requests.post(
                f"{BASE_URL}/api/steps/{step_id}/finetune",
                headers={"Authorization": admin_headers["Authorization"]},
                files={}  # Empty files to test endpoint
            )
            # Should return 422 (validation error for missing files) not 404
            assert response.status_code in [200, 422, 400]
            print(f"SUCCESS: Bulk finetune endpoint exists - status: {response.status_code}")
        else:
            pytest.skip("No steps available for testing")
    
    def test_qc_cannot_add_reference_images(self, qc_headers):
        """Test QC Engineer cannot add reference images (admin only)"""
        steps_response = requests.get(f"{BASE_URL}/api/steps", headers=qc_headers)
        steps = steps_response.json()
        
        if len(steps) > 0:
            step_id = steps[0]["id"]
            response = requests.post(
                f"{BASE_URL}/api/steps/{step_id}/reference-images",
                headers={"Authorization": qc_headers["Authorization"]},
                data={"label": "test", "description": "test", "is_positive": "true"},
                files={}
            )
            # Should be 403 (forbidden) or 422 (validation error)
            assert response.status_code in [403, 422]
            print(f"SUCCESS: QC Engineer correctly restricted from adding reference images - status: {response.status_code}")


class TestRoleBasedAdminAccess:
    """Test role-based access for admin operations"""
    
    def test_superadmin_has_admin_privileges(self, superadmin_headers):
        """Test SuperAdmin can perform admin operations"""
        # SuperAdmin should be able to access admin endpoints
        response = requests.get(f"{BASE_URL}/api/products", headers=superadmin_headers)
        assert response.status_code == 200
        print("SUCCESS: SuperAdmin can access products (admin privilege)")
        
        response = requests.get(f"{BASE_URL}/api/phases", headers=superadmin_headers)
        assert response.status_code == 200
        print("SUCCESS: SuperAdmin can access phases (admin privilege)")
    
    def test_admin_can_manage_products(self, admin_headers):
        """Test Admin can manage products"""
        response = requests.get(f"{BASE_URL}/api/products", headers=admin_headers)
        assert response.status_code == 200
        print("SUCCESS: Admin can access products")
    
    def test_qc_can_read_but_not_create_products(self, qc_headers):
        """Test QC Engineer can read but not create products"""
        # Can read
        response = requests.get(f"{BASE_URL}/api/products", headers=qc_headers)
        assert response.status_code == 200
        print("SUCCESS: QC Engineer can read products")
        
        # Cannot create
        product_types_response = requests.get(f"{BASE_URL}/api/product-types", headers=qc_headers)
        if product_types_response.status_code == 200 and len(product_types_response.json()) > 0:
            product_type_id = product_types_response.json()[0]["id"]
            response = requests.post(f"{BASE_URL}/api/products", json={
                "name": "TEST_QC Product",
                "description": "Should not be created",
                "product_type_id": product_type_id
            }, headers=qc_headers)
            assert response.status_code == 403
            print("SUCCESS: QC Engineer correctly forbidden from creating products")


class TestOperationLogging:
    """Test that operations are being logged"""
    
    def test_operations_are_logged(self, superadmin_headers):
        """Test that API operations create log entries"""
        # Make some API calls
        requests.get(f"{BASE_URL}/api/products", headers=superadmin_headers)
        requests.get(f"{BASE_URL}/api/phases", headers=superadmin_headers)
        
        # Check operation logs
        response = requests.get(f"{BASE_URL}/api/operation-logs?limit=5", headers=superadmin_headers)
        assert response.status_code == 200
        data = response.json()
        
        # Should have some logs
        assert data["total"] > 0
        print(f"SUCCESS: Operations are being logged - total: {data['total']}")
        
        # Check log structure
        if len(data["logs"]) > 0:
            log = data["logs"][0]
            assert "id" in log
            assert "timestamp" in log
            assert "user_email" in log
            assert "operation_type" in log
            assert "function_name" in log
            assert "method" in log
            assert "endpoint" in log
            assert "status" in log
            print(f"SUCCESS: Log structure verified - {log['function_name']} ({log['status']})")


class TestAuthMeEndpoint:
    """Test /auth/me endpoint returns correct user info"""
    
    def test_superadmin_me(self, superadmin_headers):
        """Test /auth/me returns superadmin info"""
        response = requests.get(f"{BASE_URL}/api/auth/me", headers=superadmin_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["role"] == "superadmin"
        assert data["email"] == SUPERADMIN_EMAIL
        print(f"SUCCESS: /auth/me returns superadmin - {data['name']}")
    
    def test_admin_me(self, admin_headers):
        """Test /auth/me returns admin info"""
        response = requests.get(f"{BASE_URL}/api/auth/me", headers=admin_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["role"] == "admin"
        print(f"SUCCESS: /auth/me returns admin - {data['name']}")
    
    def test_qc_me(self, qc_headers):
        """Test /auth/me returns QC engineer info"""
        response = requests.get(f"{BASE_URL}/api/auth/me", headers=qc_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["role"] == "quality_engineer"
        print(f"SUCCESS: /auth/me returns QC engineer - {data['name']}")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
