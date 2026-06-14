import requests
import sys
import json
import base64
from datetime import datetime
from io import BytesIO
from PIL import Image

class ProductVerificationTester:
    def __init__(self, base_url="http://localhost:8001"):
        self.base_url = base_url
        self.admin_token = None
        self.tester_token = None
        self.tests_run = 0
        self.tests_passed = 0
        self.product_id = None
        self.test_session_id = None

    def run_test(self, name, method, endpoint, expected_status, data=None, token=None):
        """Run a single API test"""
        url = f"{self.base_url}/api/{endpoint}"
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['Authorization'] = f'Bearer {token}'

        self.tests_run += 1
        print(f"\n🔍 Testing {name}...")
        
        try:
            if method == 'GET':
                response = requests.get(url, headers=headers)
            elif method == 'POST':
                response = requests.post(url, json=data, headers=headers)
            elif method == 'PUT':
                response = requests.put(url, json=data, headers=headers)
            elif method == 'DELETE':
                response = requests.delete(url, headers=headers)

            success = response.status_code == expected_status
            if success:
                self.tests_passed += 1
                print(f"✅ Passed - Status: {response.status_code}")
                try:
                    return success, response.json() if response.content else {}
                except:
                    return success, {}
            else:
                print(f"❌ Failed - Expected {expected_status}, got {response.status_code}")
                if response.content:
                    try:
                        error_data = response.json()
                        print(f"   Error: {error_data}")
                    except:
                        print(f"   Response: {response.text[:200]}")

            return success, {}

        except Exception as e:
            print(f"❌ Failed - Error: {str(e)}")
            return False, {}

    def test_seed_data(self):
        """Test seeding sample data"""
        success, response = self.run_test(
            "Seed Sample Data",
            "POST",
            "seed",
            200
        )
        return success

    def test_admin_login(self):
        """Test admin login"""
        success, response = self.run_test(
            "Admin Login",
            "POST",
            "auth/login",
            200,
            data={"email": "admin@verifier.com", "password": "admin123"}
        )
        if success and 'token' in response:
            self.admin_token = response['token']
            print(f"   Admin token obtained: {self.admin_token[:20]}...")
            return True
        return False

    def test_tester_login(self):
        """Test tester login"""
        success, response = self.run_test(
            "Tester Login",
            "POST",
            "auth/login",
            200,
            data={"email": "tester@verifier.com", "password": "tester123"}
        )
        if success and 'token' in response:
            self.tester_token = response['token']
            print(f"   Tester token obtained: {self.tester_token[:20]}...")
            return True
        return False

    def test_get_me_admin(self):
        """Test get current user (admin)"""
        success, response = self.run_test(
            "Get Current User (Admin)",
            "GET",
            "auth/me",
            200,
            token=self.admin_token
        )
        if success:
            print(f"   User: {response.get('name')} ({response.get('role')})")
        return success

    def test_get_me_tester(self):
        """Test get current user (tester)"""
        success, response = self.run_test(
            "Get Current User (Tester)",
            "GET",
            "auth/me",
            200,
            token=self.tester_token
        )
        if success:
            print(f"   User: {response.get('name')} ({response.get('role')})")
        return success

    def test_get_products(self):
        """Test getting products"""
        success, response = self.run_test(
            "Get Products",
            "GET",
            "products",
            200,
            token=self.admin_token
        )
        if success and response:
            print(f"   Found {len(response)} products")
            if response:
                self.product_id = response[0]['id']
                print(f"   Using product: {response[0]['name']}")
        return success

    def test_get_verification_steps(self):
        """Test getting verification steps"""
        if not self.product_id:
            print("❌ No product ID available for steps test")
            return False
            
        success, response = self.run_test(
            "Get Verification Steps",
            "GET",
            f"steps?product_id={self.product_id}",
            200,
            token=self.admin_token
        )
        if success:
            print(f"   Found {len(response)} verification steps")
        return success

    def test_get_parameters(self):
        """Test getting parameters"""
        success, response = self.run_test(
            "Get Parameters",
            "GET",
            "parameters",
            200,
            token=self.admin_token
        )
        if success:
            print(f"   Found {len(response)} parameters")
        return success

    def test_create_test_session(self):
        """Test creating a test session"""
        if not self.product_id:
            print("❌ No product ID available for test session")
            return False
            
        success, response = self.run_test(
            "Create Test Session",
            "POST",
            "tests",
            200,
            data={
                "product_id": self.product_id,
                "sensor_count": 2,
                "power_supply": "24W DC",
                "serial_number": "TEST-001"
            },
            token=self.tester_token
        )
        if success and 'id' in response:
            self.test_session_id = response['id']
            print(f"   Test session created: {self.test_session_id}")
        return success

    def test_get_test_sessions(self):
        """Test getting test sessions"""
        success, response = self.run_test(
            "Get Test Sessions",
            "GET",
            "tests",
            200,
            token=self.tester_token
        )
        if success:
            print(f"   Found {len(response)} test sessions")
        return success

    def create_test_image(self):
        """Create a simple test image in base64 format"""
        # Create a simple test image with some visual features
        img = Image.new('RGB', (400, 300), color='white')
        
        # Add some visual features (rectangles and text-like shapes)
        from PIL import ImageDraw
        draw = ImageDraw.Draw(img)
        
        # Draw some rectangles to simulate device components
        draw.rectangle([50, 50, 150, 100], fill='blue', outline='black')
        draw.rectangle([200, 50, 300, 100], fill='red', outline='black')
        draw.rectangle([50, 150, 350, 200], fill='green', outline='black')
        
        # Add some circles to simulate sensors
        draw.ellipse([100, 220, 130, 250], fill='yellow', outline='black')
        draw.ellipse([200, 220, 230, 250], fill='orange', outline='black')
        draw.ellipse([300, 220, 330, 250], fill='purple', outline='black')
        
        # Convert to base64
        buffer = BytesIO()
        img.save(buffer, format='JPEG')
        img_base64 = base64.b64encode(buffer.getvalue()).decode()
        
        return img_base64

    def test_verify_step_with_ai(self):
        """Test step verification with AI analysis"""
        if not self.test_session_id:
            print("❌ No test session ID available for step verification")
            return False
            
        # First get the test session to find step IDs
        success, session_data = self.run_test(
            "Get Test Session for Verification",
            "GET",
            f"tests/{self.test_session_id}",
            200,
            token=self.tester_token
        )
        
        if not success or not session_data.get('step_results'):
            print("❌ Could not get test session data")
            return False
            
        # Get the first step to verify
        first_step = session_data['step_results'][0]
        step_id = first_step['step_id']
        
        # Create test image
        test_image = self.create_test_image()
        
        success, response = self.run_test(
            "Verify Step with AI Analysis",
            "POST",
            f"tests/{self.test_session_id}/verify-step",
            200,
            data={
                "step_id": step_id,
                "captured_image_base64": test_image,
                "notes": "Test verification with sample image"
            },
            token=self.tester_token
        )
        
        if success:
            # Check if AI analysis was performed
            updated_steps = response.get('step_results', [])
            for step in updated_steps:
                if step['step_id'] == step_id:
                    ai_analysis = step.get('ai_analysis')
                    if ai_analysis:
                        print(f"   AI Analysis Status: {ai_analysis.get('status')}")
                        print(f"   AI Confidence: {ai_analysis.get('confidence')}%")
                        print(f"   AI Summary: {ai_analysis.get('summary', 'N/A')[:100]}...")
                    else:
                        print("   ⚠️ No AI analysis found in response")
                    break
        
        return success

    def test_analytics(self):
        """Test analytics endpoint"""
        success, response = self.run_test(
            "Get Analytics",
            "GET",
            "analytics",
            200,
            token=self.admin_token
        )
        if success:
            print(f"   Total tests: {response.get('total_tests', 0)}")
            print(f"   Pass rate: {response.get('pass_rate', 0)}%")
        return success

    def test_unauthorized_access(self):
        """Test unauthorized access (should fail)"""
        success, response = self.run_test(
            "Unauthorized Access (Should Fail)",
            "GET",
            "products",
            401  # Expecting 401 Unauthorized
        )
        return success

    def test_tester_admin_access(self):
        """Test tester trying to access admin-only endpoint (should fail)"""
        success, response = self.run_test(
            "Tester Admin Access (Should Fail)",
            "POST",
            "products",
            403,  # Expecting 403 Forbidden
            data={
                "name": "Test Product",
                "description": "Should not be created",
                "product_type": "water_analyzer"
            },
            token=self.tester_token
        )
        return success

    def test_pdf_report_generation(self):
        """Test PDF report generation for completed test"""
        if not self.test_session_id:
            print("❌ No test session ID available for PDF report")
            return False
            
        # First complete the test session
        success, response = self.run_test(
            "Complete Test Session",
            "POST",
            f"tests/{self.test_session_id}/complete",
            200,
            token=self.tester_token
        )
        
        if not success:
            print("❌ Could not complete test session for PDF generation")
            return False
            
        # Now test PDF generation
        url = f"{self.base_url}/api/tests/{self.test_session_id}/report/pdf"
        headers = {'Authorization': f'Bearer {self.tester_token}'}
        
        self.tests_run += 1
        print(f"\n🔍 Testing PDF Report Generation...")
        
        try:
            response = requests.get(url, headers=headers)
            success = response.status_code == 200
            
            if success:
                self.tests_passed += 1
                print(f"✅ Passed - Status: {response.status_code}")
                print(f"   Content-Type: {response.headers.get('Content-Type')}")
                print(f"   Content-Length: {len(response.content)} bytes")
                
                # Verify it's actually a PDF
                if response.content.startswith(b'%PDF'):
                    print("   ✅ Valid PDF format detected")
                else:
                    print("   ⚠️ Response doesn't appear to be a valid PDF")
                    
            else:
                print(f"❌ Failed - Expected 200, got {response.status_code}")
                if response.content:
                    try:
                        error_data = response.json()
                        print(f"   Error: {error_data}")
                    except:
                        print(f"   Response: {response.text[:200]}")
            
            return success
            
        except Exception as e:
            print(f"❌ Failed - Error: {str(e)}")
            return False

    def test_reference_image_upload(self):
        """Test individual step reference image upload"""
        if not self.product_id:
            print("❌ No product ID available for reference image test")
            return False
            
        # Get verification steps
        success, steps_response = self.run_test(
            "Get Steps for Reference Image Test",
            "GET",
            f"steps?product_id={self.product_id}",
            200,
            token=self.admin_token
        )
        
        if not success or not steps_response:
            print("❌ Could not get verification steps")
            return False
            
        # Use the first step
        step_id = steps_response[0]['id']
        test_image = self.create_test_image()
        
        success, response = self.run_test(
            "Upload Reference Image to Step",
            "PUT",
            f"steps/{step_id}/reference-image",
            200,
            data={"reference_image_base64": test_image},
            token=self.admin_token
        )
        
        if success:
            print(f"   Reference image uploaded to step: {steps_response[0]['name']}")
            
        return success

    def test_bulk_excel_image_upload(self):
        """Test bulk Excel image upload endpoint"""
        success, response = self.run_test(
            "Bulk Excel Image Upload",
            "POST",
            "steps/upload-reference-images",
            200,
            token=self.admin_token
        )
        
        if success:
            print(f"   Message: {response.get('message', 'No message')}")
            print(f"   Total images: {response.get('total_images', 0)}")
            
        return success

def main():
    print("🧪 Starting Product Verification System API Tests")
    print("=" * 60)
    
    tester = ProductVerificationTester()
    
    # Test sequence
    tests = [
        ("Seed Data", tester.test_seed_data),
        ("Admin Login", tester.test_admin_login),
        ("Tester Login", tester.test_tester_login),
        ("Get Current User (Admin)", tester.test_get_me_admin),
        ("Get Current User (Tester)", tester.test_get_me_tester),
        ("Get Products", tester.test_get_products),
        ("Get Verification Steps", tester.test_get_verification_steps),
        ("Get Parameters", tester.test_get_parameters),
        ("Create Test Session", tester.test_create_test_session),
        ("Get Test Sessions", tester.test_get_test_sessions),
        ("Verify Step with AI", tester.test_verify_step_with_ai),
        ("Reference Image Upload", tester.test_reference_image_upload),
        ("Bulk Excel Image Upload", tester.test_bulk_excel_image_upload),
        ("PDF Report Generation", tester.test_pdf_report_generation),
        ("Get Analytics", tester.test_analytics),
        ("Unauthorized Access", tester.test_unauthorized_access),
        ("Tester Admin Access", tester.test_tester_admin_access),
    ]
    
    print(f"\n🚀 Running {len(tests)} API tests...\n")
    
    for test_name, test_func in tests:
        try:
            test_func()
        except Exception as e:
            print(f"❌ {test_name} - Exception: {str(e)}")
    
    # Print results
    print("\n" + "=" * 60)
    print(f"📊 Test Results: {tester.tests_passed}/{tester.tests_run} passed")
    
    if tester.tests_passed == tester.tests_run:
        print("🎉 All tests passed!")
        return 0
    else:
        print(f"⚠️  {tester.tests_run - tester.tests_passed} tests failed")
        return 1

if __name__ == "__main__":
    sys.exit(main())