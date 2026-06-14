"""
Test Reference Images API Endpoints
Tests for the multi-photo finetuning feature for step reference images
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

# Create a simple test image (1x1 red pixel PNG)
def create_test_image():
    """Create a minimal valid PNG image for testing"""
    # PNG header + IHDR + IDAT + IEND for a 1x1 red pixel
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
    return png_data


class TestReferenceImagesAPI:
    """Test suite for reference images endpoints"""
    
    @pytest.fixture(autouse=True)
    def setup(self):
        """Setup test fixtures"""
        self.session = requests.Session()
        self.session.headers.update({"Content-Type": "application/json"})
        
    def get_admin_token(self):
        """Get admin authentication token"""
        response = self.session.post(f"{BASE_URL}/api/auth/login", json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD
        })
        if response.status_code == 200:
            return response.json().get("token")
        return None
    
    def get_superadmin_token(self):
        """Get superadmin authentication token"""
        response = self.session.post(f"{BASE_URL}/api/auth/login", json={
            "email": SUPERADMIN_EMAIL,
            "password": SUPERADMIN_PASSWORD
        })
        if response.status_code == 200:
            return response.json().get("token")
        return None
    
    def get_first_step_id(self, token):
        """Get the first step ID for testing"""
        response = self.session.get(
            f"{BASE_URL}/api/steps",
            headers={"Authorization": f"Bearer {token}"}
        )
        if response.status_code == 200 and len(response.json()) > 0:
            return response.json()[0]["id"]
        return None
    
    # ==================== Authentication Tests ====================
    
    def test_admin_login_success(self):
        """Test admin can login successfully"""
        response = self.session.post(f"{BASE_URL}/api/auth/login", json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD
        })
        assert response.status_code == 200
        data = response.json()
        assert "token" in data
        assert data["user"]["role"] == "admin"
        print(f"✓ Admin login successful - role: {data['user']['role']}")
    
    def test_superadmin_login_success(self):
        """Test superadmin can login successfully"""
        response = self.session.post(f"{BASE_URL}/api/auth/login", json={
            "email": SUPERADMIN_EMAIL,
            "password": SUPERADMIN_PASSWORD
        })
        assert response.status_code == 200
        data = response.json()
        assert "token" in data
        assert data["user"]["role"] == "superadmin"
        print(f"✓ SuperAdmin login successful - role: {data['user']['role']}")
    
    # ==================== GET Reference Images Tests ====================
    
    def test_get_reference_images_empty(self):
        """Test getting reference images for a step (may be empty)"""
        token = self.get_admin_token()
        assert token is not None, "Failed to get admin token"
        
        step_id = self.get_first_step_id(token)
        assert step_id is not None, "No steps found"
        
        response = self.session.get(
            f"{BASE_URL}/api/steps/{step_id}/reference-images",
            headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        print(f"✓ GET reference images returned {len(data)} images")
    
    def test_get_reference_images_invalid_step(self):
        """Test getting reference images for non-existent step"""
        token = self.get_admin_token()
        assert token is not None
        
        response = self.session.get(
            f"{BASE_URL}/api/steps/invalid-step-id-12345/reference-images",
            headers={"Authorization": f"Bearer {token}"}
        )
        # Should return empty list or 404
        assert response.status_code in [200, 404]
        print(f"✓ GET reference images for invalid step handled correctly")
    
    # ==================== POST Reference Image Tests ====================
    
    def test_add_reference_image_success(self):
        """Test adding a reference image to a step"""
        token = self.get_admin_token()
        assert token is not None, "Failed to get admin token"
        
        step_id = self.get_first_step_id(token)
        assert step_id is not None, "No steps found"
        
        # Create test image
        image_data = create_test_image()
        
        # Prepare multipart form data
        files = {
            'image': ('test_image.png', BytesIO(image_data), 'image/png')
        }
        data = {
            'label': 'TEST_positive_example',
            'description': 'Test reference image for positive example',
            'is_positive': 'true'
        }
        
        response = requests.post(
            f"{BASE_URL}/api/steps/{step_id}/reference-images",
            headers={"Authorization": f"Bearer {token}"},
            files=files,
            data=data
        )
        
        assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
        result = response.json()
        assert "id" in result
        print(f"✓ Added reference image with ID: {result['id']}")
        
        # Store for cleanup
        self.created_image_id = result['id']
        self.test_step_id = step_id
        
        return result['id'], step_id
    
    def test_add_reference_image_negative_example(self):
        """Test adding a negative example reference image"""
        token = self.get_admin_token()
        assert token is not None
        
        step_id = self.get_first_step_id(token)
        assert step_id is not None
        
        image_data = create_test_image()
        
        files = {
            'image': ('test_negative.png', BytesIO(image_data), 'image/png')
        }
        data = {
            'label': 'TEST_negative_example',
            'description': 'Test reference image for negative/defect example',
            'is_positive': 'false'
        }
        
        response = requests.post(
            f"{BASE_URL}/api/steps/{step_id}/reference-images",
            headers={"Authorization": f"Bearer {token}"},
            files=files,
            data=data
        )
        
        assert response.status_code == 200
        result = response.json()
        assert "id" in result
        print(f"✓ Added negative example reference image with ID: {result['id']}")
        return result['id'], step_id
    
    def test_add_reference_image_missing_label(self):
        """Test adding reference image without label fails"""
        token = self.get_admin_token()
        assert token is not None
        
        step_id = self.get_first_step_id(token)
        assert step_id is not None
        
        image_data = create_test_image()
        
        files = {
            'image': ('test.png', BytesIO(image_data), 'image/png')
        }
        data = {
            'description': 'Missing label test',
            'is_positive': 'true'
        }
        
        response = requests.post(
            f"{BASE_URL}/api/steps/{step_id}/reference-images",
            headers={"Authorization": f"Bearer {token}"},
            files=files,
            data=data
        )
        
        # Should fail with 422 (validation error)
        assert response.status_code == 422
        print(f"✓ Missing label correctly rejected with 422")
    
    def test_add_reference_image_invalid_step(self):
        """Test adding reference image to non-existent step"""
        token = self.get_admin_token()
        assert token is not None
        
        image_data = create_test_image()
        
        files = {
            'image': ('test.png', BytesIO(image_data), 'image/png')
        }
        data = {
            'label': 'TEST_invalid_step',
            'description': 'Test',
            'is_positive': 'true'
        }
        
        response = requests.post(
            f"{BASE_URL}/api/steps/invalid-step-id-99999/reference-images",
            headers={"Authorization": f"Bearer {token}"},
            files=files,
            data=data
        )
        
        assert response.status_code == 404
        print(f"✓ Invalid step correctly rejected with 404")
    
    # ==================== DELETE Reference Image Tests ====================
    
    def test_delete_reference_image_success(self):
        """Test deleting a reference image"""
        token = self.get_admin_token()
        assert token is not None
        
        # First create an image to delete
        step_id = self.get_first_step_id(token)
        assert step_id is not None
        
        image_data = create_test_image()
        
        files = {
            'image': ('test_delete.png', BytesIO(image_data), 'image/png')
        }
        data = {
            'label': 'TEST_to_delete',
            'description': 'Image to be deleted',
            'is_positive': 'true'
        }
        
        # Create image
        create_response = requests.post(
            f"{BASE_URL}/api/steps/{step_id}/reference-images",
            headers={"Authorization": f"Bearer {token}"},
            files=files,
            data=data
        )
        assert create_response.status_code == 200
        image_id = create_response.json()['id']
        
        # Delete image
        delete_response = self.session.delete(
            f"{BASE_URL}/api/steps/{step_id}/reference-images/{image_id}",
            headers={"Authorization": f"Bearer {token}"}
        )
        
        assert delete_response.status_code == 200
        print(f"✓ Successfully deleted reference image {image_id}")
    
    def test_delete_reference_image_not_found(self):
        """Test deleting non-existent reference image"""
        token = self.get_admin_token()
        assert token is not None
        
        step_id = self.get_first_step_id(token)
        assert step_id is not None
        
        response = self.session.delete(
            f"{BASE_URL}/api/steps/{step_id}/reference-images/non-existent-id-12345",
            headers={"Authorization": f"Bearer {token}"}
        )
        
        assert response.status_code == 404
        print(f"✓ Delete non-existent image correctly returned 404")
    
    # ==================== Bulk Upload Tests ====================
    
    def test_bulk_upload_finetune_images(self):
        """Test bulk uploading multiple images for finetuning"""
        token = self.get_admin_token()
        assert token is not None
        
        step_id = self.get_first_step_id(token)
        assert step_id is not None
        
        # Create multiple test images
        image_data = create_test_image()
        
        files = [
            ('images', ('bulk1.png', BytesIO(image_data), 'image/png')),
            ('images', ('bulk2.png', BytesIO(image_data), 'image/png')),
        ]
        
        response = requests.post(
            f"{BASE_URL}/api/steps/{step_id}/finetune",
            headers={"Authorization": f"Bearer {token}"},
            files=files
        )
        
        assert response.status_code == 200
        result = response.json()
        assert "uploaded" in result or "message" in result
        print(f"✓ Bulk upload successful: {result}")
    
    # ==================== Verify Reference Images in GET ====================
    
    def test_verify_reference_images_persisted(self):
        """Test that added reference images are persisted and retrievable"""
        token = self.get_admin_token()
        assert token is not None
        
        step_id = self.get_first_step_id(token)
        assert step_id is not None
        
        # Add a reference image
        image_data = create_test_image()
        
        files = {
            'image': ('test_persist.png', BytesIO(image_data), 'image/png')
        }
        data = {
            'label': 'TEST_persistence_check',
            'description': 'Testing persistence',
            'is_positive': 'true'
        }
        
        create_response = requests.post(
            f"{BASE_URL}/api/steps/{step_id}/reference-images",
            headers={"Authorization": f"Bearer {token}"},
            files=files,
            data=data
        )
        assert create_response.status_code == 200
        created_id = create_response.json()['id']
        
        # Verify it's in the list
        get_response = self.session.get(
            f"{BASE_URL}/api/steps/{step_id}/reference-images",
            headers={"Authorization": f"Bearer {token}"}
        )
        assert get_response.status_code == 200
        images = get_response.json()
        
        found = any(img['id'] == created_id for img in images)
        assert found, f"Created image {created_id} not found in list"
        print(f"✓ Reference image {created_id} persisted and retrievable")
        
        # Cleanup
        self.session.delete(
            f"{BASE_URL}/api/steps/{step_id}/reference-images/{created_id}",
            headers={"Authorization": f"Bearer {token}"}
        )


class TestReferenceImagesDataValidation:
    """Test data validation for reference images"""
    
    @pytest.fixture(autouse=True)
    def setup(self):
        self.session = requests.Session()
        
    def get_admin_token(self):
        response = self.session.post(f"{BASE_URL}/api/auth/login", json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD
        })
        if response.status_code == 200:
            return response.json().get("token")
        return None
    
    def get_first_step_id(self, token):
        response = self.session.get(
            f"{BASE_URL}/api/steps",
            headers={"Authorization": f"Bearer {token}"}
        )
        if response.status_code == 200 and len(response.json()) > 0:
            return response.json()[0]["id"]
        return None
    
    def test_reference_image_structure(self):
        """Test that reference images have correct structure"""
        token = self.get_admin_token()
        assert token is not None
        
        step_id = self.get_first_step_id(token)
        assert step_id is not None
        
        # Add an image first
        image_data = create_test_image()
        
        files = {
            'image': ('test_structure.png', BytesIO(image_data), 'image/png')
        }
        data = {
            'label': 'TEST_structure_check',
            'description': 'Structure validation test',
            'is_positive': 'true'
        }
        
        create_response = requests.post(
            f"{BASE_URL}/api/steps/{step_id}/reference-images",
            headers={"Authorization": f"Bearer {token}"},
            files=files,
            data=data
        )
        assert create_response.status_code == 200
        
        # Get and verify structure
        get_response = self.session.get(
            f"{BASE_URL}/api/steps/{step_id}/reference-images",
            headers={"Authorization": f"Bearer {token}"}
        )
        assert get_response.status_code == 200
        images = get_response.json()
        
        if len(images) > 0:
            img = images[-1]  # Get the last added
            assert "id" in img
            assert "step_id" in img
            assert "label" in img
            assert "description" in img
            assert "is_positive_example" in img
            assert "image_base64" in img
            assert "created_at" in img
            print(f"✓ Reference image structure validated")
        
        # Cleanup
        if len(images) > 0:
            self.session.delete(
                f"{BASE_URL}/api/steps/{step_id}/reference-images/{images[-1]['id']}",
                headers={"Authorization": f"Bearer {token}"}
            )


# Cleanup function to remove test data
def cleanup_test_images():
    """Remove all TEST_ prefixed reference images"""
    session = requests.Session()
    response = session.post(f"{BASE_URL}/api/auth/login", json={
        "email": ADMIN_EMAIL,
        "password": ADMIN_PASSWORD
    })
    if response.status_code != 200:
        return
    
    token = response.json().get("token")
    
    # Get all steps
    steps_response = session.get(
        f"{BASE_URL}/api/steps",
        headers={"Authorization": f"Bearer {token}"}
    )
    if steps_response.status_code != 200:
        return
    
    for step in steps_response.json():
        # Get reference images for each step
        images_response = session.get(
            f"{BASE_URL}/api/steps/{step['id']}/reference-images",
            headers={"Authorization": f"Bearer {token}"}
        )
        if images_response.status_code == 200:
            for img in images_response.json():
                if img.get('label', '').startswith('TEST_'):
                    session.delete(
                        f"{BASE_URL}/api/steps/{step['id']}/reference-images/{img['id']}",
                        headers={"Authorization": f"Bearer {token}"}
                    )
                    print(f"Cleaned up test image: {img['label']}")


if __name__ == "__main__":
    # Run cleanup before tests
    cleanup_test_images()
    pytest.main([__file__, "-v", "--tb=short"])
