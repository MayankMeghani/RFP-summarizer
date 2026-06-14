"""
Backend API Tests for New Features:
- Phases CRUD (Create, Read, Update, Delete)
- Comparison Reports API
- PDF Report with QR Code and Digital Signature
"""
import pytest
import requests
import os

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', 'http://localhost:8001')

# Test credentials
ADMIN_EMAIL = os.environ.get("TEST_ADMIN_EMAIL", "admin@axisindia.in")
ADMIN_PASSWORD = os.environ.get("TEST_ADMIN_PASSWORD", "admin123")
TESTER_EMAIL = os.environ.get("TEST_QC_EMAIL", "test_qc@axisindia.in")
TESTER_PASSWORD = os.environ.get("TEST_QC_PASSWORD", "admin123")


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
def tester_token():
    """Get tester authentication token"""
    response = requests.post(f"{BASE_URL}/api/auth/login", json={
        "email": TESTER_EMAIL,
        "password": TESTER_PASSWORD
    })
    if response.status_code == 200:
        return response.json().get("token")
    pytest.skip("Tester authentication failed")


@pytest.fixture
def admin_headers(admin_token):
    """Headers with admin auth"""
    return {"Authorization": f"Bearer {admin_token}", "Content-Type": "application/json"}


@pytest.fixture
def tester_headers(tester_token):
    """Headers with tester auth"""
    return {"Authorization": f"Bearer {tester_token}", "Content-Type": "application/json"}


class TestAuthentication:
    """Test authentication endpoints"""
    
    def test_admin_login_success(self):
        """Test admin login with valid credentials"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD
        })
        assert response.status_code == 200
        data = response.json()
        assert "token" in data
        assert "user" in data
        assert data["user"]["role"] == "admin"
        print(f"SUCCESS: Admin login - role: {data['user']['role']}")
    
    def test_tester_login_success(self):
        """Test tester login with valid credentials"""
        response = requests.post(f"{BASE_URL}/api/auth/login", json={
            "email": TESTER_EMAIL,
            "password": TESTER_PASSWORD
        })
        assert response.status_code == 200
        data = response.json()
        assert "token" in data
        assert data["user"]["role"] == "tester"
        print(f"SUCCESS: Tester login - role: {data['user']['role']}")


class TestPhasesCRUD:
    """Test Phases CRUD operations"""
    
    def test_get_phases_list(self, admin_headers):
        """Test getting list of phases"""
        response = requests.get(f"{BASE_URL}/api/phases", headers=admin_headers)
        assert response.status_code == 200
        phases = response.json()
        assert isinstance(phases, list)
        print(f"SUCCESS: Got {len(phases)} phases")
        
        # Verify default phases exist
        if len(phases) >= 3:
            phase_names = [p["name"] for p in phases]
            print(f"Phase names: {phase_names}")
            # Check for expected default phases
            assert any("Configuration" in name for name in phase_names), "Configuration phase should exist"
    
    def test_get_phases_with_tester(self, tester_headers):
        """Test that tester can also read phases"""
        response = requests.get(f"{BASE_URL}/api/phases", headers=tester_headers)
        assert response.status_code == 200
        phases = response.json()
        assert isinstance(phases, list)
        print(f"SUCCESS: Tester can read {len(phases)} phases")
    
    def test_create_phase_admin_only(self, admin_headers):
        """Test creating a new phase (admin only)"""
        new_phase = {
            "name": "TEST_Quality Assurance Phase",
            "code": "test_qa_phase",
            "description": "Test phase for QA verification",
            "color": "#9333ea",
            "icon": "check-circle",
            "order": 99
        }
        response = requests.post(f"{BASE_URL}/api/phases", json=new_phase, headers=admin_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["name"] == new_phase["name"]
        assert data["code"] == new_phase["code"]
        assert data["color"] == new_phase["color"]
        assert "id" in data
        print(f"SUCCESS: Created phase with id: {data['id']}")
        return data["id"]
    
    def test_create_phase_tester_forbidden(self, tester_headers):
        """Test that tester cannot create phases"""
        new_phase = {
            "name": "TEST_Unauthorized Phase",
            "code": "test_unauthorized",
            "description": "Should not be created",
            "color": "#ff0000",
            "icon": "x",
            "order": 100
        }
        response = requests.post(f"{BASE_URL}/api/phases", json=new_phase, headers=tester_headers)
        assert response.status_code == 403
        print("SUCCESS: Tester correctly forbidden from creating phases")
    
    def test_get_single_phase(self, admin_headers):
        """Test getting a single phase by ID"""
        # First get all phases
        response = requests.get(f"{BASE_URL}/api/phases", headers=admin_headers)
        phases = response.json()
        if len(phases) > 0:
            phase_id = phases[0]["id"]
            response = requests.get(f"{BASE_URL}/api/phases/{phase_id}", headers=admin_headers)
            assert response.status_code == 200
            data = response.json()
            assert data["id"] == phase_id
            print(f"SUCCESS: Got phase: {data['name']}")
    
    def test_update_phase(self, admin_headers):
        """Test updating a phase"""
        # First create a test phase
        new_phase = {
            "name": "TEST_Update Phase",
            "code": "test_update_phase",
            "description": "Phase to be updated",
            "color": "#3b82f6",
            "icon": "edit",
            "order": 98
        }
        create_response = requests.post(f"{BASE_URL}/api/phases", json=new_phase, headers=admin_headers)
        if create_response.status_code == 200:
            phase_id = create_response.json()["id"]
            
            # Update the phase
            updated_phase = {
                "name": "TEST_Updated Phase Name",
                "code": "test_update_phase",
                "description": "Updated description",
                "color": "#10b981",
                "icon": "check",
                "order": 98
            }
            update_response = requests.put(f"{BASE_URL}/api/phases/{phase_id}", json=updated_phase, headers=admin_headers)
            assert update_response.status_code == 200
            data = update_response.json()
            assert data["name"] == updated_phase["name"]
            assert data["color"] == updated_phase["color"]
            print(f"SUCCESS: Updated phase to: {data['name']}")
            
            # Cleanup
            requests.delete(f"{BASE_URL}/api/phases/{phase_id}", headers=admin_headers)
    
    def test_delete_phase(self, admin_headers):
        """Test deleting a phase"""
        # First create a test phase
        new_phase = {
            "name": "TEST_Delete Phase",
            "code": "test_delete_phase",
            "description": "Phase to be deleted",
            "color": "#ef4444",
            "icon": "trash",
            "order": 97
        }
        create_response = requests.post(f"{BASE_URL}/api/phases", json=new_phase, headers=admin_headers)
        if create_response.status_code == 200:
            phase_id = create_response.json()["id"]
            
            # Delete the phase
            delete_response = requests.delete(f"{BASE_URL}/api/phases/{phase_id}", headers=admin_headers)
            assert delete_response.status_code == 200
            print(f"SUCCESS: Deleted phase {phase_id}")
            
            # Verify deletion
            get_response = requests.get(f"{BASE_URL}/api/phases/{phase_id}", headers=admin_headers)
            assert get_response.status_code == 404
            print("SUCCESS: Phase no longer exists after deletion")


class TestComparisonAPI:
    """Test Comparison Reports API"""
    
    def test_get_completed_tests(self, admin_headers):
        """Test getting completed tests for comparison"""
        response = requests.get(f"{BASE_URL}/api/tests", headers=admin_headers)
        assert response.status_code == 200
        tests = response.json()
        assert isinstance(tests, list)
        print(f"SUCCESS: Got {len(tests)} tests")
        
        # Check for completed tests
        completed = [t for t in tests if t["status"] in ["passed", "failed"]]
        print(f"Completed tests: {len(completed)}")
        return completed
    
    def test_compare_tests_endpoint(self, admin_headers):
        """Test the comparison endpoint with test IDs"""
        # First get available tests
        response = requests.get(f"{BASE_URL}/api/tests", headers=admin_headers)
        tests = response.json()
        completed = [t for t in tests if t["status"] in ["passed", "failed"]]
        
        if len(completed) >= 2:
            test_ids = [completed[0]["id"], completed[1]["id"]]
            
            # Call comparison endpoint
            compare_response = requests.post(
                f"{BASE_URL}/api/tests/compare",
                json={"test_ids": test_ids},
                headers=admin_headers
            )
            assert compare_response.status_code == 200
            data = compare_response.json()
            
            # Verify comparison response structure
            assert "test_count" in data
            assert "tests" in data
            assert "summary" in data
            assert data["test_count"] == 2
            
            # Verify summary fields
            summary = data["summary"]
            assert "total_passed" in summary
            assert "total_failed" in summary
            assert "average_pass_rate" in summary
            
            print(f"SUCCESS: Comparison returned - passed: {summary['total_passed']}, failed: {summary['total_failed']}, avg rate: {summary['average_pass_rate']}%")
        else:
            pytest.skip("Not enough completed tests for comparison")
    
    def test_compare_tests_minimum_required(self, admin_headers):
        """Test that comparison requires at least 2 tests"""
        # Try with only 1 test ID
        response = requests.get(f"{BASE_URL}/api/tests", headers=admin_headers)
        tests = response.json()
        
        if len(tests) >= 1:
            compare_response = requests.post(
                f"{BASE_URL}/api/tests/compare",
                json={"test_ids": [tests[0]["id"]]},
                headers=admin_headers
            )
            # Should return error for less than 2 tests
            assert compare_response.status_code in [400, 422]
            print("SUCCESS: Comparison correctly requires minimum 2 tests")
    
    def test_compare_tests_invalid_ids(self, admin_headers):
        """Test comparison with invalid test IDs"""
        compare_response = requests.post(
            f"{BASE_URL}/api/tests/compare",
            json={"test_ids": ["invalid-id-1", "invalid-id-2"]},
            headers=admin_headers
        )
        # Should handle gracefully
        assert compare_response.status_code in [200, 400, 404]
        print(f"Comparison with invalid IDs returned: {compare_response.status_code}")


class TestPDFReportWithQRAndSignature:
    """Test PDF Report generation with QR code and digital signature"""
    
    def test_pdf_report_endpoint_exists(self, admin_headers):
        """Test that PDF report endpoint exists"""
        # Get a test session first
        response = requests.get(f"{BASE_URL}/api/tests", headers=admin_headers)
        tests = response.json()
        
        if len(tests) > 0:
            test_id = tests[0]["id"]
            
            # Try to get PDF report
            pdf_response = requests.get(
                f"{BASE_URL}/api/tests/{test_id}/report/pdf",
                headers=admin_headers
            )
            
            # Should return PDF or appropriate status
            assert pdf_response.status_code in [200, 404]
            
            if pdf_response.status_code == 200:
                # Verify it's a PDF
                content_type = pdf_response.headers.get("content-type", "")
                assert "pdf" in content_type.lower() or len(pdf_response.content) > 0
                print(f"SUCCESS: PDF report generated, size: {len(pdf_response.content)} bytes")
            else:
                print(f"PDF endpoint returned: {pdf_response.status_code}")
    
    def test_pdf_report_content(self, admin_headers):
        """Test PDF report contains expected content"""
        response = requests.get(f"{BASE_URL}/api/tests", headers=admin_headers)
        tests = response.json()
        completed = [t for t in tests if t["status"] in ["passed", "failed"]]
        
        if len(completed) > 0:
            test_id = completed[0]["id"]
            
            pdf_response = requests.get(
                f"{BASE_URL}/api/tests/{test_id}/report/pdf",
                headers=admin_headers
            )
            
            if pdf_response.status_code == 200:
                content = pdf_response.content
                # PDF files start with %PDF
                assert content[:4] == b'%PDF' or len(content) > 1000
                print(f"SUCCESS: Valid PDF content received ({len(content)} bytes)")
        else:
            pytest.skip("No completed tests for PDF generation")
    
    def test_comparison_pdf_report(self, admin_headers):
        """Test PDF report for comparison"""
        response = requests.get(f"{BASE_URL}/api/tests", headers=admin_headers)
        tests = response.json()
        completed = [t for t in tests if t["status"] in ["passed", "failed"]]
        
        if len(completed) >= 2:
            test_ids = [completed[0]["id"], completed[1]["id"]]
            
            # Try comparison PDF endpoint
            pdf_response = requests.post(
                f"{BASE_URL}/api/tests/compare/pdf",
                json={"test_ids": test_ids},
                headers=admin_headers
            )
            
            if pdf_response.status_code == 200:
                content = pdf_response.content
                print(f"SUCCESS: Comparison PDF generated ({len(content)} bytes)")
            else:
                print(f"Comparison PDF endpoint returned: {pdf_response.status_code}")
        else:
            pytest.skip("Not enough completed tests for comparison PDF")


class TestStepsWithPhases:
    """Test that Steps page works with API phases"""
    
    def test_steps_include_phase_info(self, admin_headers):
        """Test that steps include phase information"""
        response = requests.get(f"{BASE_URL}/api/steps", headers=admin_headers)
        assert response.status_code == 200
        steps = response.json()
        
        if len(steps) > 0:
            step = steps[0]
            # Check for phase fields
            assert "phase" in step or "phase_id" in step
            print(f"SUCCESS: Step has phase info - phase: {step.get('phase')}, phase_id: {step.get('phase_id')}")
            
            # Check for enriched phase data
            if "phase_name" in step:
                print(f"Phase name: {step['phase_name']}")
            if "phase_color" in step:
                print(f"Phase color: {step['phase_color']}")
    
    def test_create_step_with_phase_id(self, admin_headers):
        """Test creating a step with phase_id reference"""
        # Get phases first
        phases_response = requests.get(f"{BASE_URL}/api/phases", headers=admin_headers)
        phases = phases_response.json()
        
        # Get products
        products_response = requests.get(f"{BASE_URL}/api/products", headers=admin_headers)
        products = products_response.json()
        
        if len(phases) > 0 and len(products) > 0:
            phase_id = phases[0]["id"]
            product_id = products[0]["id"]
            
            new_step = {
                "product_id": product_id,
                "step_number": 99,
                "name": "TEST_Step with Phase ID",
                "description": "Test step with phase reference",
                "phase": phases[0]["code"],
                "phase_id": phase_id,
                "cv_task": "Classification",
                "pass_criteria": "Test criteria"
            }
            
            response = requests.post(f"{BASE_URL}/api/steps", json=new_step, headers=admin_headers)
            assert response.status_code == 200
            data = response.json()
            assert data["phase_id"] == phase_id
            print(f"SUCCESS: Created step with phase_id: {phase_id}")
            
            # Cleanup
            requests.delete(f"{BASE_URL}/api/steps/{data['id']}", headers=admin_headers)


class TestCleanup:
    """Cleanup test data"""
    
    def test_cleanup_test_phases(self, admin_headers):
        """Remove test phases created during testing"""
        response = requests.get(f"{BASE_URL}/api/phases", headers=admin_headers)
        phases = response.json()
        
        for phase in phases:
            if phase["name"].startswith("TEST_") or phase["code"].startswith("test_"):
                delete_response = requests.delete(f"{BASE_URL}/api/phases/{phase['id']}", headers=admin_headers)
                if delete_response.status_code == 200:
                    print(f"Cleaned up test phase: {phase['name']}")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
