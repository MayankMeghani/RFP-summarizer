#!/usr/bin/env python3
"""
VerifyPro Axis — Comprehensive Live Server Test
Run: python test_live_server.py
"""
import requests
import json
import sys
import time
import base64

BASE_URL = "https://verify.fluvina.com"
API = f"{BASE_URL}/api"

# Credentials
USERS = {
    "superadmin": {"email": "superadmin@verifier.com", "password": "admin123"},
    "admin": {"email": "admin@verifier.com", "password": "admin123"},
    "qc": {"email": "qc@verifier.com", "password": "admin123"},
}

# Tiny 1x1 red PNG for image upload tests
TINY_PNG = base64.b64encode(
    b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01'
    b'\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00'
    b'\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00'
    b'\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82'
).decode()

passed = 0
failed = 0
errors = []
tokens = {}


def test(name, condition, detail=""):
    global passed, failed
    if condition:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        errors.append(f"{name}: {detail}")
        print(f"  FAIL  {name} — {detail}")


def auth_header(role):
    return {"Authorization": f"Bearer {tokens[role]}"}


def section(title):
    print(f"\n{'='*60}")
    print(f"  {title}")
    print(f"{'='*60}")


# ============================================================
#  1. CONNECTIVITY & HEALTH
# ============================================================
section("1. CONNECTIVITY & HEALTH")

try:
    r = requests.get(f"{API}/", timeout=10)
    test("GET /api/ returns 200", r.status_code == 200, f"got {r.status_code}")
    test("Root response has message", "message" in r.json(), r.text[:100])
except Exception as e:
    test("Server reachable", False, str(e))
    print("\nCannot reach server. Aborting.")
    sys.exit(1)

try:
    r = requests.get(f"{API}/health", timeout=10)
    test("GET /api/health returns 200", r.status_code == 200, f"got {r.status_code}")
    if r.status_code == 200:
        data = r.json()
        test("Health: MongoDB connected", data.get("mongodb") == "connected", data.get("mongodb"))
except Exception as e:
    test("Health endpoint", False, str(e))

# ============================================================
#  2. AUTHENTICATION
# ============================================================
section("2. AUTHENTICATION")

for role, creds in USERS.items():
    r = requests.post(f"{API}/auth/login", json=creds, timeout=10)
    test(f"Login {role}", r.status_code == 200, f"got {r.status_code}: {r.text[:100]}")
    if r.status_code == 200:
        tokens[role] = r.json().get("token", "")

# Check we got all tokens
for role in USERS:
    test(f"Token obtained for {role}", role in tokens and len(tokens.get(role, "")) > 10,
         "missing token")

# /me for each role
for role in tokens:
    r = requests.get(f"{API}/auth/me", headers=auth_header(role), timeout=10)
    test(f"GET /me as {role}", r.status_code == 200, f"got {r.status_code}")
    if r.status_code == 200:
        test(f"/me email matches {role}", USERS[role]["email"] in r.json().get("email", ""),
             r.json().get("email"))

# Invalid login
r = requests.post(f"{API}/auth/login", json={"email": "superadmin@verifier.com", "password": "wrong"})
test("Login with wrong password returns 401", r.status_code == 401, f"got {r.status_code}")

# No auth
r = requests.get(f"{API}/auth/me")
test("GET /me without auth returns 401", r.status_code == 401, f"got {r.status_code}")

# ============================================================
#  3. ROLE-BASED ACCESS CONTROL
# ============================================================
section("3. ROLE-BASED ACCESS CONTROL")

# QC cannot access admin endpoints
r = requests.get(f"{API}/users", headers=auth_header("qc"))
test("QC cannot list users (403)", r.status_code == 403, f"got {r.status_code}")

r = requests.post(f"{API}/product-types", json={"name": "X", "code": "X", "description": "x"},
                   headers=auth_header("qc"))
test("QC cannot create product type (403)", r.status_code == 403, f"got {r.status_code}")

r = requests.post(f"{API}/phases", json={"name": "X", "code": "x", "description": "x",
                   "color": "#fff", "icon": "x", "order": 1}, headers=auth_header("qc"))
test("QC cannot create phase (403)", r.status_code == 403, f"got {r.status_code}")

# Admin cannot access superadmin endpoints
r = requests.get(f"{API}/operation-logs", headers=auth_header("admin"))
test("Admin cannot access operation logs (403)", r.status_code == 403, f"got {r.status_code}")

# Superadmin can access operation logs
r = requests.get(f"{API}/operation-logs", headers=auth_header("superadmin"))
test("Superadmin can access operation logs", r.status_code == 200, f"got {r.status_code}")

# Admin can list users
r = requests.get(f"{API}/users", headers=auth_header("admin"))
test("Admin can list users", r.status_code == 200, f"got {r.status_code}")

# ============================================================
#  4. CRUD: PRODUCT TYPES
# ============================================================
section("4. CRUD: PRODUCT TYPES")

r = requests.get(f"{API}/product-types", headers=auth_header("admin"))
test("List product types", r.status_code == 200, f"got {r.status_code}")
product_types = r.json() if r.status_code == 200 else []
test("Product types is a list", isinstance(product_types, list), type(product_types))

# QC can read
r = requests.get(f"{API}/product-types", headers=auth_header("qc"))
test("QC can read product types", r.status_code == 200, f"got {r.status_code}")

# ============================================================
#  5. CRUD: PHASES
# ============================================================
section("5. CRUD: PHASES")

r = requests.get(f"{API}/phases", headers=auth_header("admin"))
test("List phases", r.status_code == 200, f"got {r.status_code}")
phases = r.json() if r.status_code == 200 else []
test("Phases exist", len(phases) > 0, f"got {len(phases)} phases")

# ============================================================
#  6. CRUD: PRODUCTS
# ============================================================
section("6. CRUD: PRODUCTS")

r = requests.get(f"{API}/products", headers=auth_header("admin"))
test("List products", r.status_code == 200, f"got {r.status_code}")
products = r.json() if r.status_code == 200 else []
test("Products exist", len(products) > 0, f"got {len(products)} products")

if products:
    prod_id = products[0]["id"]
    r = requests.get(f"{API}/products/{prod_id}", headers=auth_header("admin"))
    test("Get single product", r.status_code == 200, f"got {r.status_code}")

# ============================================================
#  7. CRUD: STEPS
# ============================================================
section("7. CRUD: VERIFICATION STEPS")

r = requests.get(f"{API}/steps", headers=auth_header("admin"))
test("List all steps", r.status_code == 200, f"got {r.status_code}")
all_steps = r.json() if r.status_code == 200 else []
test("Steps exist", len(all_steps) > 0, f"got {len(all_steps)} steps")

if products:
    r = requests.get(f"{API}/steps?product_id={products[0]['id']}", headers=auth_header("admin"))
    test("Filter steps by product", r.status_code == 200, f"got {r.status_code}")
    prod_steps = r.json() if r.status_code == 200 else []
    test("Product has steps", len(prod_steps) > 0, f"got {len(prod_steps)}")

# ============================================================
#  8. CRUD: PARAMETERS
# ============================================================
section("8. CRUD: PARAMETERS")

r = requests.get(f"{API}/parameters", headers=auth_header("admin"))
test("List parameters", r.status_code == 200, f"got {r.status_code}")

# ============================================================
#  9. CV TEMPLATES
# ============================================================
section("9. CV TASK TEMPLATES")

r = requests.get(f"{API}/cv-templates", headers=auth_header("qc"))
test("List CV templates", r.status_code == 200, f"got {r.status_code}")

r = requests.get(f"{API}/cv-templates/classification", headers=auth_header("qc"))
test("Get classification template", r.status_code == 200, f"got {r.status_code}")

r = requests.get(f"{API}/cv-templates/nonexistent", headers=auth_header("qc"))
test("Get invalid template returns 404", r.status_code == 404, f"got {r.status_code}")

# ============================================================
#  10. COMPRESSION SETTINGS
# ============================================================
section("10. COMPRESSION SETTINGS")

r = requests.get(f"{API}/settings/compression", headers=auth_header("admin"))
test("Get compression settings", r.status_code == 200, f"got {r.status_code}")
if r.status_code == 200:
    test("Has max_width field", "max_width" in r.json(), r.text[:100])

r = requests.put(f"{API}/settings/compression",
                  json={"max_width": 1920, "max_height": 1080, "quality": 85, "max_size_kb": 1024},
                  headers=auth_header("admin"))
test("Update compression settings (admin)", r.status_code == 200, f"got {r.status_code}")

r = requests.put(f"{API}/settings/compression",
                  json={"max_width": 800, "max_height": 600, "quality": 75, "max_size_kb": 500},
                  headers=auth_header("qc"))
test("QC cannot update compression (403)", r.status_code == 403, f"got {r.status_code}")

# ============================================================
#  11. FULL VERIFICATION FLOW
# ============================================================
section("11. FULL VERIFICATION FLOW (E2E)")

test_id = None
step_ids = []

if products and prod_steps:
    # Create test session
    r = requests.post(f"{API}/tests", json={
        "product_id": products[0]["id"],
        "sensor_count": "4",
        "power_supply": "AC 230V",
        "serial_number": f"LIVE-TEST-{int(time.time())}",
    }, headers=auth_header("qc"))
    test("Create test session", r.status_code == 200, f"got {r.status_code}: {r.text[:150]}")

    if r.status_code == 200:
        session = r.json()
        test_id = session["id"]
        test("Session status is in_progress", session["status"] == "in_progress", session["status"])
        test("Session has step_results", len(session.get("step_results", [])) > 0,
             f"got {len(session.get('step_results', []))}")
        test("All steps pending", all(sr["status"] == "pending" for sr in session["step_results"]),
             [sr["status"] for sr in session["step_results"][:3]])

        step_ids = [sr["step_id"] for sr in session["step_results"]]

        # Verify first 2 steps (submit image, poll for AI result)
        for i, sid in enumerate(step_ids[:2]):
            step_name = session["step_results"][i]["step_name"]
            print(f"\n  --- Verifying Step {i+1}: {step_name} ---")

            r = requests.post(f"{API}/tests/{test_id}/verify-step", json={
                "step_id": sid,
                "captured_image_base64": TINY_PNG,
                "notes": f"Live test step {i+1}",
            }, headers=auth_header("qc"), timeout=30)
            test(f"Submit step {i+1}", r.status_code == 200, f"got {r.status_code}")

            if r.status_code == 200:
                sr = r.json()["step_results"][i]
                test(f"Step {i+1} status is analyzing/done",
                     sr["status"] in ["analyzing", "pass", "fail", "warning"],
                     sr["status"])

                # Poll for AI completion
                print(f"  Polling step {i+1} for AI result...")
                final_status = sr["status"]
                for attempt in range(30):  # Max 60 seconds
                    if final_status != "analyzing":
                        break
                    time.sleep(2)
                    pr = requests.get(f"{API}/tests/{test_id}/step-status/{sid}",
                                      headers=auth_header("qc"), timeout=10)
                    if pr.status_code == 200:
                        final_status = pr.json()["status"]
                        if final_status != "analyzing":
                            print(f"  AI completed: status={final_status}")
                            ai = pr.json().get("ai_analysis") or pr.json().get("ai_result") or {}
                            print(f"  Confidence: {ai.get('confidence', 'N/A')}%")
                            print(f"  Summary: {ai.get('summary', ai.get('message', 'N/A'))[:120]}")

                test(f"Step {i+1} AI completed (not stuck analyzing)",
                     final_status != "analyzing", f"still {final_status}")
                test(f"Step {i+1} final status valid",
                     final_status in ["pass", "fail", "warning"],
                     final_status)

        # Get updated session
        print()
        r = requests.get(f"{API}/tests/{test_id}", headers=auth_header("qc"))
        test("Get test session", r.status_code == 200, f"got {r.status_code}")

        # Complete the test
        r = requests.post(f"{API}/tests/{test_id}/complete", headers=auth_header("qc"))
        test("Complete test session", r.status_code == 200, f"got {r.status_code}")
        if r.status_code == 200:
            test("Final status is passed/failed",
                 r.json()["status"] in ["passed", "failed"], r.json()["status"])

    # List test sessions
    r = requests.get(f"{API}/tests", headers=auth_header("qc"))
    test("List test sessions (QC)", r.status_code == 200, f"got {r.status_code}")

    # Admin sees all tests
    r = requests.get(f"{API}/tests", headers=auth_header("admin"))
    test("List test sessions (admin)", r.status_code == 200, f"got {r.status_code}")

else:
    test("Products/steps available for verification test", False, "No products or steps found")

# ============================================================
#  12. STEP STATUS POLLING ENDPOINT
# ============================================================
section("12. STEP STATUS POLLING")

r = requests.get(f"{API}/tests/fake-id/step-status/fake-step", headers=auth_header("qc"))
test("Poll nonexistent test returns 404", r.status_code == 404, f"got {r.status_code}")

# ============================================================
#  13. ANALYTICS
# ============================================================
section("13. ANALYTICS")

r = requests.get(f"{API}/analytics", headers=auth_header("admin"))
test("Get analytics", r.status_code == 200, f"got {r.status_code}")
if r.status_code == 200:
    a = r.json()
    test("Analytics has total_tests", "total_tests" in a, list(a.keys())[:5])
    test("Analytics has pass_rate", "pass_rate" in a, list(a.keys())[:5])
    print(f"  Stats: total={a.get('total_tests')}, pass_rate={a.get('pass_rate')}%")

r = requests.get(f"{API}/analytics")
test("Analytics without auth returns 401", r.status_code == 401, f"got {r.status_code}")

# ============================================================
#  14. PDF REPORTS
# ============================================================
section("14. PDF REPORTS")

if test_id:
    r = requests.get(f"{API}/tests/{test_id}/report/pdf?include_images=false",
                     headers=auth_header("qc"), timeout=30)
    test("Generate PDF report", r.status_code == 200, f"got {r.status_code}")
    if r.status_code == 200:
        test("PDF content-type", "pdf" in r.headers.get("content-type", ""),
             r.headers.get("content-type"))
        test("PDF starts with %PDF", r.content[:4] == b"%PDF", r.content[:10])
        test("PDF has reasonable size", len(r.content) > 500, f"{len(r.content)} bytes")
        print(f"  PDF size: {len(r.content):,} bytes")

r = requests.get(f"{API}/tests/nonexistent/report/pdf", headers=auth_header("admin"))
test("PDF for nonexistent test returns 404", r.status_code == 404, f"got {r.status_code}")

# ============================================================
#  15. COMPARISON REPORTS
# ============================================================
section("15. COMPARISON REPORTS")

# Get some test IDs for comparison
r = requests.get(f"{API}/tests", headers=auth_header("admin"))
all_tests = r.json() if r.status_code == 200 else []

if len(all_tests) >= 2:
    cmp_ids = [t["id"] for t in all_tests[:2]]
    r = requests.post(f"{API}/tests/compare", json={"test_ids": cmp_ids},
                      headers=auth_header("admin"), timeout=30)
    test("Compare 2 tests", r.status_code == 200, f"got {r.status_code}")
    if r.status_code == 200:
        test("Comparison has step_comparison", "step_comparison" in r.json(), list(r.json().keys()))
else:
    test("Compare tests (need >=2)", False, f"only {len(all_tests)} tests found")

r = requests.post(f"{API}/tests/compare", json={"test_ids": ["one"]},
                   headers=auth_header("admin"))
test("Compare <2 tests returns 400", r.status_code == 400, f"got {r.status_code}")

# ============================================================
#  16. OPERATION LOGS (SUPERADMIN)
# ============================================================
section("16. OPERATION LOGS (SUPERADMIN)")

r = requests.get(f"{API}/operation-logs", headers=auth_header("superadmin"))
test("Get operation logs", r.status_code == 200, f"got {r.status_code}")

r = requests.get(f"{API}/operation-logs/stats", headers=auth_header("superadmin"))
test("Get operation stats", r.status_code == 200, f"got {r.status_code}")

r = requests.get(f"{API}/operation-logs", headers=auth_header("qc"))
test("QC cannot access logs (403)", r.status_code == 403, f"got {r.status_code}")

# ============================================================
#  17. STEP TESTING LOGS (SUPERADMIN)
# ============================================================
section("17. STEP TESTING LOGS")

r = requests.get(f"{API}/step-testing-logs", headers=auth_header("superadmin"))
test("Get step testing logs", r.status_code == 200, f"got {r.status_code}")

r = requests.get(f"{API}/step-testing-logs", headers=auth_header("admin"))
test("Admin cannot access step logs (403)", r.status_code == 403, f"got {r.status_code}")

# ============================================================
#  18. REFERENCE IMAGES
# ============================================================
section("18. REFERENCE IMAGES")

if all_steps:
    sid = all_steps[0]["id"]
    r = requests.get(f"{API}/steps/{sid}/reference-images", headers=auth_header("admin"))
    test("Get reference images for step", r.status_code == 200, f"got {r.status_code}")

# ============================================================
#  19. USER MANAGEMENT
# ============================================================
section("19. USER MANAGEMENT")

r = requests.get(f"{API}/users", headers=auth_header("superadmin"))
test("Superadmin list users", r.status_code == 200, f"got {r.status_code}")
if r.status_code == 200:
    users = r.json()
    print(f"  Total users: {len(users)}")
    for u in users[:5]:
        print(f"    {u.get('name')} ({u.get('email')}) - {u.get('role')}")

# ============================================================
#  20. DATE FILTERED TESTS
# ============================================================
section("20. DATE FILTERED TESTS")

r = requests.get(f"{API}/tests?date_filter=today", headers=auth_header("admin"))
test("Filter tests by today", r.status_code == 200, f"got {r.status_code}")
if r.status_code == 200:
    print(f"  Tests today: {len(r.json())}")

r = requests.get(f"{API}/tests?status=in_progress", headers=auth_header("admin"))
test("Filter tests by status", r.status_code == 200, f"got {r.status_code}")

# ============================================================
#  21. UNAUTHENTICATED ACCESS DENIED
# ============================================================
section("21. UNAUTHENTICATED ACCESS DENIED")

for endpoint in ["/users", "/products", "/steps", "/tests", "/analytics", "/auth/me"]:
    r = requests.get(f"{API}{endpoint}")
    test(f"GET {endpoint} without auth → 401", r.status_code == 401, f"got {r.status_code}")

# ============================================================
#  22. LOGOUT
# ============================================================
section("22. LOGOUT")

r = requests.post(f"{API}/auth/logout")
test("Logout returns 200", r.status_code == 200, f"got {r.status_code}")

# ============================================================
#  SUMMARY
# ============================================================
print(f"\n{'='*60}")
print(f"  TEST RESULTS SUMMARY")
print(f"{'='*60}")
print(f"  Passed: {passed}")
print(f"  Failed: {failed}")
print(f"  Total:  {passed + failed}")
print(f"  Rate:   {passed/(passed+failed)*100:.1f}%")

if errors:
    print(f"\n  FAILURES:")
    for e in errors:
        print(f"    - {e}")

print(f"\n{'='*60}")
sys.exit(0 if failed == 0 else 1)
