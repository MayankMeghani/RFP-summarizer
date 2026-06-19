from fastapi import FastAPI, APIRouter, HTTPException, Depends, UploadFile, File, Form, Body, Request, Response, BackgroundTasks
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field, EmailStr
from typing import List, Optional, Dict, Any
import uuid
import re
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
import jwt
import bcrypt
import base64
import requests

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# MongoDB connection
mongo_url = os.environ.get('MONGO_URL')
client = AsyncIOMotorClient(mongo_url)
# Always prefer the database embedded in MONGO_URL (the one we're authorized for)
try:
    db = client.get_default_database()
    logging.info(f"[DB] Using database from MONGO_URL: '{db.name}'")
except Exception:
    _fallback = os.environ.get('DB_NAME', 'test_database')
    db = client[_fallback]
    logging.info(f"[DB] No database in MONGO_URL, using DB_NAME: '{_fallback}'")

# JWT Config
JWT_SECRET = os.environ.get('JWT_SECRET_KEY', '')
if not JWT_SECRET:
    JWT_SECRET = 'dev-only-secret-change-in-production'
    logging.warning("[SECURITY] JWT_SECRET_KEY not set! Using insecure default. Set JWT_SECRET_KEY env var in production.")
JWT_ALGORITHM = "HS256"
JWT_EXPIRATION_HOURS = 24

# Gemini model — configurable via env var
GEMINI_MODEL = os.environ.get('GEMINI_MODEL', 'gemini-flash-latest')

# S3-compatible storage (DigitalOcean Spaces)
S3_ENDPOINT = os.environ.get('S3_ENDPOINT', 'https://sgp1.digitaloceanspaces.com')
S3_BUCKET = os.environ.get('S3_BUCKET', 'verify-pro')
S3_ACCESS_KEY = os.environ.get('S3_ACCESS_KEY', '')
S3_SECRET_KEY = os.environ.get('S3_SECRET_KEY', '')
S3_CDN_URL = os.environ.get('S3_CDN_URL', f'https://{S3_BUCKET}.sgp1.digitaloceanspaces.com')
_s3_client = None

def _get_s3():
    global _s3_client
    if _s3_client:
        return _s3_client
    if not S3_ACCESS_KEY or not S3_SECRET_KEY:
        return None
    import boto3
    _s3_client = boto3.client('s3',
        endpoint_url=S3_ENDPOINT,
        aws_access_key_id=S3_ACCESS_KEY,
        aws_secret_access_key=S3_SECRET_KEY,
        region_name='sgp1'
    )
    return _s3_client

def upload_to_s3(image_bytes: bytes, key: str, content_type: str = "image/jpeg") -> str:
    """Upload image to S3. Returns CDN URL or None on failure."""
    s3 = _get_s3()
    if not s3:
        return None
    try:
        s3.put_object(Bucket=S3_BUCKET, Key=key, Body=image_bytes,
                      ContentType=content_type, ACL='public-read')
        return f"{S3_CDN_URL}/{key}"
    except Exception as e:
        logging.warning(f"S3 upload failed: {e}")
        return None

def upload_base64_to_s3(base64_str: str, key: str) -> str:
    """Decode base64 and upload to S3. Returns CDN URL or None."""
    try:
        image_bytes = base64.b64decode(base64_str)
        return upload_to_s3(image_bytes, key)
    except Exception as e:
        logging.warning(f"S3 base64 upload failed: {e}")
        return None

def s3_enabled() -> bool:
    """True when S3 credentials are configured."""
    return bool(S3_ACCESS_KEY and S3_SECRET_KEY)

# Create the main app
app = FastAPI(title="Product Verification System")

@app.on_event("startup")
async def verify_db_access():
    """Auto-detect the correct authorized database."""
    global db
    # First try the configured DB
    try:
        await db.command({"count": "users", "query": {}})
        logger.info(f"[DB] Database '{db.name}' is accessible")
        return
    except Exception:
        logger.warning(f"[DB] Configured database '{db.name}' not authorized, auto-detecting...")

    # List available databases and pick the best one
    try:
        result = await client.admin.command("listDatabases", nameOnly=True)
        available = [d["name"] for d in result.get("databases", [])
                     if d["name"] not in ("admin", "config", "local")]
        logger.info(f"[DB] Available databases: {available}")
        if available:
            db = client[available[0]]
            logger.info(f"[DB] Switched to '{available[0]}'")
    except Exception as e:
        logger.error(f"[DB] Could not list databases: {e}")

    # Pre-warm Gemini connection
    try:
        api_key = os.environ.get('GEMINI_API_KEY', '').strip()
        if api_key and len(api_key) > 50:
            from google import genai as google_genai
            _client = google_genai.Client(api_key=api_key)
            _client.models.generate_content(model=GEMINI_MODEL, contents="hi")
            logger.info(f"[STARTUP] Gemini pre-warmed with model={GEMINI_MODEL}")
    except Exception as e:
        logger.warning(f"[STARTUP] Gemini pre-warm failed (non-critical): {e}")



# Create a router with the /api prefix
api_router = APIRouter(prefix="/api")

# Security
security = HTTPBearer(auto_error=False)

COOKIE_NAME = "access_token"
COOKIE_MAX_AGE = JWT_EXPIRATION_HOURS * 3600

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Startup diagnostic: verify critical env vars
_gemini_key = os.environ.get('GEMINI_API_KEY', '').strip()
if _gemini_key and len(_gemini_key) > 50 :
    logger.info(f"[STARTUP] GEMINI_API_KEY loaded: {_gemini_key[:8]}...{_gemini_key[-4:]} (len={len(_gemini_key)})")
elif _gemini_key:
    logger.error(f"[STARTUP] GEMINI_API_KEY appears INVALID (len={len(_gemini_key)}, starts='{_gemini_key[:8]}'). Looks like a placeholder — set a real key!")
else:
    logger.error("[STARTUP] GEMINI_API_KEY is NOT configured!")

# ==================== MODELS ====================

class UserCreate(BaseModel):
    email: EmailStr
    password: str
    name: str
    role: str = "quality_engineer"  # superadmin, admin, quality_engineer

class UserLogin(BaseModel):
    email: EmailStr
    password: str

class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    role: str
    created_at: str

# ==================== OPERATION LOG MODEL ====================

class OperationLog(BaseModel):
    id: str
    timestamp: str
    user_id: str
    user_email: str
    user_role: str
    operation_type: str  # API_CALL, AI_ANALYSIS, DB_OPERATION, AUTH
    function_name: str
    method: str  # GET, POST, PUT, DELETE
    endpoint: str
    request_data: Optional[Dict[str, Any]] = None
    ai_prompt: Optional[str] = None
    ai_model: Optional[str] = None
    response_summary: Optional[str] = None
    status: str  # SUCCESS, FAILURE, ERROR
    error_message: Optional[str] = None
    execution_time_ms: float
    metadata: Optional[Dict[str, Any]] = None

# ==================== CV TASK TEMPLATES ====================

CV_TASK_TEMPLATES = {
    "classification": {
        "name": "Classification",
        "description": "Categorizes the image into predefined classes (e.g., sensor count: 1, 2, or 3)",
        "use_case": "Verify product configuration matches selection",
        "ai_prompt_template": "Analyze this image and classify the {target}. Expected classes: {classes}. Return the detected class and confidence score.",
        "example": "Classify sensor count in the image. Expected: 1-sensor, 2-sensor, 3-sensor"
    },
    "object_detection": {
        "name": "Object Detection",
        "description": "Locates and identifies specific objects within the image",
        "use_case": "Find and verify presence of components like power modules, grounding wires",
        "ai_prompt_template": "Detect and locate {target} in this image. Return bounding box coordinates and confidence for each detection.",
        "example": "Detect power module type (24W DC or 230W AC) in the image"
    },
    "anomaly_detection": {
        "name": "Anomaly Detection",
        "description": "Identifies defects, scratches, dents, or irregularities",
        "use_case": "Quality inspection for physical damage on chassis or components",
        "ai_prompt_template": "Inspect this image for anomalies: {anomaly_types}. Return locations and severity of any defects found.",
        "example": "Detect scratches, dents, or casting defects on the analyzer body"
    },
    "pattern_matching": {
        "name": "Pattern Matching",
        "description": "Compares image against reference pattern for correct orientation/alignment",
        "use_case": "Verify flow direction arrows, label orientations",
        "ai_prompt_template": "Match the pattern in this image against the reference. Verify {pattern_element} is correctly oriented.",
        "example": "Verify flow meter arrow points in correct direction"
    },
    "instance_counting": {
        "name": "Instance Counting",
        "description": "Counts the number of specific objects in the image",
        "use_case": "Count cables, sensors, connectors",
        "ai_prompt_template": "Count the number of {target} visible in this image. Return the count and locations.",
        "example": "Count the number of cables entering the glands"
    },
    "color_segmentation": {
        "name": "Color Segmentation",
        "description": "Identifies and segments regions by color",
        "use_case": "Verify wire colors are in correct terminal positions",
        "ai_prompt_template": "Segment this image by color and identify {color_targets}. Verify each is in the correct position.",
        "example": "Identify Red (VCC), Black (GND), Green (Signal) wires and verify positions"
    },
    "keypoint_detection": {
        "name": "Keypoint Detection",
        "description": "Detects specific points of interest (terminals, connections)",
        "use_case": "Verify wire seating, terminal connections",
        "ai_prompt_template": "Detect keypoints for {target} in this image. Check {criteria} at each keypoint.",
        "example": "Detect terminal insertion points, verify no exposed copper"
    },
    "geometric_analysis": {
        "name": "Geometric Analysis",
        "description": "Measures angles, distances, compressions",
        "use_case": "Verify gland tightness, seal compression",
        "ai_prompt_template": "Analyze geometric properties: {measurements}. Compare against specification: {specs}.",
        "example": "Measure gland compression for IP65/67 waterproof rating"
    },
    "luminance_analysis": {
        "name": "Luminance Analysis",
        "description": "Detects light emission, backlight status",
        "use_case": "Verify LCD power-on, LED indicators",
        "ai_prompt_template": "Analyze luminance in this image. Detect if {light_source} is ON/OFF. Return brightness level.",
        "example": "Verify LCD backlight is illuminated"
    },
    "ocr": {
        "name": "OCR (Optical Character Recognition)",
        "description": "Reads text, numbers, and alphanumeric values from displays/labels",
        "use_case": "Read sensor values, firmware versions, QC labels",
        "ai_prompt_template": "Read the text/numbers displayed on {target}. Extract: {fields}. Verify against expected range: {range}.",
        "example": "Read chlorine value from LCD (expected: 0-5 ppm)"
    },
    "temporal_analysis": {
        "name": "Temporal Analysis",
        "description": "Detects motion, blinking, or state changes over time",
        "use_case": "Verify flow meter LED blinking, moving indicators",
        "ai_prompt_template": "Analyze temporal changes in {target}. Detect {motion_type}. Report frequency/status.",
        "example": "Detect if flow meter LED is blinking to confirm mechanical activity"
    },
    "api_call": {
        "name": "API Call / Data Verification",
        "description": "Verifies data sync between device and server",
        "use_case": "Confirm device is transmitting data correctly",
        "ai_prompt_template": "This step requires API verification. Check if device {device_id} is sending data to server.",
        "example": "Ping server to verify device data synchronization"
    }
}

# ==================== STEP REFERENCE IMAGES MODEL ====================

class StepReferenceImage(BaseModel):
    id: str
    step_id: str
    image_base64: str
    label: str  # e.g., "correct_1", "correct_2", "incorrect_example"
    description: str
    is_positive_example: bool = True  # True for correct examples, False for incorrect
    created_at: str
    created_by: str

# ==================== PRODUCT TYPE MODELS ====================

class TestInputField(BaseModel):
    key: str            # machine key used in custom_values dict
    label: str          # display label shown to QC engineer
    type: str = "text"  # "text", "number", or "select"
    required: bool = True
    placeholder: Optional[str] = None
    options: Optional[List[str]] = None  # predefined choices for "select" type


class QCReportRow(BaseModel):
    id: str
    label: str
    observationType: str                    # "symbol" | "text"
    required: bool = False
    source: str                             # "step_result" | "session_field" | "static"
    # source == "step_result"
    separator: str = ", "                   # joins multiple step values when multiple steps map here
    # source == "session_field"
    session_field: Optional[str] = None    # key in session.custom_values (or top-level session field)
    value_map: Optional[Dict[str, str]] = None  # e.g. {"1": "Single", "2": "Dual"}
    # source == "static"
    static_value: Optional[str] = None


class QCReportSection(BaseModel):
    key: str
    title: str
    rows: List[QCReportRow]


class QCReportTemplate(BaseModel):
    title: str
    sections: List[QCReportSection]


class StepQCMapping(BaseModel):
    section_key: str                       # matches QCReportSection.key
    row_id: str                            # matches QCReportRow.id
    extraction_key: Optional[str] = None  # for text rows: key to read from ai_analysis.detected_values


class ProductTypeCreate(BaseModel):
    name: str
    code: str  # e.g., water_analyzer, gas_analyzer
    description: str
    icon: str = "droplets"  # Icon name for UI
    status: str = "draft"   # "draft" | "active"
    default_sensor_options: Optional[List[int]] = None
    default_power_options: Optional[List[str]] = None
    default_test_input_fields: Optional[List[TestInputField]] = None
    default_phases: List[str] = ["phase_1", "phase_2", "phase_3"]
    report_template: Optional[Dict[str, Any]] = None


class ProductTypeResponse(BaseModel):
    id: str
    name: str
    code: str
    description: str
    icon: str
    status: str = "draft"
    default_sensor_options: Optional[List[int]] = None
    default_power_options: Optional[List[str]] = None
    default_test_input_fields: Optional[List[Dict[str, Any]]] = None
    default_phases: List[str]
    report_template: Optional[Dict[str, Any]] = None
    created_at: str
    created_by: str

class ProductCreate(BaseModel):
    name: str
    description: str
    product_type_id: str  # Reference to ProductType
    product_type: str = ""  # Will be populated from ProductType
    sensor_options: Optional[List[int]] = None
    power_options: Optional[List[str]] = None
    test_input_fields: Optional[List[Dict[str, Any]]] = None
    tolerance_config: Optional[Dict[str, Any]] = None
    qc_session_mappings: Optional[Dict[str, str]] = None  # row_id → session field key

class ProductResponse(BaseModel):
    id: str
    name: str
    description: str
    product_type_id: str
    product_type: str
    product_type_name: Optional[str] = None
    product_type_icon: Optional[str] = "droplets"
    sensor_options: Optional[List[int]] = None
    power_options: Optional[List[str]] = None
    test_input_fields: Optional[List[Dict[str, Any]]] = None
    tolerance_config: Optional[Dict[str, Any]] = None
    qc_session_mappings: Optional[Dict[str, str]] = None
    created_at: Optional[str] = None
    created_by: Optional[str] = None

class VerificationStepCreate(BaseModel):
    product_id: str
    step_number: int
    name: str
    description: str
    phase: str  # phase_1, phase_2, phase_3 (legacy support)
    phase_id: Optional[str] = None  # Reference to Phase collection
    cv_task: str
    reference_image_base64: Optional[str] = None
    expected_values: Optional[Dict[str, Any]] = None
    pass_criteria: Optional[str] = None
    mandatory: bool = False  # If True, this step MUST pass for the test to complete

    report_mapping: Optional[Dict[str, Any]] = None  # legacy — use qc_mappings for new products
    qc_mapping: Optional[StepQCMapping] = None       # legacy single mapping — use qc_mappings
    qc_mappings: Optional[List[StepQCMapping]] = None  # maps this step to multiple QC report rows
    conditional_expected_values: Optional[List[Dict[str, Any]]] = None


class VerificationStepResponse(BaseModel):
    id: str
    product_id: str
    step_number: int
    name: str
    description: str
    phase: str
    phase_id: Optional[str] = None
    phase_name: Optional[str] = None
    phase_color: Optional[str] = None
    cv_task: str
    reference_image_base64: Optional[str] = None
    reference_image_url: Optional[str] = None
    expected_values: Optional[Dict[str, Any]] = None
    pass_criteria: Optional[str] = None
    mandatory: bool = False
    report_mapping: Optional[Dict[str, Any]] = None  # legacy
    qc_mapping: Optional[Dict[str, Any]] = None       # legacy single mapping
    qc_mappings: Optional[List[Dict[str, Any]]] = None  # maps to multiple QC report rows
    conditional_expected_values: Optional[List[Dict[str, Any]]] = None
    created_at: str

class ParameterCreate(BaseModel):
    name: str
    unit: str
    min_value: float
    max_value: float
    description: Optional[str] = None

class ParameterResponse(BaseModel):
    id: str
    name: str
    unit: str
    min_value: float
    max_value: float
    description: Optional[str] = None
    created_at: str

class TestSessionCreate(BaseModel):
    product_id: str
    sensor_count: Optional[int] = None
    power_supply: Optional[str] = None
    serial_number: Optional[str] = None
    custom_values: Optional[Dict[str, Any]] = None

MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024  # 5MB

class StepResultCreate(BaseModel):
    step_id: str
    captured_image_base64: str
    notes: Optional[str] = None

class ManualOverride(BaseModel):
    step_id: str
    action: str  # "accept" or "reject"
    comments: str

class StepSkip(BaseModel):
    step_id: str
    reason: str

class OCRCorrection(BaseModel):
    step_id: str
    corrected_text: str
    notes: Optional[str] = None

class StepResultResponse(BaseModel):
    step_id: str
    step_number: int
    step_name: str
    status: str  # pending, pass, fail, warning
    captured_image_base64: Optional[str] = None
    ai_analysis: Optional[Dict[str, Any]] = None
    ocr_text: Optional[str] = None  # Text read from the label for OCR steps (shown + stored)
    ocr_corrected: Optional[bool] = None  # True if a human corrected the OCR reading
    notes: Optional[str] = None
    verified_at: Optional[str] = None

class TestSessionResponse(BaseModel):
    id: str
    product_id: str
    product_name: str
    sensor_count: Optional[int] = None
    power_supply: Optional[str] = None
    serial_number: Optional[str] = None
    custom_values: Optional[Dict[str, Any]] = None
    status: str  # in_progress, passed, failed
    current_step: int
    total_steps: int
    step_results: List[StepResultResponse]
    started_at: str
    completed_at: Optional[str] = None
    tester_id: str
    tester_name: str

class AnalyticsResponse(BaseModel):
    total_tests: int
    passed_tests: int
    failed_tests: int
    pass_rate: float
    tests_by_date: List[Dict[str, Any]]
    tests_by_product: List[Dict[str, Any]]
    failure_by_step: List[Dict[str, Any]]

# ==================== PHASE MODELS ====================

class PhaseCreate(BaseModel):
    name: str
    code: str  # e.g., configuration, wiring, functional
    description: str
    color: str = "#3b82f6"  # Hex color for UI
    icon: str = "settings"  # Icon name
    order: int = 1  # Display order

class PhaseResponse(BaseModel):
    id: str
    name: str
    code: str
    description: str
    color: str
    icon: str
    order: int
    created_at: str
    created_by: str

# ==================== COMPRESSION SETTINGS MODEL ====================

class CompressionSettings(BaseModel):
    max_width: int = 1920
    max_height: int = 1080
    quality: float = 0.85
    max_size_kb: int = 500

# ==================== DIGITAL SIGNATURE MODEL ====================

class DigitalSignature(BaseModel):
    signer_name: str
    signer_role: str
    signature_data: Optional[str] = None  # Base64 signature image
    timestamp: str
    certificate_id: str

# ==================== COMPARISON REPORT MODELS ====================

class ComparisonReportRequest(BaseModel):
    test_ids: List[str]

# ==================== CUSTOM QC REPORT MODELS ====================

class CustomQCReportData(BaseModel):
    general_details: Dict[str, Any] = {}
    mechanical: List[Dict[str, Any]] = []
    electrical: List[Dict[str, Any]] = []
    technical: List[Dict[str, Any]] = []
    packing: List[Dict[str, Any]] = []

class CustomQCReportSave(BaseModel):
    general_details: Dict[str, Any] = {}
    mechanical: List[Dict[str, Any]] = []
    electrical: List[Dict[str, Any]] = []
    technical: List[Dict[str, Any]] = []
    packing: List[Dict[str, Any]] = []
    # Template-driven format: unified sections dict + metadata
    sections: Optional[Dict[str, List[Dict[str, Any]]]] = None
    report_title: Optional[str] = None
    report_template: Optional[Dict[str, Any]] = None

# ==================== AUTH HELPERS ====================

# Role hierarchy: superadmin > admin > quality_engineer
ROLE_HIERARCHY = {
    "superadmin": 3,
    "admin": 2,
    "quality_engineer": 1
}

def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode(), hashed.encode())

def create_token(user_id: str, email: str, role: str) -> str:
    payload = {
        "user_id": user_id,
        "email": email,
        "role": role,
        "exp": datetime.now(timezone.utc) + timedelta(hours=JWT_EXPIRATION_HOURS)
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

# ==================== OPERATION LOGGING ====================

@dataclass
class OperationLogConfig:
    user: dict
    operation_type: str
    function_name: str
    method: str
    endpoint: str
    request_data: dict = None
    ai_prompt: str = None
    ai_model: str = None
    response_summary: str = None
    status: str = "SUCCESS"
    error_message: str = None
    execution_time_ms: float = 0
    metadata: dict = None


async def log_operation(
    user: dict,
    operation_type: str,
    function_name: str,
    method: str,
    endpoint: str,
    request_data: dict = None,
    ai_prompt: str = None,
    ai_model: str = None,
    response_summary: str = None,
    status: str = "SUCCESS",
    error_message: str = None,
    execution_time_ms: float = 0,
    metadata: dict = None
):
    """Log operation for superadmin monitoring"""
    log_entry = {
        "id": str(uuid.uuid4()),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "user_id": user.get("id", "anonymous"),
        "user_email": user.get("email", "anonymous"),
        "user_role": user.get("role", "unknown"),
        "operation_type": operation_type,
        "function_name": function_name,
        "method": method,
        "endpoint": endpoint,
        "request_data": request_data,
        "ai_prompt": ai_prompt,
        "ai_model": ai_model,
        "response_summary": response_summary,
        "status": status,
        "error_message": error_message,
        "execution_time_ms": execution_time_ms,
        "metadata": metadata
    }
    try:
        await db.operation_logs.insert_one(log_entry)
    except Exception as e:
        logging.warning(f"Failed to write operation log: {e}")
    return log_entry["id"]

async def get_current_user(request: Request, credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = None
    # 1. Try Bearer header (skip if token is empty, "null", or "undefined")
    if credentials and credentials.credentials and credentials.credentials not in ("null", "undefined", ""):
        token = credentials.credentials
    # 2. Fallback to httpOnly cookie
    if not token:
        token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        user = await db.users.find_one({"id": payload["user_id"]}, {"_id": 0})
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        return user
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")

async def require_admin(user: dict = Depends(get_current_user)):
    """Requires admin or superadmin role"""
    if user["role"] not in ["admin", "superadmin"]:
        raise HTTPException(status_code=403, detail="Admin access required")
    return user

async def require_superadmin(user: dict = Depends(get_current_user)):
    """Requires superadmin role only"""
    if user["role"] != "superadmin":
        raise HTTPException(status_code=403, detail="Super Admin access required")
    return user

# ==================== AI ANALYSIS ====================

# Task-specific analysis instructions
_TASK_INSTRUCTIONS = {
    "Classification": "Classify this image into the correct category. Look for distinguishing features.",
    "Object Detection": "Detect and locate specific objects. Report their positions and states.",
    "Anomaly Detection": "Scan for defects, scratches, dents, or irregularities. Compare against normal standards.",
    "Pattern Matching": "Compare patterns, orientations, and alignments against reference standards.",
    "Instance Counting": "Count all instances of the specified objects. Verify the count matches requirements.",
    "Color Segmentation": "Identify and verify color regions. Check colors match specifications.",
    "Keypoint Detection": "Locate specific keypoints (terminals, connections). Verify proper seating/alignment.",
    "Geometric Analysis": "Measure dimensions, angles, compression. Compare against tolerances.",
    "Luminance Analysis": "Analyze light emission, brightness levels, LED/LCD status.",
    "OCR": "Extract and verify all text. Check format, characters, and readability.",
    "Temporal Analysis": "Analyze sequence or state changes. Verify timing and progression.",
    "API Call": "Verify data matches specifications. Check values against requirements."
}

def _build_system_msg(product_type_name: str = "Industrial") -> str:
    return f"""You are an expert industrial quality control AI analyzer for {product_type_name} products.
Your analysis must be precise, thorough, and based on clear visual evidence.

CRITICAL RULES:
1. IMAGE ORIENTATION: Accept images in ANY orientation (portrait, landscape, rotated). Do NOT fail an image just because it is rotated differently from the reference. Focus on CONTENT, not rotation.
2. DUST vs DEFECTS: Normal dust particles, minor fingerprints, or surface smudges that can be wiped clean are NOT defects. Only flag PERMANENT damage: scratches, cracks, chips, dents, paint peeling, structural issues.
3. SINGLE CHANNEL UNITS: When description mentions "configured channels only" or "single channel", do NOT require readings for all sensors. If only chlorine is present, accept chlorine-only readings.
4. NUMERIC THRESHOLDS: If pass criteria specify a numeric threshold (e.g., "above 20"), READ the value and enforce it strictly.
5. NEGATIVE EXAMPLES ARE CRITICAL: If ANY negative reference image is provided, you MUST carefully check if the test image shows the SAME defect or problem shown in the negative example. If the test image resembles a negative example, you MUST FAIL it. Do not ignore negative examples.
6. ASSEMBLY CONTEXT: When verifying components (sensors, connectors, modules), check that they are INSTALLED IN THEIR CORRECT POSITION in the equipment — not just visible in the photo. A sensor held in hand or lying on a table is NOT installed. It must be mounted/inserted in its housing/flow cell/port.
7. DATE/TIME ON DISPLAYS: When reading date and time from LCD displays, verify the FORMAT is correct and the date is RECENT (within last 7 days of today). Do NOT compare the exact date against reference images — reference images were taken on a different day. Only fail if the date format is wrong or the date is clearly incorrect (year wrong, month wrong, etc).
8. TEXT/NUMBER READING (OCR): When reading serial numbers, model numbers, or values from displays, report WHAT you read. Do not fail just because the number differs from a reference image — serial numbers are unique per unit.
9. LOOSE CONNECTIONS: Look carefully for disconnected pipes/tubes, loose fittings, unfastened screws, and hanging cables. A pipe that is not pushed into its fitting or a screw that is visibly not tightened should FAIL. Do not assume everything is connected just because components are present — verify connections are TIGHT and SECURE.
10. DETAIL INSPECTION: Zoom into the image mentally. Check small details: are all fittings pushed in fully? Are screws flush? Are cable ties intact? A component can be present but incorrectly installed.

ANALYSIS GUIDELINES:
1. Examine every detail of the image systematically
2. Compare against reference images when provided
3. Look for specific features mentioned in pass criteria
4. Report any anomalies, defects, or deviations
5. Provide confidence based on image clarity and match certainty

CONFIDENCE SCORING:
- 95-100%: Clear match/mismatch with high certainty, excellent image quality
- 80-94%: Good match with minor uncertainties, good image quality
- 60-79%: Partial match, some features unclear, moderate confidence
- Below 60%: Poor image quality or ambiguous results, needs human review

Always respond with JSON format containing: status (pass/fail/warning), confidence (0-100),
detected_values (any readings found), issues (list of problems), and summary (brief description).

When reference images are provided:
- POSITIVE examples show CORRECT states - test image should match the OVERALL STATE (layout, assembly, condition) not exact pixel values
- NEGATIVE examples show DEFECTS - if test image shows ANY similarity to a negative example, FAIL immediately
- Compare specific features: assembly state, component placement, connections, conditions
- Do NOT compare exact serial numbers, dates, or readings between test and reference — those are unique per unit"""


def _build_analysis_prompt(step_info: dict, expected_values: dict = None, reference_images: list = None, product_type_name: str = "Industrial") -> tuple[str, int, int, int]:
    """Build the Gemini analysis prompt. Returns (prompt, ref_count, positive_count, negative_count)."""
    cv_task = step_info.get('cv_task', 'General inspection')

    prompt = f"""{_build_system_msg(product_type_name)}

VERIFICATION STEP: {step_info.get('name', 'Unknown')}

CV TASK TYPE: {cv_task}
TASK INSTRUCTION: {_TASK_INSTRUCTIONS.get(cv_task, 'Perform thorough visual inspection')}

DESCRIPTION: {step_info.get('description', 'Standard inspection')}
PASS CRITERIA: {step_info.get('pass_criteria', 'Visual inspection pass')}
"""
    if expected_values:
        prompt += f"\nEXPECTED VALUES: {expected_values}"

    if step_info.get("_serial_number"):
        prompt += f"\n\nUNIT SERIAL NUMBER: {step_info['_serial_number']}"
        prompt += (
            "\nIf this step involves reading a serial number, tag plate, or label from the image, "
            "verify that the value visible in the image matches this serial number. "
            "FAIL if the serial number is visible but does not match. "
            "PASS if it matches or if serial number is not the focus of this step."
        )

    if step_info.get("_channel_info"):
        prompt += f"\n\nCHANNEL CONFIGURATION: {step_info['_channel_info']}"

    if step_info.get("_power_info"):
        prompt += f"\nPOWER SUPPLY: {step_info['_power_info']}"

    if step_info.get("_custom_values"):
        prompt += "\n\nTEST-SPECIFIC VALUES (provided by QC engineer for this unit):"
        for k, v in step_info["_custom_values"].items():
            prompt += f"\n- {k}: {v}"

    if step_info.get("_tolerance_config"):
        tc = step_info["_tolerance_config"]
        prompt += "\n\nPRODUCT TOLERANCE CONFIGURATION:"
        if tc.get("defect_sensitivity"):
            prompt += f"\n- Defect Sensitivity: {tc['defect_sensitivity']} (strict=flag everything, normal=ignore dust/fingerprints, lenient=only major structural defects)"
        if tc.get("ocr_match_mode"):
            prompt += f"\n- OCR Match Mode: {tc['ocr_match_mode']} (exact=must match precisely, format_only=just verify format is correct and readable, presence=just verify text exists)"
        if tc.get("assembly_check"):
            prompt += f"\n- Assembly Verification: {tc['assembly_check']} (strict=component must be installed in correct position, visual=component must be visible in image)"
        if tc.get("calibration_tolerance_percent"):
            prompt += f"\n- Calibration Tolerance: ±{tc['calibration_tolerance_percent']}%"
        if tc.get("custom_rules"):
            prompt += f"\n- Custom Rules: {tc['custom_rules']}"

    ref_count = 0
    positive_count = 0
    negative_count = 0
    
    if reference_images:
        prompt += "\n\n========== REFERENCE IMAGES FOR COMPARISON =========="
        prompt += "\nIMPORTANT: The FIRST image below is the TEST IMAGE you must evaluate."
        prompt += "\nAll subsequent images are REFERENCE IMAGES for comparison.\n"
        for idx, ref_img in enumerate(reference_images):
            is_positive = ref_img.get("is_positive_example", True)
            if is_positive:
                positive_count += 1
                ref_type = f"POSITIVE EXAMPLE #{positive_count} (CORRECT standard — test image SHOULD look like this)"
            else:
                negative_count += 1
                ref_type = f"NEGATIVE EXAMPLE #{negative_count} (DEFECT — test image should NOT look like this)"

            prompt += f"\n--- Reference Image {idx + 1} ---"
            prompt += f"\nType: {ref_type}"
            prompt += f"\nLabel: {ref_img.get('label', 'Unknown')}"
            desc = ref_img.get('description', '')
            if desc and desc != f"Finetuning image {idx + 1} from bulk upload":
                prompt += f"\nDescription: {desc}"
            if ref_img.get("image_base64"):
                ref_count += 1

        prompt += "\n\n========== COMPARISON INSTRUCTIONS =========="
        prompt += f"\nTotal reference images provided: {ref_count} ({positive_count} positive, {negative_count} negative)"
        prompt += "\nCompare the test image against ALL reference images carefully:"
        prompt += "\n1. For each POSITIVE reference: Does the test image show the same correct state? Check alignment, connections, colors, component placement."
        prompt += "\n2. For each NEGATIVE reference: Does the test image show any of these defects? If it matches a negative example, it must FAIL."
        prompt += "\nPASS if: Test image matches positive examples AND does not match negative examples."
        prompt += "\nFAIL if: Test image matches any negative example OR clearly does not match positive examples."
        prompt += "\nWARNING if: Unclear match, poor image quality, or partial match."
    
    if ref_count > 0:
        prompt += """

========== REQUIRED OUTPUT FORMAT ==========
Provide analysis in JSON format:
{
    "status": "pass" or "fail" or "warning",
    "confidence": 0-100,
    "detected_values": {"key": "value"},
    "issues": ["list of any problems found"],
    "reference_comparison": {
        "matches_positive_examples": true/false,
        "matches_negative_examples": true/false,
        "similarity_score": 0-100,
        "positive_match_details": "what matches the positive examples and what differs",
        "negative_match_details": "whether any defects from negative examples were found",
        "comparison_notes": "detailed comparison notes"
    },
    "summary": "brief description of analysis result"
}"""
    else:
        prompt += """

========== REQUIRED OUTPUT FORMAT ==========
Provide analysis in JSON format:
{
    "status": "pass" or "fail" or "warning",
    "confidence": 0-100,
    "detected_values": {"key": "value"},
    "issues": ["list of any problems found"],
    "summary": "brief description of analysis result"
}"""
    return prompt, ref_count, positive_count, negative_count


def _auto_rotate_image(img):
    """Auto-rotate image based on EXIF orientation data."""
    try:
        from PIL import ExifTags
        exif = img.getexif()
        for tag, value in exif.items():
            if ExifTags.TAGS.get(tag) == "Orientation":
                if value == 3:
                    img = img.rotate(180, expand=True)
                elif value == 6:
                    img = img.rotate(270, expand=True)
                elif value == 8:
                    img = img.rotate(90, expand=True)
                break
    except Exception:
        pass
    return img


def _resize_for_ai(img, max_dim=1024):
    """Resize image for faster AI processing while keeping enough detail."""
    import PIL.Image as _PILImage
    w, h = img.size
    if w <= max_dim and h <= max_dim:
        return img
    if w > h:
        new_w = max_dim
        new_h = int(h * max_dim / w)
    else:
        new_h = max_dim
        new_w = int(w * max_dim / h)
    return img.resize((new_w, new_h), _PILImage.LANCZOS)


def _prepare_images(image_base64: str, reference_images: list = None) -> list:
    """Decode base64 images into PIL objects for Gemini. Auto-rotates and resizes for speed."""
    import PIL.Image
    from io import BytesIO

    images = []

    test_img_data = base64.b64decode(image_base64)
    test_img = PIL.Image.open(BytesIO(test_img_data))
    test_img = _auto_rotate_image(test_img)
    test_img = test_img.convert('RGB')
    test_img = _resize_for_ai(test_img, 800)
    test_img.load()
    images.append(test_img)
    logger.info(f"Test image decoded: size={test_img.size}, mode={test_img.mode}")

    if reference_images:
        max_refs = 5
        for idx, ref_img in enumerate(reference_images[:max_refs]):
            if ref_img.get("image_base64"):
                try:
                    ref_img_data = base64.b64decode(ref_img["image_base64"])
                    ref_pil = PIL.Image.open(BytesIO(ref_img_data))
                    ref_pil = _auto_rotate_image(ref_pil)
                    ref_pil = ref_pil.convert('RGB')
                    ref_pil = _resize_for_ai(ref_pil, 512)
                    ref_pil.load()
                    images.append(ref_pil)
                except Exception as ref_err:
                    logger.warning(f"Skipping broken reference image {idx}: {ref_err}")
    
    return images


def _parse_ai_response(response_text: str, num_reference_images: int) -> dict:
    """Parse Gemini's text response into a structured result dict."""
    import json
    try:
        cleaned = response_text
        if "```json" in cleaned:
            cleaned = cleaned.split("```json")[1].split("```")[0]
        elif "```" in cleaned:
            cleaned = cleaned.split("```")[1].split("```")[0]
        result = json.loads(cleaned)
        result["ai_model"] = GEMINI_MODEL
        result["reference_images_used"] = num_reference_images
        return result
    except json.JSONDecodeError:
        return {
            "status": "warning",
            "confidence": 50,
            "detected_values": {},
            "issues": ["Could not parse AI response"],
            "summary": response_text[:200] if response_text else "No response",
            "ai_model": GEMINI_MODEL,
            "reference_images_used": num_reference_images
        }


async def analyze_image_with_ai(image_base64: str, step_info: dict, expected_values: dict = None, reference_images: list = None, product_type_name: str = "Industrial") -> dict:
    """Use Gemini Vision to analyze verification images with reference image comparison."""
    import time as _time
    start_time = _time.time()
    step_name = step_info.get("name", "Unknown")

    try:
        api_key = os.environ.get('GEMINI_API_KEY', '').strip()
        if not api_key:
            logger.error("GEMINI_API_KEY not configured in environment")
            return {"status": "error", "message": "Gemini API key not configured", "confidence": 0}

        if len(api_key) < 30:
            logger.error(f"GEMINI_API_KEY is a placeholder or invalid (len={len(api_key)})")
            return {"status": "error", "message": "Invalid Gemini API key", "confidence": 0}

        prompt, _, _, _ = _build_analysis_prompt(step_info, expected_values, reference_images, product_type_name)
        images = _prepare_images(image_base64, reference_images)
        num_refs = len(reference_images) if reference_images else 0
        img_size_kb = len(image_base64) * 3 / 4 / 1024 if image_base64 else 0
        logger.info(f"[AI] Starting analysis for step '{step_name}' | model={GEMINI_MODEL} | image={img_size_kb:.0f}KB | refs={num_refs}")

        # Build content parts: prompt text + PIL images
        from io import BytesIO
        content_parts = [{"text": prompt}]
        for img in images:
            buf = BytesIO()
            img.save(buf, format="JPEG", quality=85)
            img_bytes = buf.getvalue()
            content_parts.append({
                "inline_data": {
                    "mime_type": "image/jpeg",
                    "data": base64.b64encode(img_bytes).decode()
                }
            })

        api_start = _time.time()
        response_text = None

        from google import genai as google_genai
        client = google_genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=[{"parts": content_parts}]
        )
        response_text = response.text.strip()

        api_elapsed = _time.time() - api_start
        result = _parse_ai_response(response_text, num_refs)

        total_elapsed = _time.time() - start_time
        logger.info(f"[AI] Completed step '{step_name}' | status={result.get('status')} | confidence={result.get('confidence')}% | api={api_elapsed:.1f}s | total={total_elapsed:.1f}s")

        if total_elapsed > 15:
            logger.warning(f"[AI][SLOW] Step '{step_name}' took {total_elapsed:.1f}s")

        return result
            
    except Exception as e:
        elapsed = _time.time() - start_time
        logger.error(f"[AI][ERROR] Step '{step_name}' failed after {elapsed:.1f}s: {str(e)}")
        return {
            "status": "error",
            "confidence": 0,
            "detected_values": {},
            "issues": [str(e)],
            "summary": "AI analysis failed",
            "ai_model": GEMINI_MODEL
        }

# ==================== HELP ASSISTANT (TEXT CHAT) ====================

HELP_ASSISTANT_SYSTEM_PROMPT = """You are the VerifyPro Axis Help Assistant — a friendly, concise in-app support agent for QC engineers and admins using AxisIndia's VerifyPro Axis quality-control platform.

ABOUT THE SYSTEM:
VerifyPro Axis is an AI-powered visual quality-control platform. QC engineers photograph each assembly step of a product (water analyzers, gas analyzers, etc.). Google Gemini Vision analyzes each photo against reference standards and returns PASS / FAIL / WARNING with a confidence score. Every result is stored with the photo, AI reasoning, and a full audit trail.

ROLES: Super Admin (full access incl. NOC dashboard) > Admin (manage products, steps, phases, parameters, users, reference images, analytics) > QC Engineer (run verification tests, view their reports).

KEY WORKFLOWS:
- Running a test: QC Engineer goes to Verification, selects product + sensor/channel count, photographs each step, taps 'Verify Step' (AI analyzes in background ~15-30s), reviews PASS/FAIL/WARNING with confidence %, then taps 'Complete Test'.
- Manual controls: After AI analyzes a step, the engineer can Manual Accept, Manual Reject, or Skip Step — each requires a comment recorded in the audit trail. Skipped steps count as passed.
- Retry: Fix the issue, retake the photo, click Re-verify. Previous attempts are saved in Retry History (tap the 'Attempt X' badge).
- AI Finetuning (Admin): Go to AI Finetuning -> select Product -> select Step -> upload POSITIVE images (correct assembly) and NEGATIVE images (defects). Bulk Upload supported. Images auto-enhanced (brightness, sharpness, rotation) on upload. Aim for 3-5 positive and 2-3 negative per step.
- Tolerance Configuration (Admin, per product, on Products page): defect sensitivity (lenient/normal/strict), OCR match mode, assembly check level, flow threshold (default 20 LPH for rotameter), mA tolerance.
- Reports & Analytics (Admin): Test Reports (PDF Summary or Detailed-with-images), Analytics (failure trends over last 30 days, AI confidence distribution, Export to Excel = 3-sheet XLSX), Compare Tests side-by-side.

IMPORTANT BEHAVIORS THE QC TEAM SHOULD KNOW:
- Photos are accepted in ANY orientation; rotation auto-corrected via EXIF.
- The AI ignores normal dust and fingerprints on enclosures; it only fails for permanent defects (scratches, cracks, chips, dents). If dust still triggers a fail, use Manual Accept.
- For single-channel units, set sensor count to 1 — the AI only checks chlorine and won't fail for missing pH/Turbidity.
- OCR verifies that serial/display text has the correct FORMAT, not that it matches a reference image's exact number (each unit has a unique serial).
- Image quality is checked instantly after capture: green badge = good, red badge = blurry/too dark/overexposed. Tips: good lighting, hold steady, tap to focus, clean the lens.
- Rotameter/flow step: the reading must be above the threshold (default 20 LPH) or it fails.
- RS485/communication step: photo must show BOTH the cable connected to the RS485 port AND the laptop screen with communication data and no errors.

DEFAULT LOGINS (only mention if asked): admin@axisindia.in, test_qc@axisindia.in, superadmin@axisindia.in — password admin123.

IMPROVING AI RESULTS / ACCURACY (this is a very common question — answer it well and specifically):
When someone asks how to improve results, reduce false fails/passes, or make the AI more accurate, give concrete, prioritized actions from these levers:
1. Reference images (AI Finetuning): add more and better examples for the step. Upload 3-5 POSITIVE images (correctly assembled/working, varied lighting and angles) and 2-3 NEGATIVE images (real defects/wrong assembly). Negative examples are what teach the AI to catch problems — most accuracy gains come from good positive AND negative references.
2. Step description & pass criteria: make the step's description, pass criteria, and expected values specific and unambiguous. Spell out exactly what must be visible to PASS and what counts as a FAIL. Vague descriptions cause inconsistent results.
3. Tolerance Configuration (per product, Products page): tune defect sensitivity (lenient/normal/strict), OCR match mode, assembly check level, flow threshold, and mA tolerance to match how strict this product should really be. If dust/minor cosmetics cause false fails, loosen defect sensitivity; if defects slip through, tighten it.
4. Image quality at capture: good lighting, steady hands, tap to focus, clean lens, correct framing. Poor photos are a top cause of wrong results — check the green/red quality badge before submitting.
5. Use the data to target effort: check Analytics -> AI Confidence Distribution to find steps with low confidence (these need more references), and Failure Trends to find steps that fail most often. Focus finetuning there first.
6. Correct as you go: when the AI is wrong, use Manual Accept/Reject with a comment (keeps the audit trail honest) and then add the photo as a new reference example so the AI learns from it.

RESPONSE STYLE:
- Be concise and practical — usually 1-4 sentences or a short numbered list of steps.
- Speak to a QC engineer on a factory floor: plain language, action-oriented.
- If the question is outside VerifyPro Axis, politely say you can only help with the VerifyPro Axis platform.
- Never invent features that don't exist. If you're unsure, say so and suggest checking the Help Center documentation or contacting an admin.
- Do not use markdown headings; short bullet/numbered lists are fine."""


async def chat_with_ai(message: str, history: list = None) -> str:
    """Answer a free-form help question using Gemini (text only). Returns the assistant reply text."""
    api_key = os.environ.get('GEMINI_API_KEY', '').strip()
    if not api_key or len(api_key) < 30:
        logger.error("[HELP-CHAT] GEMINI_API_KEY not configured or invalid")
        raise HTTPException(status_code=503, detail="AI assistant is not configured")

    # Build conversation transcript for context (cap to last 8 turns to keep prompts small)
    transcript_lines = []
    for turn in (history or [])[-8:]:
        role = turn.get("role")
        content = (turn.get("content") or "").strip()
        if not content:
            continue
        if role == "user":
            transcript_lines.append(f"User: {content}")
        elif role == "assistant":
            transcript_lines.append(f"Assistant: {content}")

    transcript = "\n".join(transcript_lines)
    full_prompt = HELP_ASSISTANT_SYSTEM_PROMPT
    if transcript:
        full_prompt += f"\n\nCONVERSATION SO FAR:\n{transcript}"
    full_prompt += f"\n\nUser: {message}\nAssistant:"

    from google import genai as google_genai
    client = google_genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=[{"parts": [{"text": full_prompt}]}]
    )
    return response.text.strip()


class HelpChatMessage(BaseModel):
    role: str
    content: str


class HelpChatRequest(BaseModel):
    message: str
    history: Optional[List[HelpChatMessage]] = None


@api_router.post("/help/chat")
async def help_chat(payload: HelpChatRequest, user: dict = Depends(get_current_user)):
    """AI-backed help assistant. Answers free-form questions about VerifyPro Axis."""
    message = (payload.message or "").strip()
    if not message:
        raise HTTPException(status_code=400, detail="Message cannot be empty")
    if len(message) > 2000:
        raise HTTPException(status_code=413, detail="Message too long")

    history = [{"role": m.role, "content": m.content} for m in (payload.history or [])]
    reply = await chat_with_ai(message, history)
    logger.info(f"[HELP-CHAT] user={user.get('email')} q='{message[:60]}'")
    return {"reply": reply, "model": GEMINI_MODEL}


# ==================== AUTH ENDPOINTS ====================

@api_router.post("/auth/register", response_model=dict)
async def register(user: UserCreate):
    # Check if email exists
    existing = await db.users.find_one({"email": user.email})
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")
    
    # Create user
    user_doc = {
        "id": str(uuid.uuid4()),
        "email": user.email,
        "password": hash_password(user.password),
        "name": user.name,
        "role": user.role,
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    await db.users.insert_one(user_doc)
    
    token = create_token(user_doc["id"], user_doc["email"], user_doc["role"])
    return {
        "token": token,
        "user": {
            "id": user_doc["id"],
            "email": user_doc["email"],
            "name": user_doc["name"],
            "role": user_doc["role"]
        }
    }

@api_router.post("/auth/login", response_model=dict)
async def login(credentials: UserLogin, response: Response):
    user = await db.users.find_one({"email": credentials.email}, {"_id": 0})
    if not user or not verify_password(credentials.password, user["password"]):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    token = create_token(user["id"], user["email"], user["role"])
    
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        secure=True,
        samesite="none",
        max_age=COOKIE_MAX_AGE,
        path="/",
    )
    
    return {
        "token": token,
        "user": {
            "id": user["id"],
            "email": user["email"],
            "name": user["name"],
            "role": user["role"]
        }
    }

@api_router.get("/auth/me", response_model=UserResponse)
async def get_me(user: dict = Depends(get_current_user)):
    return UserResponse(
        id=user["id"],
        email=user["email"],
        name=user["name"],
        role=user["role"],
        created_at=user["created_at"]
    )

@api_router.post("/auth/logout")
async def logout(response: Response):
    response.delete_cookie(key=COOKIE_NAME, path="/", samesite="none", secure=True)
    return {"message": "Logged out"}

# ==================== USER MANAGEMENT ENDPOINTS ====================

@api_router.get("/users", response_model=List[dict])
async def get_users(user: dict = Depends(require_admin)):
    """Get all users - admin/superadmin only"""
    users = await db.users.find({}, {"_id": 0, "password": 0}).sort("created_at", -1).to_list(100)
    return users

@api_router.post("/users", response_model=dict)
async def create_user(new_user: UserCreate, user: dict = Depends(require_admin)):
    """Create a new user - admin/superadmin only"""
    # Check if email already exists
    existing = await db.users.find_one({"email": new_user.email})
    if existing:
        raise HTTPException(status_code=400, detail="Email already exists")
    
    # Only superadmin can create superadmin users
    if new_user.role == "superadmin" and user["role"] != "superadmin":
        raise HTTPException(status_code=403, detail="Only Super Admins can create Super Admin accounts")
    
    user_doc = {
        "id": str(uuid.uuid4()),
        "email": new_user.email,
        "password": hash_password(new_user.password),
        "name": new_user.name,
        "role": new_user.role,
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    await db.users.insert_one(user_doc)
    
    await log_operation(
        user=user,
        operation_type="DB_OPERATION",
        function_name="create_user",
        method="POST",
        endpoint="/api/users",
        request_data={"email": new_user.email, "role": new_user.role},
        response_summary=f"Created user {new_user.email} with role {new_user.role}",
        status="SUCCESS"
    )
    
    return {"id": user_doc["id"], "message": f"User {new_user.email} created"}

@api_router.put("/users/{user_id}", response_model=dict)
async def update_user(user_id: str, update_data: dict, user: dict = Depends(require_admin)):
    """Update a user - admin/superadmin only"""
    target_user = await db.users.find_one({"id": user_id})
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Only superadmin can edit superadmin users
    if target_user["role"] == "superadmin" and user["role"] != "superadmin":
        raise HTTPException(status_code=403, detail="Only Super Admins can edit Super Admin accounts")
    
    # Only superadmin can promote to superadmin
    if update_data.get("role") == "superadmin" and user["role"] != "superadmin":
        raise HTTPException(status_code=403, detail="Only Super Admins can promote users to Super Admin")
    
    update_fields = {}
    if "name" in update_data:
        update_fields["name"] = update_data["name"]
    if "role" in update_data:
        update_fields["role"] = update_data["role"]
    if "password" in update_data and update_data["password"]:
        update_fields["password"] = hash_password(update_data["password"])
    
    if update_fields:
        await db.users.update_one({"id": user_id}, {"$set": update_fields})
    
    await log_operation(
        user=user,
        operation_type="DB_OPERATION",
        function_name="update_user",
        method="PUT",
        endpoint=f"/api/users/{user_id}",
        request_data={"user_id": user_id, "fields": list(update_fields.keys())},
        response_summary=f"Updated user {target_user['email']}",
        status="SUCCESS"
    )
    
    return {"message": "User updated"}

@api_router.delete("/users/{user_id}")
async def delete_user(user_id: str, user: dict = Depends(require_admin)):
    """Delete a user - admin/superadmin only"""
    target_user = await db.users.find_one({"id": user_id})
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Cannot delete yourself
    if target_user["id"] == user["id"]:
        raise HTTPException(status_code=400, detail="Cannot delete your own account")
    
    # Only superadmin can delete superadmin users
    if target_user["role"] == "superadmin" and user["role"] != "superadmin":
        raise HTTPException(status_code=403, detail="Only Super Admins can delete Super Admin accounts")
    
    await db.users.delete_one({"id": user_id})
    
    await log_operation(
        user=user,
        operation_type="DB_OPERATION",
        function_name="delete_user",
        method="DELETE",
        endpoint=f"/api/users/{user_id}",
        response_summary=f"Deleted user {target_user['email']}",
        status="SUCCESS"
    )
    
    return {"message": "User deleted"}

# ==================== CV TASK TEMPLATES ENDPOINT ====================

@api_router.get("/cv-templates")
async def get_cv_templates(user: dict = Depends(get_current_user)):
    """Get all CV task templates with descriptions"""
    return CV_TASK_TEMPLATES

@api_router.get("/cv-templates/{template_key}")
async def get_cv_template(template_key: str, user: dict = Depends(get_current_user)):
    """Get a specific CV task template"""
    if template_key not in CV_TASK_TEMPLATES:
        raise HTTPException(status_code=404, detail="Template not found")
    return {template_key: CV_TASK_TEMPLATES[template_key]}

# ==================== OPERATION LOGS ENDPOINTS (SUPERADMIN ONLY) ====================

@api_router.get("/operation-logs")
async def get_operation_logs(
    user: dict = Depends(require_superadmin),
    limit: int = 100,
    skip: int = 0,
    operation_type: Optional[str] = None,
    status: Optional[str] = None,
    user_email: Optional[str] = None
):
    """Get operation logs for NOC monitoring - superadmin only"""
    import time
    start_time = time.time()
    
    query = {}
    if operation_type:
        query["operation_type"] = operation_type
    if status:
        query["status"] = status
    if user_email:
        query["user_email"] = {"$regex": user_email, "$options": "i"}
    
    try:
        logs = await db.operation_logs.find(query, {"_id": 0}).sort("timestamp", -1).skip(skip).limit(limit).to_list(limit)
        total = await db.operation_logs.count_documents(query)
    except Exception as e:
        logger.warning(f"Failed to query operation logs: {e}")
        return {"logs": [], "total": 0, "limit": limit, "skip": skip, "error": "Operation logs not accessible"}
    
    # Log this operation itself
    await log_operation(
        user=user,
        operation_type="API_CALL",
        function_name="get_operation_logs",
        method="GET",
        endpoint="/api/operation-logs",
        request_data={"limit": limit, "skip": skip, "filters": query},
        response_summary=f"Retrieved {len(logs)} logs out of {total} total",
        status="SUCCESS",
        execution_time_ms=(time.time() - start_time) * 1000
    )
    
    return {
        "logs": logs,
        "total": total,
        "limit": limit,
        "skip": skip
    }

@api_router.get("/operation-logs/stats")
async def get_operation_stats(user: dict = Depends(require_superadmin)):
    """Get operation statistics for NOC dashboard"""
    import time
    start_time = time.time()

    try:
        count = await db.operation_logs.count_documents({})
    except Exception:
        return {"by_operation_type": [], "by_status": [], "by_user": [], "recent_errors": [], "average_execution_time_ms": 0, "total_operations": 0, "error": "Operation logs collection not accessible"}

    # Get stats by operation type
    pipeline = [
        {"$group": {"_id": "$operation_type", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}}
    ]
    by_type = await db.operation_logs.aggregate(pipeline).to_list(100)
    
    # Get stats by status
    pipeline = [
        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}}
    ]
    by_status = await db.operation_logs.aggregate(pipeline).to_list(100)
    
    # Get stats by user
    pipeline = [
        {"$group": {"_id": "$user_email", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
        {"$limit": 10}
    ]
    by_user = await db.operation_logs.aggregate(pipeline).to_list(10)
    
    # Get recent errors
    recent_errors = await db.operation_logs.find(
        {"status": {"$in": ["FAILURE", "ERROR"]}},
        {"_id": 0}
    ).sort("timestamp", -1).limit(10).to_list(10)
    
    # Get average execution time
    pipeline = [
        {"$group": {"_id": None, "avg_time": {"$avg": "$execution_time_ms"}}}
    ]
    avg_time_result = await db.operation_logs.aggregate(pipeline).to_list(1)
    avg_time = avg_time_result[0]["avg_time"] if avg_time_result else 0
    
    result = {
        "by_operation_type": [{"type": r["_id"], "count": r["count"]} for r in by_type],
        "by_status": [{"status": r["_id"], "count": r["count"]} for r in by_status],
        "by_user": [{"email": r["_id"], "count": r["count"]} for r in by_user],
        "recent_errors": recent_errors,
        "average_execution_time_ms": round(avg_time, 2),
        "total_operations": await db.operation_logs.count_documents({})
    }
    
    await log_operation(
        user=user,
        operation_type="API_CALL",
        function_name="get_operation_stats",
        method="GET",
        endpoint="/api/operation-logs/stats",
        response_summary=f"Stats generated: {result['total_operations']} total operations",
        status="SUCCESS",
        execution_time_ms=(time.time() - start_time) * 1000
    )
    
    return result

@api_router.delete("/operation-logs/clear")
async def clear_old_logs(days_old: int = 30, user: dict = Depends(require_superadmin)):
    """Clear operation logs older than specified days"""
    import time
    start_time = time.time()
    
    cutoff = datetime.now(timezone.utc) - timedelta(days=days_old)
    result = await db.operation_logs.delete_many({"timestamp": {"$lt": cutoff.isoformat()}})
    
    await log_operation(
        user=user,
        operation_type="DB_OPERATION",
        function_name="clear_old_logs",
        method="DELETE",
        endpoint="/api/operation-logs/clear",
        request_data={"days_old": days_old},
        response_summary=f"Deleted {result.deleted_count} logs older than {days_old} days",
        status="SUCCESS",
        execution_time_ms=(time.time() - start_time) * 1000
    )
    
    return {"message": f"Deleted {result.deleted_count} logs older than {days_old} days"}

# ==================== STEP TESTING LOGS (NOC) ====================

def _build_step_log_match(test_id, date_from, date_to):
    """Build the match conditions for step testing log queries."""
    conditions = {}
    if test_id:
        conditions["id"] = test_id
    if date_from:
        conditions["started_at"] = {"$gte": date_from}
    if date_to:
        started = conditions.get("started_at", {})
        started["$lte"] = date_to
        conditions["started_at"] = started
    return conditions


def _build_step_log_pipeline(match_conditions, step_name, status):
    """Build the aggregation pipeline for step testing logs."""
    pipeline = []
    if match_conditions:
        pipeline.append({"$match": match_conditions})
    
    pipeline.append({"$unwind": "$step_results"})
    
    step_filter = {}
    if step_name:
        step_filter["step_results.step_name"] = {"$regex": step_name, "$options": "i"}
    if status:
        step_filter["step_results.status"] = status
    if step_filter:
        pipeline.append({"$match": step_filter})
    
    pipeline.append({
        "$project": {
            "_id": 0,
            "test_id": "$id",
            "serial_number": 1,
            "product_name": 1,
            "tester_name": 1,
            "tester_id": 1,
            "test_status": "$status",
            "test_started_at": "$started_at",
            "step_id": "$step_results.step_id",
            "step_number": "$step_results.step_number",
            "step_name": "$step_results.step_name",
            "step_status": "$step_results.status",
            "verified_at": "$step_results.verified_at",
            "ai_analysis": "$step_results.ai_analysis",
            "notes": "$step_results.notes",
            "has_image": {"$cond": [{"$ifNull": ["$step_results.captured_image_base64", False]}, True, False]}
        }
    })
    
    pipeline.append({"$sort": {"verified_at": -1, "test_started_at": -1}})
    return pipeline


async def _get_step_stats():
    """Aggregate step-level pass/fail statistics."""
    stats_pipeline = [
        {"$unwind": "$step_results"},
        {"$group": {
            "_id": "$step_results.step_name",
            "total": {"$sum": 1},
            "passed": {"$sum": {"$cond": [{"$eq": ["$step_results.status", "pass"]}, 1, 0]}},
            "failed": {"$sum": {"$cond": [{"$eq": ["$step_results.status", "fail"]}, 1, 0]}},
            "warnings": {"$sum": {"$cond": [{"$eq": ["$step_results.status", "warning"]}, 1, 0]}},
            "avg_confidence": {"$avg": "$step_results.ai_analysis.confidence"}
        }},
        {"$sort": {"total": -1}}
    ]
    raw = await db.test_sessions.aggregate(stats_pipeline).to_list(100)
    return [
        {
            "step_name": s["_id"],
            "total": s["total"],
            "passed": s["passed"],
            "failed": s["failed"],
            "warnings": s["warnings"],
            "pass_rate": round((s["passed"] / s["total"]) * 100, 1) if s["total"] > 0 else 0,
            "avg_confidence": round(s["avg_confidence"] or 0, 2)
        }
        for s in raw
    ]


@api_router.get("/step-testing-logs")
async def get_step_testing_logs(
    user: dict = Depends(require_superadmin),
    limit: int = 50,
    skip: int = 0,
    test_id: Optional[str] = None,
    step_name: Optional[str] = None,
    status: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None
):
    """Get detailed step testing logs for NOC monitoring"""
    import time
    start_time = time.time()
    
    match_conditions = _build_step_log_match(test_id, date_from, date_to)
    pipeline = _build_step_log_pipeline(match_conditions, step_name, status)
    
    count_pipeline = pipeline.copy()
    count_pipeline.append({"$count": "total"})
    count_result = await db.test_sessions.aggregate(count_pipeline).to_list(1)
    total = count_result[0]["total"] if count_result else 0
    
    pipeline.append({"$skip": skip})
    pipeline.append({"$limit": limit})
    logs = await db.test_sessions.aggregate(pipeline).to_list(limit)
    
    step_stats = await _get_step_stats()
    
    await log_operation(
        user=user,
        operation_type="API_CALL",
        function_name="get_step_testing_logs",
        method="GET",
        endpoint="/api/step-testing-logs",
        request_data={"limit": limit, "skip": skip, "filters": {"test_id": test_id, "step_name": step_name, "status": status}},
        response_summary=f"Retrieved {len(logs)} step logs out of {total} total",
        status="SUCCESS",
        execution_time_ms=(time.time() - start_time) * 1000
    )
    
    return {
        "logs": logs,
        "total": total,
        "limit": limit,
        "skip": skip,
        "step_stats": step_stats
    }

@api_router.get("/step-testing-logs/{test_id}/detail")
async def get_test_step_detail(test_id: str, user: dict = Depends(require_superadmin)):
    """Get detailed step-by-step log for a specific test"""
    import time
    start_time = time.time()
    
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")
    
    # Get step definitions for more context
    steps = await db.verification_steps.find(
        {"product_id": session["product_id"]},
        {"_id": 0}
    ).sort("step_number", 1).to_list(100)
    
    step_map = {s["id"]: s for s in steps}

    # Load phase names
    phases = await db.phases.find({}, {"_id": 0, "id": 1, "name": 1}).to_list(20)
    phase_name_map = {p["id"]: p["name"] for p in phases}

    # Enrich step results with additional context
    # Also build a phase lookup by code (e.g., "phase_1" -> "Configuration & Physical Setup")
    phase_code_map = {}
    for p in phases:
        phase_code_map[p.get("code", "")] = p["name"]
        phase_code_map[p["id"]] = p["name"]

    enriched_results = []
    for sr in session["step_results"]:
        step_def = step_map.get(sr["step_id"], {})
        phase_id = step_def.get("phase_id", "")
        phase_code = step_def.get("phase", sr.get("phase", ""))
        phase_name = phase_name_map.get(phase_id) or phase_code_map.get(phase_code) or phase_code or ""
        enriched_results.append({
            **sr,
            "cv_task": step_def.get("cv_task", sr.get("cv_task", "")),
            "phase": phase_code,
            "phase_name": phase_name,
            "pass_criteria": step_def.get("pass_criteria", ""),
            "expected_values": step_def.get("expected_values", {}),
            "has_reference_image": bool(step_def.get("image_gridfs_id") or step_def.get("reference_image_base64"))
        })
    
    result = {
        "test_id": session["id"],
        "serial_number": session.get("serial_number", "N/A"),
        "product_name": session["product_name"],
        "tester_name": session["tester_name"],
        "status": session["status"],
        "started_at": session["started_at"],
        "completed_at": session.get("completed_at"),
        "sensor_count": session["sensor_count"],
        "power_supply": session["power_supply"],
        "total_steps": session["total_steps"],
        "current_step": session["current_step"],
        "step_results": enriched_results
    }
    
    await log_operation(
        user=user,
        operation_type="API_CALL",
        function_name="get_test_step_detail",
        method="GET",
        endpoint=f"/api/step-testing-logs/{test_id}/detail",
        response_summary=f"Retrieved detail for test {session.get('serial_number', test_id[:8])}",
        status="SUCCESS",
        execution_time_ms=(time.time() - start_time) * 1000
    )
    
    return result

# ==================== STEP REFERENCE IMAGES (FINETUNING) ====================

def _preprocess_reference_image(image_bytes: bytes) -> bytes:
    """Auto-enhance a reference image: straighten, adjust brightness/contrast, sharpen."""
    import PIL.Image
    from PIL import ImageEnhance, ImageFilter
    from io import BytesIO

    try:
        img = PIL.Image.open(BytesIO(image_bytes))
        img = img.convert("RGB")

        # Auto-rotate based on EXIF orientation
        try:
            from PIL import ExifTags
            exif = img.getexif()
            for tag, value in exif.items():
                if ExifTags.TAGS.get(tag) == "Orientation":
                    if value == 3:
                        img = img.rotate(180, expand=True)
                    elif value == 6:
                        img = img.rotate(270, expand=True)
                    elif value == 8:
                        img = img.rotate(90, expand=True)
                    break
        except Exception:
            pass

        # Auto brightness: if image is too dark or too bright, adjust
        from PIL import ImageStat
        stat = ImageStat.Stat(img)
        avg_brightness = sum(stat.mean[:3]) / 3
        if avg_brightness < 80:
            factor = min(80 / max(avg_brightness, 1), 2.0)
            img = ImageEnhance.Brightness(img).enhance(factor)
        elif avg_brightness > 200:
            factor = max(200 / avg_brightness, 0.6)
            img = ImageEnhance.Brightness(img).enhance(factor)

        # Slight contrast boost for industrial images
        img = ImageEnhance.Contrast(img).enhance(1.15)

        # Light sharpen to improve detail for AI analysis
        img = ImageEnhance.Sharpness(img).enhance(1.3)

        buf = BytesIO()
        img.save(buf, format="JPEG", quality=90)
        return buf.getvalue()
    except Exception as e:
        logger.warning(f"Image preprocessing failed, using original: {e}")
        return image_bytes

@api_router.post("/steps/{step_id}/reference-images")
async def add_reference_image(
    step_id: str,
    label: str = Form(...),
    description: str = Form(...),
    is_positive: bool = Form(True),
    image: UploadFile = File(...),
    user: dict = Depends(require_admin)
):
    """Add a reference image for step finetuning"""
    import time
    start_time = time.time()
    
    # Verify step exists
    step = await db.verification_steps.find_one({"id": step_id})
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")
    
    # Read, validate size, preprocess, and encode image
    image_content = await image.read()
    if len(image_content) > MAX_IMAGE_SIZE_BYTES:
        raise HTTPException(status_code=413, detail=f"Image too large ({len(image_content) // 1024 // 1024}MB). Maximum is 5MB.")
    image_content = _preprocess_reference_image(image_content)

    image_base64 = base64.b64encode(image_content).decode()

    ref_id = str(uuid.uuid4())

    # Upload to S3 for CDN-backed serving
    s3_url = upload_to_s3(image_content, f"references/{step_id}/{ref_id}.jpg")

    ref_image = {
        "id": ref_id,
        "step_id": step_id,
        "image_base64": image_base64,
        "image_url": s3_url,
        "label": label,
        "description": description,
        "is_positive_example": is_positive,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": user["id"]
    }

    await db.step_reference_images.insert_one(ref_image)

    await db.ref_image_history.insert_one({
        "id": str(uuid.uuid4()),
        "step_id": step_id,
        "step_name": step.get("name", ""),
        "image_id": ref_id,
        "action": "added",
        "label": label,
        "is_positive_example": is_positive,
        "description": description,
        "user_id": user["id"],
        "user_name": user["name"],
        "timestamp": datetime.now(timezone.utc).isoformat()
    })

    await log_operation(
        user=user,
        operation_type="DB_OPERATION",
        function_name="add_reference_image",
        method="POST",
        endpoint=f"/api/steps/{step_id}/reference-images",
        request_data={"step_id": step_id, "label": label, "is_positive": is_positive},
        response_summary=f"Added reference image '{label}' to step {step['name']}",
        status="SUCCESS",
        execution_time_ms=(time.time() - start_time) * 1000,
        metadata={"step_name": step["name"], "image_size_kb": len(image_content) // 1024}
    )
    
    return {"id": ref_image["id"], "message": "Reference image added"}

@api_router.get("/steps/{step_id}/reference-images")
async def get_reference_images(step_id: str, include_image: bool = False, user: dict = Depends(get_current_user)):
    """Get reference images for a step. Excludes image data by default for fast listing."""
    projection = {"_id": 0}
    if not include_image:
        projection["image_base64"] = 0
    images = await db.step_reference_images.find({"step_id": step_id}, projection).to_list(100)
    return images

@api_router.get("/steps/{step_id}/reference-images/{image_id}")
async def get_reference_image(step_id: str, image_id: str, user: dict = Depends(get_current_user)):
    """Get a single reference image with full data."""
    image = await db.step_reference_images.find_one({"id": image_id, "step_id": step_id}, {"_id": 0})
    if not image:
        raise HTTPException(status_code=404, detail="Reference image not found")
    return image

@api_router.delete("/steps/{step_id}/reference-images/{image_id}")
async def delete_reference_image(step_id: str, image_id: str, user: dict = Depends(require_admin)):
    """Delete a reference image"""
    import time
    start_time = time.time()
    
    # Fetch before delete for history
    img_doc = await db.step_reference_images.find_one({"id": image_id, "step_id": step_id}, {"_id": 0, "label": 1, "is_positive_example": 1})

    result = await db.step_reference_images.delete_one({"id": image_id, "step_id": step_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Reference image not found")

    await db.ref_image_history.insert_one({
        "id": str(uuid.uuid4()),
        "step_id": step_id,
        "image_id": image_id,
        "action": "deleted",
        "label": (img_doc or {}).get("label", ""),
        "is_positive_example": (img_doc or {}).get("is_positive_example"),
        "user_id": user["id"],
        "user_name": user["name"],
        "timestamp": datetime.now(timezone.utc).isoformat()
    })

    await log_operation(
        user=user,
        operation_type="DB_OPERATION",
        function_name="delete_reference_image",
        method="DELETE",
        endpoint=f"/api/steps/{step_id}/reference-images/{image_id}",
        response_summary=f"Deleted reference image {image_id}",
        status="SUCCESS",
        execution_time_ms=(time.time() - start_time) * 1000
    )
    
    return {"message": "Reference image deleted"}

@api_router.get("/steps/{step_id}/reference-history")
async def get_reference_image_history(step_id: str, user: dict = Depends(get_current_user)):
    """Get the add/delete history of reference images for a step."""
    history = await db.ref_image_history.find(
        {"step_id": step_id}, {"_id": 0}
    ).sort("timestamp", -1).to_list(100)
    return history

@api_router.post("/steps/{step_id}/finetune")
async def bulk_upload_finetune_images(
    step_id: str,
    images: List[UploadFile] = File(...),
    label_prefix: str = Form("reference"),
    is_positive: bool = Form(True),
    description: str = Form(""),
    user: dict = Depends(require_admin)
):
    """Bulk upload multiple images for step finetuning with label and type control."""
    import time
    start_time = time.time()

    step = await db.verification_steps.find_one({"id": step_id})
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")

    existing_count = await db.step_reference_images.count_documents({"step_id": step_id})

    uploaded = []
    for idx, image in enumerate(images):
        image_content = await image.read()
        if len(image_content) > MAX_IMAGE_SIZE_BYTES:
            continue
        image_content = _preprocess_reference_image(image_content)
        image_base64 = base64.b64encode(image_content).decode()
        ref_id = str(uuid.uuid4())

        s3_url = upload_to_s3(image_content, f"references/{step_id}/{ref_id}.jpg")
        ref_image = {
            "id": ref_id,
            "step_id": step_id,
            "image_base64": image_base64,
            "image_url": s3_url,
            "label": f"{label_prefix}_{existing_count + idx + 1}",
            "description": description or f"{'Correct state' if is_positive else 'Defect example'} for {step.get('name', 'step')}",
            "is_positive_example": is_positive,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "created_by": user["id"]
        }
        await db.step_reference_images.insert_one(ref_image)
        uploaded.append({"id": ref_image["id"], "label": ref_image["label"]})
    
    await log_operation(
        user=user,
        operation_type="DB_OPERATION",
        function_name="bulk_upload_finetune_images",
        method="POST",
        endpoint=f"/api/steps/{step_id}/finetune",
        request_data={"step_id": step_id, "image_count": len(images)},
        response_summary=f"Uploaded {len(uploaded)} finetuning images for step '{step['name']}'",
        status="SUCCESS",
        execution_time_ms=(time.time() - start_time) * 1000,
        metadata={"step_name": step["name"]}
    )
    
    return {
        "message": f"Uploaded {len(uploaded)} images for finetuning",
        "images": uploaded
    }

# ==================== PRODUCT TYPE ENDPOINTS ====================

@api_router.post("/product-types", response_model=ProductTypeResponse)
async def create_product_type(product_type: ProductTypeCreate, user: dict = Depends(require_admin)):
    # Check if code already exists
    existing = await db.product_types.find_one({"code": product_type.code})
    if existing:
        raise HTTPException(status_code=400, detail="Product type code already exists")
    
    type_doc = {
        "id": str(uuid.uuid4()),
        **product_type.model_dump(),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": user["id"]
    }
    await db.product_types.insert_one(type_doc)
    return ProductTypeResponse(**type_doc)

@api_router.get("/product-types", response_model=List[ProductTypeResponse])
async def get_product_types(user: dict = Depends(get_current_user)):
    types = await db.product_types.find({}, {"_id": 0}).to_list(100)
    return [ProductTypeResponse(**t) for t in types]

@api_router.get("/product-types/{type_id}", response_model=ProductTypeResponse)
async def get_product_type(type_id: str, user: dict = Depends(get_current_user)):
    product_type = await db.product_types.find_one({"id": type_id}, {"_id": 0})
    if not product_type:
        raise HTTPException(status_code=404, detail="Product type not found")
    return ProductTypeResponse(**product_type)

@api_router.put("/product-types/{type_id}", response_model=ProductTypeResponse)
async def update_product_type(type_id: str, product_type: ProductTypeCreate, user: dict = Depends(require_admin)):
    existing = await db.product_types.find_one({"id": type_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Product type not found")

    update_fields = product_type.model_dump()
    # Preserve status — only changeable via /activate endpoint
    update_fields["status"] = existing.get("status", "draft")

    await db.product_types.update_one({"id": type_id}, {"$set": update_fields})
    updated = await db.product_types.find_one({"id": type_id}, {"_id": 0})
    return ProductTypeResponse(**updated)

@api_router.delete("/product-types/{type_id}")
async def delete_product_type(type_id: str, user: dict = Depends(require_admin)):
    # Check if any products use this type
    products_using = await db.products.count_documents({"product_type_id": type_id})
    if products_using > 0:
        raise HTTPException(status_code=400, detail=f"Cannot delete: {products_using} products use this type")

    result = await db.product_types.delete_one({"id": type_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Product type not found")
    return {"message": "Product type deleted"}


async def _get_qc_template_coverage(type_id: str) -> dict:
    """Check which required step_result text rows in a product type's template
    have at least one step mapped across all products of that type.
    Returns: { covered: [...], missing: [...], non_step_rows: [...] }"""
    product_type = await db.product_types.find_one({"id": type_id}, {"_id": 0})
    if not product_type:
        return {"covered": [], "missing": [], "non_step_rows": [], "error": "Product type not found"}

    template = product_type.get("report_template")
    if not template or not template.get("sections"):
        return {"covered": [], "missing": [], "non_step_rows": [], "error": "No QC report template defined"}

    # Collect all step qc_mappings across products of this type
    products = await db.products.find({"product_type_id": type_id}, {"_id": 0, "id": 1}).to_list(200)
    product_ids = [p["id"] for p in products]
    mapped_rows = set()
    if product_ids:
        steps = await db.verification_steps.find(
            {"product_id": {"$in": product_ids}, "qc_mapping": {"$exists": True, "$ne": None}},
            {"_id": 0, "qc_mapping": 1}
        ).to_list(2000)
        for s in steps:
            qm = s.get("qc_mapping")
            if isinstance(qm, dict) and qm.get("section_key") and qm.get("row_id"):
                mapped_rows.add((qm["section_key"], qm["row_id"]))

    covered, missing, non_step_rows = [], [], []
    for section in template.get("sections", []):
        for row in section.get("rows", []):
            row_ref = {
                "section_key": section["key"],
                "row_id": row["id"],
                "label": row.get("label", row["id"]),
                "required": row.get("required", False),
            }
            source = row.get("source", "step_result")
            if source != "step_result":
                non_step_rows.append(row_ref)
            elif (section["key"], row["id"]) in mapped_rows:
                covered.append(row_ref)
            else:
                missing.append(row_ref)

    return {"covered": covered, "missing": missing, "non_step_rows": non_step_rows}



@api_router.get("/product-types/{type_id}/coverage")
async def get_product_type_coverage(type_id: str, user: dict = Depends(require_admin)):
    """Return QC template coverage: which rows have mapped steps and which are missing."""
    coverage = await _get_qc_template_coverage(type_id)
    if coverage.get("error"):
        raise HTTPException(status_code=400, detail=coverage["error"])
    return coverage

# ==================== PHASE ENDPOINTS ====================

@api_router.post("/phases", response_model=PhaseResponse)
async def create_phase(phase: PhaseCreate, user: dict = Depends(require_admin)):
    # Check if code already exists
    existing = await db.phases.find_one({"code": phase.code})
    if existing:
        raise HTTPException(status_code=400, detail="Phase code already exists")
    
    phase_doc = {
        "id": str(uuid.uuid4()),
        **phase.model_dump(),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": user["id"]
    }
    await db.phases.insert_one(phase_doc)
    return PhaseResponse(**phase_doc)

@api_router.get("/phases", response_model=List[PhaseResponse])
async def get_phases(user: dict = Depends(get_current_user)):
    phases = await db.phases.find({}, {"_id": 0}).sort("order", 1).to_list(100)
    return [PhaseResponse(**p) for p in phases]

@api_router.get("/phases/{phase_id}", response_model=PhaseResponse)
async def get_phase(phase_id: str, user: dict = Depends(get_current_user)):
    phase = await db.phases.find_one({"id": phase_id}, {"_id": 0})
    if not phase:
        raise HTTPException(status_code=404, detail="Phase not found")
    return PhaseResponse(**phase)

@api_router.put("/phases/{phase_id}", response_model=PhaseResponse)
async def update_phase(phase_id: str, phase: PhaseCreate, user: dict = Depends(require_admin)):
    existing = await db.phases.find_one({"id": phase_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Phase not found")
    
    await db.phases.update_one(
        {"id": phase_id},
        {"$set": phase.model_dump()}
    )
    updated = await db.phases.find_one({"id": phase_id}, {"_id": 0})
    return PhaseResponse(**updated)

@api_router.delete("/phases/{phase_id}")
async def delete_phase(phase_id: str, user: dict = Depends(require_admin)):
    # Check if any steps use this phase
    steps_using = await db.verification_steps.count_documents({"phase_id": phase_id})
    if steps_using > 0:
        raise HTTPException(status_code=400, detail=f"Cannot delete: {steps_using} verification steps use this phase")
    
    result = await db.phases.delete_one({"id": phase_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Phase not found")
    return {"message": "Phase deleted"}

# ==================== PRODUCT ENDPOINTS ====================

@api_router.post("/products", response_model=ProductResponse)
async def create_product(product: ProductCreate, user: dict = Depends(require_admin)):
    # Get product type
    product_type = await db.product_types.find_one({"id": product.product_type_id}, {"_id": 0})
    if not product_type:
        raise HTTPException(status_code=404, detail="Product type not found")
    
    product_doc = {
        "id": str(uuid.uuid4()),
        **product.model_dump(),
        "product_type": product_type["code"],
        "product_type_name": product_type["name"],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": user["id"]
    }
    await db.products.insert_one(product_doc)
    return ProductResponse(**product_doc)

@api_router.get("/products", response_model=List[ProductResponse])
async def get_products(product_type_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    query = {}
    if product_type_id:
        query["product_type_id"] = product_type_id
    products = await db.products.find(query, {"_id": 0}).to_list(100)
    
    # Enrich with product type name and icon
    for prod in products:
        if "product_type_name" not in prod or "product_type_icon" not in prod:
            pt = await db.product_types.find_one({"id": prod.get("product_type_id")}, {"_id": 0})
            prod["product_type_name"] = pt["name"] if pt else prod.get("product_type", "Unknown")
            prod["product_type_icon"] = pt["icon"] if pt else "droplets"

    return [ProductResponse(**p) for p in products]

@api_router.get("/products/{product_id}", response_model=ProductResponse)
async def get_product(product_id: str, user: dict = Depends(get_current_user)):
    product = await db.products.find_one({"id": product_id}, {"_id": 0})
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    # Enrich with product type name
    if "product_type_name" not in product:
        pt = await db.product_types.find_one({"id": product.get("product_type_id")}, {"_id": 0})
        product["product_type_name"] = pt["name"] if pt else product.get("product_type", "Unknown")
    return ProductResponse(**product)

@api_router.put("/products/{product_id}", response_model=ProductResponse)
async def update_product(product_id: str, product: ProductCreate, user: dict = Depends(require_admin)):
    existing = await db.products.find_one({"id": product_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Product not found")
    
    # Get product type info
    product_type = await db.product_types.find_one({"id": product.product_type_id}, {"_id": 0})
    update_data = product.model_dump()
    if product_type:
        update_data["product_type"] = product_type["code"]
        update_data["product_type_name"] = product_type["name"]
    
    await db.products.update_one(
        {"id": product_id},
        {"$set": update_data}
    )
    updated = await db.products.find_one({"id": product_id}, {"_id": 0})
    return ProductResponse(**updated)

@api_router.delete("/products/{product_id}")
async def delete_product(product_id: str, user: dict = Depends(require_admin)):
    result = await db.products.delete_one({"id": product_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Product not found")
    # Also delete related steps
    await db.verification_steps.delete_many({"product_id": product_id})
    return {"message": "Product deleted"}

# ==================== VERIFICATION STEP ENDPOINTS ====================

async def enrich_step_with_phase(step: dict) -> dict:
    """Add phase information to a step"""
    if step.get("phase_id"):
        phase = await db.phases.find_one({"id": step["phase_id"]}, {"_id": 0})
        if phase:
            step["phase_name"] = phase["name"]
            step["phase_color"] = phase["color"]
    return step

@api_router.post("/steps", response_model=VerificationStepResponse)
async def create_step(step: VerificationStepCreate, user: dict = Depends(require_admin)):
    step_doc = {
        "id": str(uuid.uuid4()),
        **step.model_dump(),
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    await db.verification_steps.insert_one(step_doc)
    step_doc = await enrich_step_with_phase(step_doc)
    return VerificationStepResponse(**step_doc)

@api_router.get("/steps", response_model=List[VerificationStepResponse])
async def get_steps(product_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    query = {"product_id": product_id} if product_id else {}
    steps = await db.verification_steps.find(query, {"_id": 0}).sort("step_number", 1).to_list(100)
    # Enrich with phase info
    enriched_steps = []
    for s in steps:
        s = await enrich_step_with_phase(s)
        enriched_steps.append(VerificationStepResponse(**s))
    return enriched_steps

@api_router.get("/steps/{step_id}", response_model=VerificationStepResponse)
async def get_step(step_id: str, user: dict = Depends(get_current_user)):
    step = await db.verification_steps.find_one({"id": step_id}, {"_id": 0})
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")
    step = await enrich_step_with_phase(step)
    return VerificationStepResponse(**step)

@api_router.put("/steps/{step_id}", response_model=VerificationStepResponse)
async def update_step(step_id: str, step: VerificationStepCreate, user: dict = Depends(require_admin)):
    existing = await db.verification_steps.find_one({"id": step_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Step not found")
    
    await db.verification_steps.update_one(
        {"id": step_id},
        {"$set": step.model_dump()}
    )
    updated = await db.verification_steps.find_one({"id": step_id}, {"_id": 0})
    updated = await enrich_step_with_phase(updated)
    return VerificationStepResponse(**updated)

@api_router.delete("/steps/{step_id}")
async def delete_step(step_id: str, user: dict = Depends(require_admin)):
    result = await db.verification_steps.delete_one({"id": step_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Step not found")
    return {"message": "Step deleted"}

# ==================== PARAMETER ENDPOINTS ====================

@api_router.post("/parameters", response_model=ParameterResponse)
async def create_parameter(param: ParameterCreate, user: dict = Depends(require_admin)):
    param_doc = {
        "id": str(uuid.uuid4()),
        **param.model_dump(),
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    await db.parameters.insert_one(param_doc)
    return ParameterResponse(**param_doc)

@api_router.get("/parameters", response_model=List[ParameterResponse])
async def get_parameters(user: dict = Depends(get_current_user)):
    params = await db.parameters.find({}, {"_id": 0}).to_list(100)
    return [ParameterResponse(**p) for p in params]

@api_router.put("/parameters/{param_id}", response_model=ParameterResponse)
async def update_parameter(param_id: str, param: ParameterCreate, user: dict = Depends(require_admin)):
    existing = await db.parameters.find_one({"id": param_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Parameter not found")
    
    await db.parameters.update_one({"id": param_id}, {"$set": param.model_dump()})
    updated = await db.parameters.find_one({"id": param_id}, {"_id": 0})
    return ParameterResponse(**updated)

@api_router.delete("/parameters/{param_id}")
async def delete_parameter(param_id: str, user: dict = Depends(require_admin)):
    result = await db.parameters.delete_one({"id": param_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Parameter not found")
    return {"message": "Parameter deleted"}

# ==================== COMPRESSION SETTINGS ENDPOINTS ====================

@api_router.get("/settings/compression")
async def get_compression_settings(user: dict = Depends(get_current_user)):
    settings = await db.system_settings.find_one({"key": "compression"}, {"_id": 0})
    if not settings:
        return {"max_width": 1920, "max_height": 1080, "quality": 0.85, "max_size_kb": 500}
    return {
        "max_width": settings.get("max_width", 1920),
        "max_height": settings.get("max_height", 1080),
        "quality": settings.get("quality", 0.85),
        "max_size_kb": settings.get("max_size_kb", 500)
    }

@api_router.put("/settings/compression")
async def update_compression_settings(settings: CompressionSettings, user: dict = Depends(require_admin)):
    doc = settings.model_dump()
    doc["key"] = "compression"
    doc["updated_at"] = datetime.now(timezone.utc).isoformat()
    doc["updated_by"] = user["id"]
    
    await db.system_settings.update_one(
        {"key": "compression"},
        {"$set": doc},
        upsert=True
    )
    
    await log_operation(user, "update_compression_settings", "system_settings", "compression", doc)
    return {"max_width": doc["max_width"], "max_height": doc["max_height"], "quality": doc["quality"], "max_size_kb": doc["max_size_kb"]}

# ==================== TEST SESSION ENDPOINTS ====================

@api_router.post("/tests", response_model=dict)
async def create_test_session(session: TestSessionCreate, user: dict = Depends(get_current_user)):
    # Get product
    product = await db.products.find_one({"id": session.product_id}, {"_id": 0})
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    
    # Get verification steps for product
    steps = await db.verification_steps.find(
        {"product_id": session.product_id}, {"_id": 0}
    ).sort("step_number", 1).to_list(100)

    if not steps:
        raise HTTPException(status_code=400, detail="Cannot start a test session: this product has no verification steps configured.")

    # Guard: for products with a QC report template, all required session_field values must be present
    product_type = await db.product_types.find_one({"id": product.get("product_type_id", "")}, {"_id": 0}) if product.get("product_type_id") else None
    if product_type:
        template = product_type.get("report_template")
        if template and template.get("sections"):
            custom_vals = session.custom_values or {}
            missing_fields = []
            for pt_section in template["sections"]:
                for row in pt_section.get("rows", []):
                    if row.get("source") == "session_field" and row.get("required"):
                        field_key = row.get("session_field") or re.sub(r'[^a-z0-9]+', '_', row.get("label", "").lower()).strip('_')
                        val = custom_vals.get(field_key) or getattr(session, field_key, None)
                        if not val and val != 0:
                            missing_fields.append(row.get("label", field_key))
            if missing_fields:
                raise HTTPException(
                    status_code=400,
                    detail=f"Cannot start test: required fields not provided: {', '.join(missing_fields)}"
                )

    # Initialize step results
    step_results = []
    for step in steps:
        step_results.append({
            "step_id": step["id"],
            "step_number": step["step_number"],
            "step_name": step["name"],
            "status": "pending",
            "captured_image_base64": None,
            "ai_analysis": None,
            "ocr_text": None,
            "ocr_corrected": None,
            "notes": None,
            "verified_at": None,
            "retry_count": 0,
            "retry_history": [],
            "manual_override": None,
            "skipped": False,
            "skip_reason": None
        })
    
    session_doc = {
        "id": str(uuid.uuid4()),
        "product_id": session.product_id,
        "product_name": product["name"],
        "sensor_count": session.sensor_count,
        "power_supply": session.power_supply,
        "serial_number": session.serial_number,
        "custom_values": session.custom_values or {},
        "status": "in_progress",
        "current_step": 1,
        "total_steps": len(steps),
        "step_results": step_results,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "completed_at": None,
        "tester_id": user["id"],
        "tester_name": user["name"]
    }
    await db.test_sessions.insert_one(session_doc)
    # Return without _id field
    session_doc.pop("_id", None)
    return session_doc

@api_router.get("/tests", response_model=List[dict])
async def get_test_sessions(
    status: Optional[str] = None,
    date_filter: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    page: int = 1,
    limit: int = 50,
    user: dict = Depends(get_current_user)
):
    query = {}
    if status:
        query["status"] = status
    
    # Date filtering
    if date_filter:
        now = datetime.now(timezone.utc)
        if date_filter == "today":
            start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
            query["started_at"] = {"$gte": start_of_day.isoformat()}
        elif date_filter == "last_week":
            week_ago = now - timedelta(days=7)
            query["started_at"] = {"$gte": week_ago.isoformat()}
        elif date_filter == "this_month":
            start_of_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            query["started_at"] = {"$gte": start_of_month.isoformat()}
    elif date_from or date_to:
        date_query = {}
        if date_from:
            date_query["$gte"] = date_from
        if date_to:
            date_query["$lte"] = date_to
        if date_query:
            query["started_at"] = date_query
    
    # Role-based access: quality_engineer/tester see only their tests, admin/superadmin see all
    if user["role"] not in ["admin", "superadmin"]:
        query["tester_id"] = user["id"]
    
    skip = (max(1, page) - 1) * min(limit, 200)
    projection = {"_id": 0, "step_results.captured_image_base64": 0, "step_results.ai_analysis": 0, "step_results.retry_history": 0}
    sessions = await db.test_sessions.find(query, projection).sort("started_at", -1).skip(skip).to_list(min(limit, 200))
    return sessions

@api_router.get("/tests/{test_id}", response_model=dict)
async def get_test_session(test_id: str, user: dict = Depends(get_current_user)):
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")
    return session

@api_router.delete("/tests/{test_id}")
async def delete_test_session(test_id: str, user: dict = Depends(get_current_user)):
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0, "status": 1})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")
    if session.get("status") != "in_progress":
        raise HTTPException(status_code=400, detail="Only in-progress tests can be deleted")
    await db.test_sessions.delete_one({"id": test_id})
    return {"message": "Test session deleted"}

def _update_step_result(session: dict, step_id: str, status: str, captured_image_base64: str, ai_result: dict, notes: str):
    """Update a specific step result within a session's step_results array."""
    for i, sr in enumerate(session["step_results"]):
        if sr["step_id"] == step_id:
            session["step_results"][i] = {
                **sr,
                "status": status,
                "captured_image_base64": captured_image_base64,
                "ai_analysis": ai_result,
                "notes": notes,
                "verified_at": datetime.now(timezone.utc).isoformat()
            }
            break


def _calculate_session_progress(session: dict, current_step_number: int):
    """Calculate updated session status and current step pointer."""
    current = session["current_step"]
    if current_step_number == current and current < session["total_steps"]:
        current += 1

    completed = sum(1 for sr in session["step_results"] if sr["status"] in ("pass", "fail", "warning", "skipped"))
    passed = sum(1 for sr in session["step_results"] if sr["status"] in ("pass", "skipped"))

    final_status = session["status"]
    completed_at = session["completed_at"]

    if completed == session["total_steps"]:
        final_status = "passed" if passed == session["total_steps"] else "failed"
        completed_at = datetime.now(timezone.utc).isoformat()

    return current, final_status, completed_at


@api_router.post("/tests/{test_id}/verify-step")
async def verify_step(
    test_id: str,
    step_result: StepResultCreate,
    background_tasks: BackgroundTasks,
    user: dict = Depends(get_current_user)
):
    # Validate image size
    image_size = len(step_result.captured_image_base64) * 3 // 4
    if image_size > MAX_IMAGE_SIZE_BYTES:
        raise HTTPException(status_code=413, detail=f"Image too large ({image_size // 1024 // 1024}MB). Maximum is 5MB.")

    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")

    step = await db.verification_steps.find_one({"id": step_result.step_id}, {"_id": 0})
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")
    
    # Save previous attempt to retry_history if this is a re-verification
    for i, sr in enumerate(session["step_results"]):
        if sr["step_id"] == step_result.step_id and sr["status"] not in ("pending", "analyzing"):
            prev_attempt = {
                "attempt": sr.get("retry_count", 0),
                "status": sr["status"],
                "ai_analysis": sr.get("ai_analysis"),
                "notes": sr.get("notes"),
                "verified_at": sr.get("verified_at"),
                "manual_override": sr.get("manual_override"),
            }
            history = sr.get("retry_history", [])
            history.append(prev_attempt)
            session["step_results"][i]["retry_history"] = history
            session["step_results"][i]["retry_count"] = sr.get("retry_count", 0) + 1
            break

    # Upload captured image to S3 (keep base64 as fallback)
    s3_url = upload_base64_to_s3(
        step_result.captured_image_base64,
        f"captures/{test_id}/{step_result.step_id}.jpg"
    )

    _update_step_result(session, step_result.step_id, "analyzing", step_result.captured_image_base64, {"status": "analyzing", "message": "AI analysis in progress..."}, step_result.notes)
    for sr in session["step_results"]:
        if sr["step_id"] == step_result.step_id:
            sr["manual_override"] = None
            if s3_url:
                sr["captured_image_url"] = s3_url
            break

    current_step, _, _ = _calculate_session_progress(session, step["step_number"])

    await db.test_sessions.update_one(
        {"id": test_id},
        {"$set": {
            "step_results": session["step_results"],
            "current_step": current_step,
        }}
    )
    
    # Fetch product tolerance config and product type name for AI context
    product = await db.products.find_one({"id": session["product_id"]}, {"_id": 0, "tolerance_config": 1, "name": 1, "product_type_name": 1})
    tolerance_config = (product or {}).get("tolerance_config")
    product_type_name = (product or {}).get("product_type_name") or "Industrial"

    # Run AI analysis in the background
    background_tasks.add_task(
        _run_ai_analysis_background,
        test_id, step_result.step_id, step_result.captured_image_base64,
        step, step_result.notes, tolerance_config, product_type_name
    )
    
    updated = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    return updated

def _extract_ocr_text(step: dict, ai_result: dict) -> Optional[str]:
    """For OCR steps, build a human-readable string of the text the AI read from the label,
    pulled from the analysis 'detected_values'. Returns None for non-OCR steps or when nothing
    was read. The raw values remain available inside ai_analysis.detected_values."""
    if (step or {}).get("cv_task") != "OCR":
        return None
    dv = (ai_result or {}).get("detected_values")
    if isinstance(dv, dict):
        parts = [f"{k}: {v}" for k, v in dv.items() if v not in (None, "", [], {})]
        return "; ".join(parts) if parts else None
    if isinstance(dv, str) and dv.strip():
        return dv.strip()
    return None


async def _run_ai_analysis_background(test_id: str, step_id: str, image_base64: str, step: dict, notes: str, tolerance_config: dict = None, product_type_name: str = "Industrial"):
    """Background task: run Gemini AI analysis with auto-retry on failure."""
    import time as _time

    max_attempts = 2
    for attempt in range(1, max_attempts + 1):
        ai_start = _time.time()
        try:
            reference_images = await db.step_reference_images.find(
                {"step_id": step_id}, {"_id": 0}
            ).to_list(5)

            # Add session context so AI knows unit configuration
            session_ctx = await db.test_sessions.find_one({"id": test_id}, {"sensor_count": 1, "power_supply": 1, "serial_number": 1, "custom_values": 1, "_id": 0})
            step_with_context = {**step}
            if session_ctx:
                sensor_count = session_ctx.get("sensor_count")
                power_supply = session_ctx.get("power_supply")
                step_with_context["_sensor_count"] = sensor_count
                step_with_context["_power_supply"] = power_supply
                step_with_context["_serial_number"] = session_ctx.get("serial_number", "")
                if sensor_count is not None:
                    step_with_context["_channel_info"] = f"This unit has {sensor_count} sensor channel(s). " + (
                        "Single channel = chlorine ONLY. Do not require pH or Turbidity." if int(sensor_count) == 1
                        else f"{sensor_count} channels configured."
                    )
                step_with_context["_power_info"] = f"This unit is configured for {power_supply} power supply." if power_supply else ""
                custom_values = session_ctx.get("custom_values")
                if custom_values:
                    step_with_context["_custom_values"] = custom_values

            if tolerance_config:
                step_with_context["_tolerance_config"] = tolerance_config

            # Resolve conditional expected values based on what the QC engineer selected
            resolved_expected_values = step.get("expected_values")
            conditional_rules = step.get("conditional_expected_values") or []
            custom_values_ctx = session_ctx.get("custom_values") if session_ctx else None
            if conditional_rules and custom_values_ctx:
                for rule in conditional_rules:
                    when_field = rule.get("when_field", "")
                    when_value = str(rule.get("when_value", ""))
                    actual = str(custom_values_ctx.get(when_field, ""))
                    if actual == when_value:
                        if rule.get("expected_values"):
                            resolved_expected_values = rule["expected_values"]
                            step_with_context["expected_values"] = rule["expected_values"]
                        if rule.get("pass_criteria"):
                            step_with_context["pass_criteria"] = rule["pass_criteria"]
                        logger.info(f"[VERIFY][BG] Conditional rule matched: {when_field}={when_value} for step '{step.get('name')}'")
                        break

            ai_result = await analyze_image_with_ai(
                image_base64, step_with_context, resolved_expected_values, reference_images, product_type_name
            )
            ai_elapsed = _time.time() - ai_start

            status = ai_result.get("status", "warning")
            if status == "error":
                if attempt < max_attempts:
                    logger.warning(f"[VERIFY][BG] Attempt {attempt} failed for '{step.get('name')}', retrying...")
                    import asyncio
                    await asyncio.sleep(2)
                    continue
                status = "warning"

            logger.info(f"[VERIFY][BG] Step '{step.get('name')}' for test {test_id[:8]} | attempt={attempt} | ai={ai_elapsed:.1f}s | result={status}")
            if ai_elapsed > 20:
                logger.warning(f"[VERIFY][BG][SLOW] AI took {ai_elapsed:.1f}s for step '{step.get('name')}'")
            break
        except Exception as e:
            ai_elapsed = _time.time() - ai_start
            if attempt < max_attempts:
                logger.warning(f"[VERIFY][BG] Attempt {attempt} error for '{step.get('name')}': {e}, retrying...")
                import asyncio
                await asyncio.sleep(2)
                continue
            logger.error(f"[VERIFY][BG] AI analysis failed for step '{step.get('name')}' after {max_attempts} attempts: {e}")
            status = "warning"
            ai_result = {"status": "warning", "message": f"AI analysis failed after {max_attempts} attempts: {str(e)}", "score": 0}
            break
    
    # For OCR steps, extract the read text into an explicit, stored field so it can be
    # shown in the UI and report and queried directly (kept alongside ai_analysis).
    ocr_text = _extract_ocr_text(step, ai_result)

    # Atomic update of just this step's fields to avoid race conditions
    verified_at = datetime.now(timezone.utc).isoformat()
    await db.test_sessions.update_one(
        {"id": test_id, "step_results.step_id": step_id},
        {"$set": {
            "step_results.$.status": status,
            "step_results.$.ai_analysis": ai_result,
            "step_results.$.ocr_text": ocr_text,
            "step_results.$.verified_at": verified_at
        }}
    )

    # Re-fetch to calculate session progress
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        return

    current_step, final_status, completed_at = _calculate_session_progress(session, step.get("step_number", 1))

    await db.test_sessions.update_one(
        {"id": test_id},
        {"$set": {
            "current_step": current_step,
            "status": final_status,
            "completed_at": completed_at
        }}
    )

@api_router.get("/tests/{test_id}/step-status/{step_id}")
async def get_step_status(test_id: str, step_id: str, user: dict = Depends(get_current_user)):
    """Poll endpoint: check if a step's AI analysis is complete."""
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")
    for sr in session["step_results"]:
        if sr["step_id"] == step_id:
            return {"status": sr["status"], "ai_analysis": sr.get("ai_analysis"), "ocr_text": sr.get("ocr_text"), "ocr_corrected": sr.get("ocr_corrected"), "test": session}
    raise HTTPException(status_code=404, detail="Step result not found")


@api_router.post("/tests/{test_id}/correct-ocr")
async def correct_ocr_result(test_id: str, req: OCRCorrection, user: dict = Depends(get_current_user)):
    """Manually correct a wrongly-read OCR result. Updates the stored reading AND saves the
    correction (image + AI-read value + human value) as a training point for future OCR finetuning."""
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")

    sr = next((s for s in session["step_results"] if s["step_id"] == req.step_id), None)
    if not sr:
        raise HTTPException(status_code=404, detail="Step not found in session")

    original_ocr = sr.get("ocr_text")

    # Update the stored OCR result with the human-verified value
    await db.test_sessions.update_one(
        {"id": test_id, "step_results.step_id": req.step_id},
        {"$set": {
            "step_results.$.ocr_text": req.corrected_text,
            "step_results.$.ocr_corrected": True,
            "step_results.$.ocr_original": original_ocr,
        }}
    )

    # Persist the correction as a training point for future OCR model improvement
    training_id = str(uuid.uuid4())
    captured_b64 = sr.get("captured_image_base64")
    s3_url = None
    if captured_b64:
        s3_url = upload_base64_to_s3(captured_b64, f"ocr-training/{req.step_id}/{training_id}.jpg")
    training_doc = {
        "id": training_id,
        "test_id": test_id,
        "step_id": req.step_id,
        "product_id": session.get("product_id"),
        "product_name": session.get("product_name"),
        "step_name": sr.get("step_name"),
        "image_base64": captured_b64,
        "image_url": s3_url,
        "ai_read_value": original_ocr,
        "corrected_value": req.corrected_text,
        "notes": req.notes,
        "corrected_by": user.get("name"),
        "corrected_by_id": user.get("id"),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.ocr_training_data.insert_one(training_doc)
    logger.info(f"[OCR] Correction saved as training point for step '{sr.get('step_name')}' (test {test_id[:8]}): '{original_ocr}' -> '{req.corrected_text}'")

    return {
        "status": "corrected",
        "ocr_text": req.corrected_text,
        "ai_read_value": original_ocr,
        "training_point_id": training_doc["id"],
    }


@api_router.get("/ocr-training-data")
async def list_ocr_training_data(product_id: Optional[str] = None, include_images: bool = False, user: dict = Depends(require_admin)):
    """List OCR correction training points (admin). These are human-verified labels captured when an
    OCR reading was wrong, usable for finetuning. Images omitted by default to keep the payload small."""
    query = {"product_id": product_id} if product_id else {}
    projection = {"_id": 0} if include_images else {"_id": 0, "image_base64": 0}
    items = await db.ocr_training_data.find(query, projection).sort("created_at", -1).to_list(500)
    return {"count": len(items), "training_data": items}


@api_router.post("/admin/migrate-images-to-s3")
async def migrate_images_to_s3(user: dict = Depends(require_admin)):
    """One-time migration: push all base64 images already in the DB up to S3 and backfill their
    URL fields. Idempotent — skips records that already have an S3 URL. base64 is kept as fallback."""
    if not s3_enabled():
        raise HTTPException(status_code=400, detail="S3 is not configured (missing S3_ACCESS_KEY / S3_SECRET_KEY).")

    report = {"reference_images": 0, "step_inline": 0, "captured": 0, "ocr_training": 0, "failures": 0}

    # 1. step_reference_images
    async for ref in db.step_reference_images.find(
        {"image_base64": {"$ne": None}, "image_url": {"$in": [None, ""]}}, {"_id": 0, "id": 1, "step_id": 1, "image_base64": 1}
    ):
        url = upload_base64_to_s3(ref["image_base64"], f"references/{ref.get('step_id')}/{ref['id']}.jpg")
        if url:
            await db.step_reference_images.update_one({"id": ref["id"]}, {"$set": {"image_url": url}})
            report["reference_images"] += 1
        else:
            report["failures"] += 1

    # 2. verification_steps inline reference_image_base64
    async for step in db.verification_steps.find(
        {"reference_image_base64": {"$ne": None}, "reference_image_url": {"$in": [None, ""]}}, {"_id": 0, "id": 1, "reference_image_base64": 1}
    ):
        url = upload_base64_to_s3(step["reference_image_base64"], f"step-references/{step['id']}.jpg")
        if url:
            await db.verification_steps.update_one({"id": step["id"]}, {"$set": {"reference_image_url": url}})
            report["step_inline"] += 1
        else:
            report["failures"] += 1

    # 3. test_sessions step_results captured images
    async for sess in db.test_sessions.find(
        {"step_results.captured_image_base64": {"$ne": None}}, {"_id": 0, "id": 1, "step_results": 1}
    ):
        for sr in sess.get("step_results", []):
            b64 = sr.get("captured_image_base64")
            if not b64 or sr.get("captured_image_url"):
                continue
            url = upload_base64_to_s3(b64, f"captured/{sess['id']}/{sr.get('step_id')}.jpg")
            if url:
                await db.test_sessions.update_one(
                    {"id": sess["id"], "step_results.step_id": sr.get("step_id")},
                    {"$set": {"step_results.$.captured_image_url": url}}
                )
                report["captured"] += 1
            else:
                report["failures"] += 1

    # 4. ocr_training_data
    async for td in db.ocr_training_data.find(
        {"image_base64": {"$ne": None}, "image_url": {"$in": [None, ""]}}, {"_id": 0, "id": 1, "step_id": 1, "image_base64": 1}
    ):
        url = upload_base64_to_s3(td["image_base64"], f"ocr-training/{td.get('step_id')}/{td['id']}.jpg")
        if url:
            await db.ocr_training_data.update_one({"id": td["id"]}, {"$set": {"image_url": url}})
            report["ocr_training"] += 1
        else:
            report["failures"] += 1

    total = report["reference_images"] + report["step_inline"] + report["captured"] + report["ocr_training"]
    logger.info(f"[S3-MIGRATE] Migrated {total} images to S3: {report}")
    return {"message": f"Migrated {total} images to S3", "details": report}


@api_router.post("/admin/copy-finetuning")
async def copy_finetuning_images(user: dict = Depends(require_admin)):
    """Copy reference images from Product 1 (WQA-3000) to Product 2 (JJM-UP) for matching steps.
    Skips steps that already have reference images on Product 2. Safe to run multiple times."""
    product_1 = await db.products.find_one({"name": {"$regex": "Water Quality Analyzer"}}, {"_id": 0, "id": 1, "name": 1})
    product_2 = await db.products.find_one({"name": {"$regex": "Chlorine & Turbidity Analyzer"}}, {"_id": 0, "id": 1, "name": 1})
    if not product_1:
        raise HTTPException(status_code=404, detail="Product 1 (Water Quality Analyzer) not found. Run /api/seed first.")
    if not product_2:
        raise HTTPException(status_code=404, detail="Product 2 (Chlorine & Turbidity Analyzer) not found. Run /api/seed-product-2 first.")

    # Product 1 step_number -> Product 2 step_number
    mirror_map = {1: 1, 2: 2, 3: 3, 4: 5, 5: 12, 6: 13, 7: 14, 8: 15, 9: 17, 10: 18, 12: 19, 13: 20, 14: 21}

    p1_steps = await db.verification_steps.find({"product_id": product_1["id"]}, {"_id": 0}).to_list(100)
    p2_steps = await db.verification_steps.find({"product_id": product_2["id"]}, {"_id": 0}).to_list(100)
    p1_by_num = {s["step_number"]: s for s in p1_steps}
    p2_by_num = {s["step_number"]: s for s in p2_steps}

    copied = []
    for p1_num, p2_num in mirror_map.items():
        src = p1_by_num.get(p1_num)
        dst = p2_by_num.get(p2_num)
        if not src or not dst:
            continue

        # Copy inline reference_image_base64 / reference_image_url if dst doesn't have one
        inline_update = {}
        if src.get("reference_image_base64") and not dst.get("reference_image_base64"):
            inline_update["reference_image_base64"] = src["reference_image_base64"]
        if src.get("reference_image_url") and not dst.get("reference_image_url"):
            inline_update["reference_image_url"] = src["reference_image_url"]
        if inline_update:
            await db.verification_steps.update_one({"id": dst["id"]}, {"$set": inline_update})

        # Copy gallery reference images (skip if dst step already has gallery images)
        existing_count = await db.step_reference_images.count_documents({"step_id": dst["id"]})
        if existing_count > 0:
            continue
        gallery = await db.step_reference_images.find({"step_id": src["id"]}, {"_id": 0}).to_list(50)
        gallery_copied = 0
        for ref in gallery:
            new_ref = {
                **ref,
                "id": str(uuid.uuid4()),
                "step_id": dst["id"],
                "mirrored_from_step_id": src["id"],
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            await db.step_reference_images.insert_one(new_ref)
            gallery_copied += 1
        if gallery_copied or inline_update:
            copied.append({
                "p1_step": f"{p1_num} ({src.get('name')})",
                "p2_step": f"{p2_num} ({dst.get('name')})",
                "gallery_images": gallery_copied,
                "inline_copied": bool(inline_update),
            })

    return {
        "message": f"Copied finetuning images for {len(copied)} steps from {product_1['name']} to {product_2['name']}",
        "steps_copied": copied,
        "steps_to_train_separately": [4, 6, 7, 8, 9, 10, 11, 16],
    }


class ReAnalyzeRequest(BaseModel):
    step_id: str

@api_router.post("/tests/{test_id}/re-analyze")
async def re_analyze_step(test_id: str, req: ReAnalyzeRequest, background_tasks: BackgroundTasks, user: dict = Depends(get_current_user)):
    """Re-analyze an existing captured image with current AI settings and step descriptions."""
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")

    # Find the step result with the captured image
    sr = next((s for s in session["step_results"] if s["step_id"] == req.step_id), None)
    if not sr:
        raise HTTPException(status_code=404, detail="Step not found in session")

    image_base64 = sr.get("captured_image_base64")
    if not image_base64:
        raise HTTPException(status_code=400, detail="No captured image found for this step. Capture a photo first.")

    step = await db.verification_steps.find_one({"id": req.step_id}, {"_id": 0})
    if not step:
        raise HTTPException(status_code=404, detail="Step definition not found")

    # Save current result to retry history
    for i, s in enumerate(session["step_results"]):
        if s["step_id"] == req.step_id and s["status"] not in ("pending", "analyzing"):
            prev = {
                "attempt": s.get("retry_count", 0),
                "status": s["status"],
                "ai_analysis": s.get("ai_analysis"),
                "notes": s.get("notes"),
                "verified_at": s.get("verified_at"),
                "manual_override": s.get("manual_override"),
            }
            history = s.get("retry_history", [])
            history.append(prev)
            session["step_results"][i]["retry_history"] = history
            session["step_results"][i]["retry_count"] = s.get("retry_count", 0) + 1
            break

    # Mark as analyzing
    _update_step_result(session, req.step_id, "analyzing", image_base64, {"status": "analyzing", "message": "Re-analyzing with updated AI settings..."}, sr.get("notes"))
    for s in session["step_results"]:
        if s["step_id"] == req.step_id:
            s["manual_override"] = None
            break

    await db.test_sessions.update_one(
        {"id": test_id},
        {"$set": {"step_results": session["step_results"]}}
    )

    # Fetch tolerance config and product type name
    product = await db.products.find_one({"id": session["product_id"]}, {"_id": 0, "tolerance_config": 1, "product_type_name": 1})
    tolerance_config = (product or {}).get("tolerance_config")
    product_type_name = (product or {}).get("product_type_name") or "Industrial"

    # Run AI in background with the SAME image but UPDATED step description
    background_tasks.add_task(
        _run_ai_analysis_background,
        test_id, req.step_id, image_base64, step, sr.get("notes"), tolerance_config, product_type_name
    )

    updated = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    return updated

@api_router.post("/tests/{test_id}/manual-override")
async def manual_override_step(test_id: str, override: ManualOverride, user: dict = Depends(get_current_user)):
    """Manually accept or reject a step with comments."""
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")

    if override.action not in ("accept", "reject"):
        raise HTTPException(status_code=400, detail="Action must be 'accept' or 'reject'")

    status = "pass" if override.action == "accept" else "fail"
    override_doc = {
        "action": override.action,
        "comments": override.comments,
        "overridden_by": user["name"],
        "overridden_at": datetime.now(timezone.utc).isoformat()
    }

    await db.test_sessions.update_one(
        {"id": test_id, "step_results.step_id": override.step_id},
        {"$set": {
            "step_results.$.status": status,
            "step_results.$.manual_override": override_doc,
            "step_results.$.verified_at": datetime.now(timezone.utc).isoformat()
        }}
    )

    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    step_num = next((sr["step_number"] for sr in session["step_results"] if sr["step_id"] == override.step_id), 1)
    current_step, final_status, completed_at = _calculate_session_progress(session, step_num)
    await db.test_sessions.update_one(
        {"id": test_id},
        {"$set": {"current_step": current_step, "status": final_status, "completed_at": completed_at}}
    )

    updated = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    return updated

@api_router.post("/tests/{test_id}/skip-step")
async def skip_step(test_id: str, skip: StepSkip, user: dict = Depends(get_current_user)):
    """Skip a step with a documented reason."""
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")

    await db.test_sessions.update_one(
        {"id": test_id, "step_results.step_id": skip.step_id},
        {"$set": {
            "step_results.$.status": "skipped",
            "step_results.$.skipped": True,
            "step_results.$.skip_reason": skip.reason,
            "step_results.$.verified_at": datetime.now(timezone.utc).isoformat(),
            "step_results.$.manual_override": {
                "action": "skip",
                "comments": skip.reason,
                "overridden_by": user["name"],
                "overridden_at": datetime.now(timezone.utc).isoformat()
            }
        }}
    )

    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    step_num = next((sr["step_number"] for sr in session["step_results"] if sr["step_id"] == skip.step_id), 1)
    current_step, final_status, completed_at = _calculate_session_progress(session, step_num)
    await db.test_sessions.update_one(
        {"id": test_id},
        {"$set": {"current_step": current_step, "status": final_status, "completed_at": completed_at}}
    )

    updated = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    return updated

@api_router.get("/analytics/failure-trends")
async def get_failure_trends(days: int = 30, product_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    """Step-level failure trends over time."""
    from collections import defaultdict
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    query = {"started_at": {"$gte": cutoff}}
    if product_id:
        query["product_id"] = product_id

    sessions = await db.test_sessions.find(query, {"_id": 0, "step_results": 1, "started_at": 1, "product_name": 1}).to_list(5000)

    step_stats = defaultdict(lambda: {"total": 0, "pass": 0, "fail": 0, "warning": 0, "skipped": 0, "trend": defaultdict(lambda: {"pass": 0, "fail": 0})})
    for sess in sessions:
        week = sess["started_at"][:10]
        for sr in sess.get("step_results", []):
            name = sr["step_name"]
            step_stats[name]["total"] += 1
            st = sr["status"]
            if st in ("pass", "fail", "warning", "skipped"):
                step_stats[name][st] += 1
            step_stats[name]["trend"][week][st if st in ("pass", "fail") else "pass"] += 1

    results = []
    for name, stats in step_stats.items():
        fail_rate = round(stats["fail"] / stats["total"] * 100, 1) if stats["total"] > 0 else 0
        trend = [{"date": d, **counts} for d, counts in sorted(stats["trend"].items())]
        results.append({
            "step_name": name,
            "total": stats["total"],
            "pass": stats["pass"],
            "fail": stats["fail"],
            "warning": stats["warning"],
            "skipped": stats["skipped"],
            "fail_rate": fail_rate,
            "trend": trend[-14:]
        })
    results.sort(key=lambda x: -x["fail_rate"])
    return results

@api_router.get("/analytics/retry-history")
async def get_retry_analytics(product_id: Optional[str] = None, days: int = 30, user: dict = Depends(get_current_user)):
    """Retry history aggregated per step — shows which steps need the most retries."""
    from collections import defaultdict
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    query = {"started_at": {"$gte": cutoff}}
    if product_id:
        query["product_id"] = product_id

    sessions = await db.test_sessions.find(query, {"_id": 0, "step_results": 1, "product_name": 1, "product_id": 1, "serial_number": 1}).to_list(5000)

    step_retries = defaultdict(lambda: {"total_tests": 0, "total_retries": 0, "max_retries": 0, "tests_with_retries": 0, "recent": []})

    for sess in sessions:
        for sr in sess.get("step_results", []):
            name = sr["step_name"]
            rc = sr.get("retry_count", 0)
            step_retries[name]["total_tests"] += 1
            step_retries[name]["total_retries"] += rc
            if rc > step_retries[name]["max_retries"]:
                step_retries[name]["max_retries"] = rc
            if rc > 0:
                step_retries[name]["tests_with_retries"] += 1
                if len(step_retries[name]["recent"]) < 5:
                    step_retries[name]["recent"].append({
                        "serial": sess.get("serial_number", ""),
                        "product": sess.get("product_name", ""),
                        "retries": rc,
                        "final_status": sr["status"],
                    })

    results = []
    for name, data in step_retries.items():
        retry_rate = round(data["tests_with_retries"] / max(data["total_tests"], 1) * 100, 1)
        avg_retries = round(data["total_retries"] / max(data["tests_with_retries"], 1), 1) if data["tests_with_retries"] > 0 else 0
        results.append({
            "step_name": name,
            "total_tests": data["total_tests"],
            "tests_with_retries": data["tests_with_retries"],
            "retry_rate": retry_rate,
            "total_retries": data["total_retries"],
            "avg_retries_when_retried": avg_retries,
            "max_retries": data["max_retries"],
            "recent_retries": data["recent"]
        })
    results.sort(key=lambda x: -x["retry_rate"])
    return results

@api_router.get("/analytics/confidence-distribution")
async def get_confidence_distribution(days: int = 30, product_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    """AI confidence score distribution across all verified steps."""
    from collections import defaultdict
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    query = {"started_at": {"$gte": cutoff}}
    if product_id:
        query["product_id"] = product_id

    sessions = await db.test_sessions.find(query, {"_id": 0, "step_results": 1, "product_name": 1}).to_list(5000)

    # Overall distribution buckets
    buckets = {"0-20": 0, "21-40": 0, "41-60": 0, "61-80": 0, "81-90": 0, "91-95": 0, "96-100": 0}
    per_step = defaultdict(lambda: {"scores": [], "pass": 0, "fail": 0, "warning": 0, "total": 0})
    all_scores = []

    for sess in sessions:
        for sr in sess.get("step_results", []):
            ai = (sr.get("ai_analysis") or {})
            confidence = ai.get("confidence")
            if confidence is None:
                continue
            confidence = float(confidence)
            all_scores.append(confidence)

            # Bucket
            if confidence <= 20: buckets["0-20"] += 1
            elif confidence <= 40: buckets["21-40"] += 1
            elif confidence <= 60: buckets["41-60"] += 1
            elif confidence <= 80: buckets["61-80"] += 1
            elif confidence <= 90: buckets["81-90"] += 1
            elif confidence <= 95: buckets["91-95"] += 1
            else: buckets["96-100"] += 1

            # Per step
            name = sr["step_name"]
            per_step[name]["scores"].append(confidence)
            per_step[name]["total"] += 1
            st = sr["status"]
            if st in ("pass", "fail", "warning"):
                per_step[name][st] += 1

    # Build per-step summary
    step_confidence = []
    for name, data in per_step.items():
        scores = data["scores"]
        if not scores:
            continue
        step_confidence.append({
            "step_name": name,
            "avg_confidence": round(sum(scores) / len(scores), 1),
            "min_confidence": round(min(scores), 1),
            "max_confidence": round(max(scores), 1),
            "median_confidence": round(sorted(scores)[len(scores) // 2], 1),
            "total": data["total"],
            "pass": data["pass"],
            "fail": data["fail"],
            "warning": data["warning"],
            "low_confidence_count": sum(1 for s in scores if s < 60),
            "needs_more_references": sum(1 for s in scores if s < 70) > len(scores) * 0.3
        })
    step_confidence.sort(key=lambda x: x["avg_confidence"])

    avg_overall = round(sum(all_scores) / len(all_scores), 1) if all_scores else 0
    distribution = [{"range": k, "count": v} for k, v in buckets.items()]

    return {
        "total_verifications": len(all_scores),
        "avg_confidence": avg_overall,
        "distribution": distribution,
        "per_step": step_confidence,
        "steps_needing_references": [s["step_name"] for s in step_confidence if s.get("needs_more_references")]
    }

@api_router.get("/analytics/export-excel")
async def export_analytics_excel(user: dict = Depends(get_current_user)):
    """Export all test session data as Excel."""
    import openpyxl
    from io import BytesIO

    sessions = await db.test_sessions.find({}, {"_id": 0, "step_results.captured_image_base64": 0}).sort("started_at", -1).to_list(5000)

    wb = openpyxl.Workbook()

    # Sheet 1: Test Summary
    ws = wb.active
    ws.title = "Test Summary"
    ws.append(["Test ID", "Product", "Serial Number", "Status", "Tester", "Started", "Completed", "Total Steps", "Passed", "Failed", "Skipped", "Pass Rate"])
    for s in sessions:
        results = s.get("step_results", [])
        p = sum(1 for r in results if r["status"] == "pass")
        f = sum(1 for r in results if r["status"] == "fail")
        sk = sum(1 for r in results if r.get("status") == "skipped")
        total = len(results)
        rate = round(p / total * 100, 1) if total > 0 else 0
        ws.append([
            s["id"][:12], s.get("product_name", ""), s.get("serial_number", ""),
            s["status"], s.get("tester_name", ""),
            s.get("started_at", "")[:19], (s.get("completed_at") or "")[:19],
            total, p, f, sk, rate
        ])

    # Sheet 2: Step Details
    ws2 = wb.create_sheet("Step Details")
    ws2.append(["Test ID", "Serial", "Step #", "Step Name", "Status", "Confidence", "AI Summary", "Manual Override", "Retries", "Skip Reason", "Verified At"])
    for s in sessions:
        for sr in s.get("step_results", []):
            ai = (sr.get("ai_analysis") or {})
            mo = sr.get("manual_override")
            ws2.append([
                s["id"][:12], s.get("serial_number", ""),
                sr["step_number"], sr["step_name"], sr["status"],
                ai.get("confidence", ""), (ai.get("summary") or "")[:100],
                f"{mo['action']}: {mo['comments']}" if mo else "",
                sr.get("retry_count", 0),
                sr.get("skip_reason") or "",
                (sr.get("verified_at") or "")[:19]
            ])

    # Sheet 3: Failure Trends
    ws3 = wb.create_sheet("Step Pass Rates")
    ws3.append(["Step Name", "Total Verifications", "Pass", "Fail", "Warning", "Skipped", "Fail Rate %"])
    from collections import defaultdict
    step_agg = defaultdict(lambda: {"total": 0, "pass": 0, "fail": 0, "warning": 0, "skipped": 0})
    for s in sessions:
        for sr in s.get("step_results", []):
            name = sr["step_name"]
            step_agg[name]["total"] += 1
            st = sr["status"]
            if st in step_agg[name]:
                step_agg[name][st] += 1
    for name, stats in sorted(step_agg.items(), key=lambda x: -x[1]["fail"]):
        fr = round(stats["fail"] / stats["total"] * 100, 1) if stats["total"] > 0 else 0
        ws3.append([name, stats["total"], stats["pass"], stats["fail"], stats["warning"], stats["skipped"], fr])

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)

    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=verifypro_export.xlsx"}
    )

@api_router.post("/tests/{test_id}/complete")
async def complete_test(test_id: str, user: dict = Depends(get_current_user)):
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")

    # Mandatory-step gate: certain steps (e.g. controller part label, tag plate OCR)
    # MUST pass before a test can be finalized. Look up the product's mandatory steps
    # and block completion if any has not passed.
    mandatory_steps = await db.verification_steps.find(
        {"product_id": session["product_id"], "mandatory": True}, {"_id": 0}
    ).to_list(100)
    if mandatory_steps:
        status_by_step = {sr["step_id"]: sr["status"] for sr in session["step_results"]}
        unmet = [
            s for s in mandatory_steps
            if status_by_step.get(s["id"]) not in ("pass", "skipped")
        ]
        if unmet:
            names = ", ".join(f"Step {s['step_number']} ({s['name']})" for s in sorted(unmet, key=lambda x: x["step_number"]))
            raise HTTPException(
                status_code=400,
                detail=f"Cannot complete test: mandatory verification not passed — {names}. "
                       f"The required label/tag must be photographed and read successfully (readable and on-pattern) before this test can be finalized."
            )

    # Calculate final status
    passed_count = sum(1 for sr in session["step_results"] if sr["status"] in ("pass", "skipped"))
    final_status = "passed" if passed_count == session["total_steps"] else "failed"
    
    await db.test_sessions.update_one(
        {"id": test_id},
        {"$set": {
            "status": final_status,
            "completed_at": datetime.now(timezone.utc).isoformat()
        }}
    )
    
    updated = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    return updated

# ==================== ANALYTICS ENDPOINTS ====================

def _aggregate_tests_by_date(all_tests):
    from collections import defaultdict
    tests_by_date = defaultdict(lambda: {"passed": 0, "failed": 0, "in_progress": 0})
    for t in all_tests:
        dt = t["started_at"][:10]
        tests_by_date[dt][t["status"]] += 1
    return [{"date": d, **counts} for d, counts in sorted(tests_by_date.items(), reverse=True)[:7]]


def _aggregate_tests_by_product(all_tests):
    from collections import defaultdict
    tests_by_product = defaultdict(lambda: {"total": 0, "passed": 0, "failed": 0})
    for t in all_tests:
        prod_name = t["product_name"]
        tests_by_product[prod_name]["total"] += 1
        if t["status"] == "passed":
            tests_by_product[prod_name]["passed"] += 1
        elif t["status"] == "failed":
            tests_by_product[prod_name]["failed"] += 1
    return [{"product": pn, **counts} for pn, counts in tests_by_product.items()]


def _aggregate_failures_by_step(all_tests):
    from collections import defaultdict
    step_failures = defaultdict(int)
    for t in all_tests:
        for sr in t.get("step_results", []):
            if sr["status"] == "fail":
                step_failures[sr["step_name"]] += 1
    return [{"step": name, "failures": count} for name, count in sorted(step_failures.items(), key=lambda x: -x[1])[:10]]


@api_router.get("/analytics", response_model=AnalyticsResponse)
async def get_analytics(user: dict = Depends(get_current_user)):
    all_tests = await db.test_sessions.find({}, {"_id": 0, "step_results.captured_image_base64": 0, "step_results.retry_history": 0}).to_list(5000)
    
    total = len(all_tests)
    passed = sum(1 for t in all_tests if t["status"] == "passed")
    failed = sum(1 for t in all_tests if t["status"] == "failed")
    pass_rate = (passed / total * 100) if total > 0 else 0
    
    return AnalyticsResponse(
        total_tests=total,
        passed_tests=passed,
        failed_tests=failed,
        pass_rate=round(pass_rate, 1),
        tests_by_date=_aggregate_tests_by_date(all_tests),
        tests_by_product=_aggregate_tests_by_product(all_tests),
        failure_by_step=_aggregate_failures_by_step(all_tests)
    )

# ==================== SEED DATA ENDPOINT ====================

@api_router.post("/init")
async def init_admin_users():
    """Initialize admin users — only works if no admin users exist yet."""
    existing_admin = await db.users.count_documents({"role": {"$in": ["admin", "superadmin"]}})
    if existing_admin > 0:
        return {"message": "Admin users already exist. Use admin panel to manage users."}
    created = []
    
    # Check/Create superadmin
    existing_superadmin = await db.users.find_one({"email": "superadmin@axisindia.in"})
    if not existing_superadmin:
        superadmin_doc = {
            "id": str(uuid.uuid4()),
            "email": "superadmin@axisindia.in",
            "password": hash_password("admin123"),
            "name": "Super Administrator",
            "role": "superadmin",
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        await db.users.insert_one(superadmin_doc)
        created.append({"email": "superadmin@axisindia.in", "role": "superadmin"})
    
    # Check/Create admin
    existing_admin = await db.users.find_one({"email": "admin@axisindia.in"})
    if not existing_admin:
        admin_doc = {
            "id": str(uuid.uuid4()),
            "email": "admin@axisindia.in",
            "password": hash_password("admin123"),
            "name": "System Administrator",
            "role": "admin",
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        await db.users.insert_one(admin_doc)
        created.append({"email": "admin@axisindia.in", "role": "admin"})
    
    if created:
        return {"message": f"Created {len(created)} admin user(s)", "users": created}
    return {"message": "Admin users already exist"}

@api_router.post("/seed")
async def seed_data_endpoint(force: bool = False):
    return await seed_data(force)

async def seed_data(force: bool = False):
    """Create sample data for testing"""
    
    # Check if data already exists
    existing_products = await db.products.count_documents({})
    if existing_products > 0 and not force:
        return {"message": "Data already seeded. Use ?force=true to reseed."}
    
    if force and existing_products > 0:
        # Clear existing seed data (keep users)
        await db.products.delete_many({})
        await db.product_types.delete_many({})
        await db.verification_steps.delete_many({})
        await db.phases.delete_many({})
        await db.test_sessions.delete_many({})
        await db.step_reference_images.delete_many({})
        await db.parameters.delete_many({})
        logger.info("[SEED] Cleared existing data for reseed")
    
    # Upsert users (avoids duplicates on reseed)
    seeded_users = {}
    for user_doc in [
        {"email": "superadmin@axisindia.in", "password": hash_password("admin123"), "name": "Super Administrator", "role": "superadmin"},
        {"email": "admin@axisindia.in", "password": hash_password("admin123"), "name": "System Admin", "role": "admin"},
        {"email": "test_qc@axisindia.in", "password": hash_password("admin123"), "name": "Quality Engineer", "role": "quality_engineer"},
    ]:
        existing = await db.users.find_one({"email": user_doc["email"]}, {"_id": 0})
        if existing:
            seeded_users[user_doc["role"]] = existing["id"]
        else:
            user_doc["id"] = str(uuid.uuid4())
            user_doc["created_at"] = datetime.now(timezone.utc).isoformat()
            await db.users.insert_one(user_doc)
            seeded_users[user_doc["role"]] = user_doc["id"]
    admin_user_id = seeded_users.get("admin", "")
    
    # Create Default Phases
    phase_1_id = str(uuid.uuid4())
    phase_1_doc = {
        "id": phase_1_id,
        "name": "Configuration & Physical Setup",
        "code": "configuration",
        "description": "Initial configuration verification and physical inspection of the product assembly",
        "color": "#3b82f6",  # Blue
        "icon": "settings",
        "order": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": admin_user_id
    }
    await db.phases.insert_one(phase_1_doc)
    
    phase_2_id = str(uuid.uuid4())
    phase_2_doc = {
        "id": phase_2_id,
        "name": "Precision Wiring",
        "code": "wiring",
        "description": "Verification of all electrical connections, cable routing, and terminal integrity",
        "color": "#f59e0b",  # Amber
        "icon": "cable",
        "order": 2,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": admin_user_id
    }
    await db.phases.insert_one(phase_2_doc)
    
    phase_3_id = str(uuid.uuid4())
    phase_3_doc = {
        "id": phase_3_id,
        "name": "Functional, Display & Data Sync",
        "code": "functional",
        "description": "Power-on testing, display verification, sensor calibration, and data synchronization",
        "color": "#10b981",  # Emerald
        "icon": "activity",
        "order": 3,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": admin_user_id
    }
    await db.phases.insert_one(phase_3_doc)
    
    # Create Product Types
    water_type_id = str(uuid.uuid4())
    water_type_doc = {
        "id": water_type_id,
        "name": "Water Analyzer",
        "code": "water_analyzer",
        "description": "Water quality monitoring and analysis equipment",
        "icon": "droplets",
        "default_sensor_options": [1, 2, 3],
        "default_power_options": ["24W DC", "230W AC"],
        "default_phases": ["phase_1", "phase_2", "phase_3"],
        "report_template": {
            "title": "Water Analyser System Inspection Report",
            "company": "AXIS SOLUTIONS LIMITED",
            "sections": [
                {
                    "key": "mechanical",
                    "title": "Section A - Mechanical Details & Test",
                    "rows": [
                        {"particulars": "Arrangement of Components", "observationType": "symbol"},
                        {"particulars": "Controller Number", "observationType": "text"},
                        {"particulars": "Sensor Number", "observationType": "text"},
                        {"particulars": "Tag Plate Number", "observationType": "text"},
                    ]
                },
                {
                    "key": "electrical",
                    "title": "Section B - Electrical Details & Test",
                    "rows": [
                        {"particulars": "Power Supply (input & output: 24V And 230V)", "observationType": "symbol"},
                        {"particulars": "Power On Check (Date and version)", "observationType": "text"},
                    ]
                },
                {
                    "key": "technical",
                    "title": "Section C - Technical Requirements",
                    "rows": [
                        {"particulars": "Channel (single or dual)", "observationType": "text"},
                        {"particulars": "Sensors / Electrodes (pH, chlorine, turbidity)", "observationType": "symbol"},
                        {"particulars": "Outputs (1) 4-20 mA", "observationType": "symbol"},
                        {"particulars": "Outputs (1) RS485", "observationType": "symbol"},
                        {"particulars": "Check Chlorine, pH, and Turbidity in low and high Reading", "observationType": "symbol"},
                    ]
                },
                {
                    "key": "packing",
                    "title": "Section D - Packing Stage Checkpoints",
                    "rows": [
                        {"particulars": "Visual Finish", "observationType": "packing"},
                        {"particulars": "Cleaning", "observationType": "packing"},
                        {"particulars": "Touch Up", "observationType": "touchup"},
                        {"particulars": "Sensor/Electrode Cleaning Kit", "observationType": "inclusion"},
                        {"particulars": "Sensor/Electrode Packing", "observationType": "inclusion"},
                    ]
                }
            ]
        },
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": admin_user_id
    }
    await db.product_types.insert_one(water_type_doc)
    
    gas_type_id = str(uuid.uuid4())
    gas_type_doc = {
        "id": gas_type_id,
        "name": "Gas Analyzer",
        "code": "gas_analyzer",
        "description": "Gas detection and analysis equipment",
        "icon": "flame",
        "default_sensor_options": [1, 2, 4],
        "default_power_options": ["12W DC", "24W DC", "230W AC"],
        "default_phases": ["phase_1", "phase_2", "phase_3"],
        "report_template": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": admin_user_id
    }
    await db.product_types.insert_one(gas_type_doc)
    
    pressure_type_id = str(uuid.uuid4())
    pressure_type_doc = {
        "id": pressure_type_id,
        "name": "Pressure Analyzer",
        "code": "pressure_analyzer",
        "description": "Pressure monitoring and calibration equipment",
        "icon": "gauge",
        "default_sensor_options": [1, 2],
        "default_power_options": ["24W DC", "48W DC"],
        "default_phases": ["phase_1", "phase_2", "phase_3"],
        "report_template": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": admin_user_id
    }
    await db.product_types.insert_one(pressure_type_doc)
    
    # Create Water Analyzer product
    product_id = str(uuid.uuid4())
    product_doc = {
        "id": product_id,
        "name": "Water Quality Analyzer WQA-3000",
        "description": "Multi-parameter water quality analyzer with chlorine, pH, and turbidity sensors",
        "product_type_id": water_type_id,
        "product_type": "water_analyzer",
        "product_type_name": "Water Analyzer",
        "sensor_options": [1, 2, 3],
        "power_options": ["24W DC", "230W AC"],
        "tolerance_config": {
            "defect_sensitivity": "normal",
            "ocr_match_mode": "format_only",
            "assembly_check": "strict",
            "flow_threshold_lph": 20,
            "ma_tolerance": 0.1,
            "calibration_tolerance_percent": 5,
            "custom_rules": "For single-channel units, only verify chlorine. Ignore dust and fingerprints on enclosure."
        },
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": admin_user_id
    }
    await db.products.insert_one(product_doc)
    
    # Create 15 verification steps with phase_id references
    steps_data = [
        # Phase 1: Configuration & Physical Setup
        {"step_number": 1, "name": "Arrangement of Components", "description": "Verify ALL required internal components are INSTALLED IN THEIR CORRECT POSITIONS — not just present in the photo. A component sitting on top of the enclosure, lying beside the box, or placed on a table is NOT installed. Each component must be MOUNTED/FASTENED in its designated location: (1) Controller/PCB — MOUNTED on DIN rail with screws, not resting on it, (2) Rotameter — INSTALLED vertically in its bracket, (3) Flow cell — MOUNTED in its bracket with sensor port accessible, (4) Circuit breaker — CLIPPED onto DIN rail, (5) Power supply — FASTENED to mounting plate, (6) Terminal blocks — SCREWED to DIN rail, (7) Plumbing — ALL connections TIGHT. FAIL if any component is just placed/resting but not properly mounted, or if any component is outside the enclosure.", "phase": "phase_1", "phase_id": phase_1_id, "cv_task": "Classification", "pass_criteria": "ALL listed components must be present and correctly positioned. FAIL if any component is missing or misplaced. Accept any orientation", "expected_values": {"layout_correct": True}, "report_mapping": {"section": "mechanical", "row_index": 0}},
        {"step_number": 2, "name": "Check Controller Number", "description": "Read the controller serial/model number printed on the main PCB or label. The photo must show the controller INSTALLED inside the equipment panel. Report the number you read. The number may appear at any angle. IMPORTANT: Each unit has a UNIQUE serial number — do not compare against reference image numbers, just verify the number is readable and the controller is installed", "phase": "phase_1", "phase_id": phase_1_id, "cv_task": "OCR", "pass_criteria": "Controller number is readable. Accept any image orientation", "expected_values": {"controller_number_match": True}, "report_mapping": {"section": "mechanical", "row_index": 1}},
        {"step_number": 3, "name": "Chlorine Sensor", "description": "Verify the chlorine sensor AND its plumbing connections: (1) Sensor probe PHYSICALLY ASSEMBLED INTO the flow cell housing — not held in hand. (2) ALL inlet/outlet pipes CONNECTED to the flow cell fittings — no loose or disconnected tubes. If any white tube is hanging free or not pushed into its fitting, FAIL. (3) Flow cell clamp bracket secure — not just held in hand or lying on the table. The sensor must be INSERTED and MOUNTED in its designated port inside the equipment. FAIL if the sensor is shown outside the equipment, held in hand, or not installed. PASS only if the sensor is visibly installed in the flow cell with connector seated. Accept any image orientation", "phase": "phase_1", "phase_id": phase_1_id, "cv_task": "Object Detection", "pass_criteria": "Sensor MUST be physically installed IN the flow cell housing inside the equipment. FAIL if sensor is held in hand, lying on table, or not assembled. PASS only when mounted in position", "expected_values": {"sensor_present": True, "connector_seated": True}, "report_mapping": {"section": "technical", "row_index": 1}},
        {"step_number": 4, "name": "Check Sensor Number", "description": "Read the sensor serial number from the sensor body label. The sensor must be INSTALLED in the equipment (in the flow cell or port) — not held loose. Verify the number is readable. Accept any image orientation", "phase": "phase_1", "phase_id": phase_1_id, "cv_task": "OCR", "pass_criteria": "Sensor serial number is readable. Accept any image orientation", "expected_values": {"sensor_number_match": True}, "report_mapping": {"section": "mechanical", "row_index": 2}},
        # Phase 2: Precision Wiring & Tag Verification
        {"step_number": 5, "name": "Check Tag Plate Number & Model Number", "description": "Read the tag plate on the unit showing model number, serial number, and manufacturing date. Verify: (1) Tag plate is FIRMLY ATTACHED (not loose, peeling, or crooked), (2) All text is legible and not faded, (3) No damage to the tag plate. FAIL if tag plate is missing, loose, or unreadable", "phase": "phase_2", "phase_id": phase_2_id, "cv_task": "OCR", "pass_criteria": "Tag plate model number and serial number are readable", "expected_values": {"tag_plate_match": True}, "report_mapping": {"section": "mechanical", "row_index": 3}},
        {"step_number": 6, "name": "Check Wiring Connection", "description": "Inspect all internal wiring: (1) Wire colors match wiring diagram (Red/VCC, Black/GND, Green-Yellow/Earth), (2) All wire ends have ferrules crimped, (3) Terminals are properly tightened — no loose connections, (4) No exposed copper or loose strands, (5) Cables routed neatly through correct glands, (6) No cable ties missing or broken", "phase": "phase_2", "phase_id": phase_2_id, "cv_task": "Color Segmentation", "pass_criteria": "All wires correctly colored, routed, and terminated", "expected_values": {"wiring_correct": True, "no_loose_strands": True}, "report_mapping": {"section": "electrical", "row_index": 0}},
        {"step_number": 7, "name": "Display - Controller Version, Date & Time", "description": "Power on the unit and check the LCD display. Check THREE things: (1) Firmware version — read the version number (e.g., S.V. 4.2.0) and report it. PASS if readable. (2) Date — must show TODAY's date in correct format. Do NOT compare against reference image dates — those are old. The test date will ALWAYS differ from reference dates. ONLY fail if year or month is clearly wrong. (3) Time — any valid time is acceptable. 12:00 is a valid time. Do NOT assume 12:00 means RTC reset. ONLY fail if time shows obvious error like 00:00:00 or nonsensical value. IMPORTANT: The STATUS LED state does not matter for this step — focus only on the display readings", "phase": "phase_2", "phase_id": phase_2_id, "cv_task": "OCR", "pass_criteria": "Firmware version readable. Date shows current date (year and month correct). Any valid time is acceptable. Do NOT compare date or time against reference images. Do NOT fail for STATUS LED state", "expected_values": {"firmware_current": True, "datetime_accurate": True}, "report_mapping": {"section": "electrical", "row_index": 1}},
        {"step_number": 8, "name": "Check 4-20mA Output", "description": "Verify the 4-20mA analog output for the CONFIGURED sensor channels only. For SINGLE CHANNEL units (chlorine only): check ONLY the chlorine mA output. For multi-channel units: check all configured channels. Do NOT fail for missing pH or Turbidity readings on single-channel units. Read the mA value from the multimeter or display and verify it is within the expected range", "phase": "phase_2", "phase_id": phase_2_id, "cv_task": "OCR", "pass_criteria": "4-20mA output within ±0.1mA for configured channels ONLY. Single channel = chlorine only. Do NOT require pH or Turbidity on single-channel units", "expected_values": {"chlorine_ma_ok": True, "single_channel_acceptable": True}, "report_mapping": {"section": "technical", "row_index": 2}},
        {"step_number": 9, "name": "Power Supply Check 24V or 230V (Input & Output)", "description": "Verify power supply and protection: (1) Power supply unit label matches spec (24V DC or 230V AC), (2) Circuit breaker — installed and in ON position, (3) Fuse — installed and intact (if applicable), (4) Power LED indicators — ON and green, (5) Output voltage at test points within spec. FAIL if circuit breaker is missing/OFF or fuse is blown", "phase": "phase_2", "phase_id": phase_2_id, "cv_task": "Luminance Analysis", "pass_criteria": "Input voltage correct, output voltages within spec, power LEDs on", "expected_values": {"input_voltage_ok": True, "output_voltage_ok": True, "power_led_on": True}, "report_mapping": {"section": "electrical", "row_index": 0}},
        # Phase 3: Communication, Calibration & Enclosure
        {"step_number": 10, "name": "Check RS485", "description": "Verify RS485 Modbus communication by photographing BOTH: (1) The RS485 cable physically connected to the unit's RS485 port, AND (2) The laptop/PC screen showing the Modbus communication tool. PASS only if: cable is visibly connected AND the laptop screen shows successful data readout with NO error messages. FAIL if: cable is disconnected, OR laptop shows errors, OR no communication data is visible on screen", "phase": "phase_3", "phase_id": phase_3_id, "cv_task": "Object Detection", "pass_criteria": "RS485 cable MUST be visibly connected. Laptop screen MUST show data readout WITHOUT errors. FAIL if cable is not connected or if errors are visible on screen", "expected_values": {"cable_connected": True, "no_errors_on_screen": True}, "report_mapping": {"section": "technical", "row_index": 3}},
        {"step_number": 11, "name": "Check Calibration Reading", "description": "Verify calibration readings for CONFIGURED channels only. For SINGLE CHANNEL units (chlorine only): check ONLY chlorine low and high calibration readings. For multi-channel: check all configured channels. Read values from the display and verify they are within acceptable tolerance. Do NOT fail for missing pH or Turbidity on single-channel units", "phase": "phase_3", "phase_id": phase_3_id, "cv_task": "OCR", "pass_criteria": "Low and high readings within tolerance for CONFIGURED channels only. Single channel = chlorine only", "expected_values": {"chlorine_low_ok": True, "chlorine_high_ok": True, "single_channel_acceptable": True}, "report_mapping": {"section": "technical", "row_index": 4}},
        {"step_number": 12, "name": "Rotameter Functions", "description": "Verify the rotameter: (1) READ THE ACTUAL NUMBER on the rotameter scale where the float sits — do NOT estimate or guess. If you cannot clearly read the number, report WARNING with confidence below 50%. (2) The float MUST be visibly ABOVE the 20 mark on the scale. If the float is at the bottom (0 or near 0), the rotameter is closed — FAIL immediately. (3) If the photo is taken from far away and the scale numbers are not readable, report WARNING and ask for a closer photo. (4) Check for visible leaks at connections. (5) Rotameter must be mounted vertically. CRITICAL: Do NOT pass a rotameter showing zero or near-zero flow. A photo showing pipes/plumbing without a clearly visible float position above 20 must FAIL or WARNING.", "phase": "phase_3", "phase_id": phase_3_id, "cv_task": "OCR", "pass_criteria": "Rotameter flow reading MUST be above 20 LPH. FAIL if flow is below 20 or rotameter is closed/stopped", "expected_values": {"min_flow_lph": 20, "flow_above_threshold": True}, "report_mapping": {"section": "technical", "row_index": 4}},
        {"step_number": 13, "name": "Enclosure Front Body", "description": "Inspect the front face of the enclosure: (1) Glass window — no cracks, chips, or deep scratches, (2) Door seal gasket — properly seated all around, (3) Door latches/locks — present and functional, (4) Labels — correctly placed and legible, (5) Front screws — all present and flush. IGNORE dust and fingerprints. Only FAIL for permanent defects or missing components", "phase": "phase_3", "phase_id": phase_3_id, "cv_task": "Anomaly Detection", "pass_criteria": "No PERMANENT defects (scratches, cracks, chips, dents). IGNORE normal dust particles and fingerprints — these are not defects. Only fail for damage that cannot be wiped clean", "expected_values": {"no_permanent_defects": True, "ignore_dust": True}, "report_mapping": {"section": "packing", "row_index": 0}},
        {"step_number": 14, "name": "Enclosure Outer Body", "description": "Inspect all outer surfaces of the enclosure AND verify required components: (1) EARTHING LUG — must be installed and visible on the enclosure body, (2) Cable glands — all tight and properly sealed, (3) Paint/surface — no deep scratches, dents, or cracks, (4) Gasket seating — properly seated for IP rating, (5) Mounting brackets — present if required. FAIL if earthing lug is missing or not installed. IGNORE dust and fingerprints", "phase": "phase_3", "phase_id": phase_3_id, "cv_task": "Anomaly Detection", "pass_criteria": "Earthing lug MUST be installed. Cable glands tight. No permanent defects. IGNORE dust/fingerprints. FAIL if earthing lug missing", "expected_values": {"no_permanent_defects": True, "ignore_dust": True}, "report_mapping": {"section": "packing", "row_index": 0}},
        {"step_number": 15, "name": "Enclosure Right Body", "description": "Inspect the right side panel: (1) Cable entry glands — all tight and sealed, (2) Cable labeling — all cables labeled correctly, (3) No pinched or protruding wires, (4) Ventilation openings — unobstructed, (5) Panel surface — no dents or scratches. IGNORE dust and fingerprints. Only FAIL for permanent defects or missing labels", "phase": "phase_3", "phase_id": phase_3_id, "cv_task": "Anomaly Detection", "pass_criteria": "Right panel clean of permanent defects, glands sealed, no pinched wires. IGNORE dust and fingerprints", "expected_values": {"no_permanent_defects": True, "ignore_dust": True}, "report_mapping": {"section": "packing", "row_index": 0}},
    ]

    for step_data in steps_data:
        step_doc = {
            "id": str(uuid.uuid4()),
            "product_id": product_id,
            **step_data,
            "reference_image_base64": None,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        await db.verification_steps.insert_one(step_doc)
    
    # Create sample parameters
    params_data = [
        {"name": "Chlorine", "unit": "mg/L", "min_value": 0.0, "max_value": 5.0, "description": "Free chlorine concentration"},
        {"name": "pH", "unit": "pH", "min_value": 6.5, "max_value": 8.5, "description": "Water acidity/alkalinity"},
        {"name": "Turbidity", "unit": "NTU", "min_value": 0.0, "max_value": 4.0, "description": "Water clarity measurement"},
        {"name": "Temperature", "unit": "°C", "min_value": 0.0, "max_value": 50.0, "description": "Water temperature"},
        {"name": "Conductivity", "unit": "µS/cm", "min_value": 0.0, "max_value": 2000.0, "description": "Electrical conductivity"},
    ]
    
    for param_data in params_data:
        param_doc = {
            "id": str(uuid.uuid4()),
            **param_data,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        await db.parameters.insert_one(param_doc)
    
    return {
        "message": "Sample data created",
        "credentials": {
            "superadmin": {"email": "superadmin@axisindia.in", "password": "admin123", "role": "Super Administrator - Full access + NOC logging"},
            "admin": {"email": "admin@axisindia.in", "password": "admin123", "role": "Admin - Product/Step management"},
            "quality_engineer": {"email": "test_qc@axisindia.in", "password": "admin123", "role": "Quality Engineer - Run tests"}
        }
    }

@api_router.post("/seed-product-2")
async def seed_product_2(force: bool = False, user: dict = Depends(require_admin)):
    """Seed a second product: the Jal Jeevan Mission Chlorine & Turbidity Analyzer (dual-channel,
    21 steps). Most checks mirror Product 1, but the controller part label (Step 2) and the tag
    plate (Step 12) are MANDATORY OCR steps — readable + on-pattern — and the test cannot be
    completed until they pass. Requires /api/seed to have been run first (uses its phases/type)."""

    existing = await db.products.find_one({"name": {"$regex": "Chlorine & Turbidity Analyzer"}}, {"_id": 0, "id": 1})
    if existing and not force:
        return {"message": "Product 2 already seeded. Use ?force=true to recreate.", "product_id": existing["id"]}
    if existing and force:
        await db.verification_steps.delete_many({"product_id": existing["id"]})
        await db.products.delete_one({"id": existing["id"]})

    admin = await db.users.find_one({"role": "admin"}, {"_id": 0, "id": 1})
    admin_user_id = admin["id"] if admin else ""

    # Reuse Water Analyzer product type (create a minimal one if /seed was never run)
    water_type = await db.product_types.find_one({"code": "water_analyzer"}, {"_id": 0})
    if not water_type:
        water_type_id = str(uuid.uuid4())
        await db.product_types.insert_one({
            "id": water_type_id, "name": "Water Analyzer", "code": "water_analyzer",
            "description": "Water quality monitoring and analysis equipment", "icon": "droplets",
            "default_sensor_options": [1, 2, 3], "default_power_options": ["24W DC", "230W AC"],
            "default_phases": ["phase_1", "phase_2", "phase_3"],
            "created_at": datetime.now(timezone.utc).isoformat(), "created_by": admin_user_id
        })
    else:
        water_type_id = water_type["id"]

    # Reuse existing phases by code; create if missing
    phase_defs = [
        ("configuration", "Configuration & Physical Setup", "#3b82f6", "settings", 1),
        ("wiring", "Precision Wiring & Labels", "#f59e0b", "cable", 2),
        ("functional", "Functional, Display & Enclosure", "#10b981", "activity", 3),
    ]
    phase_map = {}
    for code, name, color, icon, order in phase_defs:
        ph = await db.phases.find_one({"code": code}, {"_id": 0, "id": 1})
        if ph:
            phase_map[code] = ph["id"]
        else:
            pid = str(uuid.uuid4())
            await db.phases.insert_one({
                "id": pid, "name": name, "code": code, "description": name,
                "color": color, "icon": icon, "order": order,
                "created_at": datetime.now(timezone.utc).isoformat(), "created_by": admin_user_id
            })
            phase_map[code] = pid
    p1, p2, p3 = phase_map["configuration"], phase_map["wiring"], phase_map["functional"]

    # Create the product
    product_id = str(uuid.uuid4())
    product_doc = {
        "id": product_id,
        "name": "Chlorine & Turbidity Analyzer System (JJM-UP)",
        "description": "Jal Jeevan Mission Uttar Pradesh dual-channel (Chlorine + Turbidity) online water analyzer. AXIS transmitter ABSC-02-01-AC, Chlorine ABCL-E-10, Turbidity ABTS-1-C10.",
        "product_type_id": water_type_id,
        "product_type": "water_analyzer",
        "product_type_name": "Water Analyzer",
        "sensor_options": [2],
        "power_options": ["24W DC", "230W AC"],
        "tolerance_config": {
            "defect_sensitivity": "normal",
            "ocr_match_mode": "pattern",
            "assembly_check": "strict",
            "flow_threshold_lph": 20,
            "ma_tolerance": 0.1,
            "calibration_tolerance_percent": 5,
            "custom_rules": "Dual-channel unit: BOTH chlorine and turbidity channels must be verified. Controller part label (ABSC-02-01-AC) and AXIS tag plate are mandatory OCR — readable and on-pattern. Ignore dust and fingerprints on enclosure."
        },
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": admin_user_id
    }
    await db.products.insert_one(product_doc)

    # Pattern notes (used by mandatory OCR steps):
    #   Controller/transmitter part:  ABSC-02-01-AC      -> ^AB[A-Z]{2}-?\d{2}-?\d{2}-?[A-Z]{2}$
    #   Tag-plate part numbers:       ABTS-1-C10 / ABCL-E-10 / ABSC-02-01-AC -> ^AB[A-Z]{2}-...
    #   Tag-plate serial:             ASPL16287/2526-00784 -> ^ASPL\d+/\d+-\d+$
    controller_pattern = r"^AB[A-Z]{2}-?\d{2}-?\d{2}-?[A-Z]{2}$"
    tagplate_pattern = r"AB[A-Z]{2}-[A-Z0-9-]+"

    steps_data = [
        # Phase 1: Configuration & Physical Setup
        {"step_number": 1, "name": "Arrangement of Components", "description": "Verify ALL required internal components are INSTALLED IN THEIR CORRECT POSITIONS — not merely present. Each must be MOUNTED/FASTENED in its designated location: (1) BRIX controller — mounted on the panel, (2) Chlorine flow cell — mounted in bracket, (3) Turbidity flow cell — mounted in bracket, (4) Rotameter — installed vertically, (5) Circuit breaker/MCB — clipped on DIN rail, (6) Power supply — fastened to plate, (7) Terminal blocks — screwed to DIN rail, (8) Plumbing — all connections tight. FAIL if any component is just resting/placed, missing, or outside the enclosure.", "phase": "phase_1", "phase_id": p1, "cv_task": "Classification", "pass_criteria": "ALL listed components present and correctly mounted. FAIL if any missing or misplaced. Accept any orientation", "expected_values": {"layout_correct": True}, "report_mapping": {"section": "mechanical", "row_index": 0}},
        {"step_number": 2, "name": "Check Controller Number", "description": "Read the controller/transmitter part number on the Smart Controller label (e.g. Part No. ABSC-02-01-AC) inside the panel. MANDATORY: the label must be clearly READABLE and the part number must follow the expected pattern AB__-NN-NN-XX (e.g. ABSC-02-01-AC). Report the number you read. Each unit's serial differs — do NOT exact-match against a reference; verify readability and pattern only. FAIL if the label is missing, illegible, or clearly off-pattern.", "phase": "phase_1", "phase_id": p1, "cv_task": "OCR", "pass_criteria": "Controller part label readable AND matches pattern AB__-NN-NN-XX. FAIL if unreadable or off-pattern. Accept any image orientation", "expected_values": {"controller_label_readable": True, "matches_pattern": True}, "mandatory": True, "expected_pattern": controller_pattern, "report_mapping": {"section": "mechanical", "row_index": 1}},
        {"step_number": 3, "name": "Chlorine Sensor", "description": "Verify the CHLORINE sensor and its plumbing: (1) Sensor probe physically assembled INTO the chlorine flow cell housing — not held in hand, (2) ALL inlet/outlet tubes connected to the flow cell fittings — no loose/hanging tubes, (3) Flow cell clamp secure. FAIL if the sensor is held in hand, lying loose, or not assembled. PASS only when the sensor is mounted in the flow cell with connector seated. Accept any image orientation", "phase": "phase_1", "phase_id": p1, "cv_task": "Object Detection", "pass_criteria": "Chlorine sensor physically installed in the chlorine flow cell, tubes connected. FAIL if held loose or not assembled", "expected_values": {"sensor_present": True, "connector_seated": True}, "report_mapping": {"section": "technical", "row_index": 1}},
        {"step_number": 4, "name": "Turbidity Sensor", "description": "Verify the TURBIDITY sensor and its plumbing: (1) Sensor probe physically assembled INTO the turbidity flow cell housing, (2) ALL tubes connected to the flow cell fittings — no loose/hanging tubes, (3) Flow cell clamp secure. FAIL if the sensor is held in hand, lying loose, or not assembled. PASS only when mounted in the flow cell with connector seated. Accept any image orientation", "phase": "phase_1", "phase_id": p1, "cv_task": "Object Detection", "pass_criteria": "Turbidity sensor physically installed in the turbidity flow cell, tubes connected. FAIL if held loose or not assembled", "expected_values": {"sensor_present": True, "connector_seated": True}, "report_mapping": {"section": "technical", "row_index": 1}},
        {"step_number": 5, "name": "Check Chlorine Sensor Number", "description": "Read the CHLORINE sensor serial/model number from its body label (e.g. Sr No. GC222332, Model No. ABCH-E-10). The sensor must be installed in the equipment. Verify the number is readable. Accept any image orientation", "phase": "phase_1", "phase_id": p1, "cv_task": "OCR", "pass_criteria": "Chlorine sensor serial/model number is readable", "expected_values": {"sensor_number_readable": True}, "report_mapping": {"section": "mechanical", "row_index": 2}},
        {"step_number": 6, "name": "Check Turbidity Sensor Number", "description": "Read the TURBIDITY sensor serial/model number from its body label (e.g. Sr No. SC222572, Model No. ALTS-1-10). The sensor must be installed in the equipment. Verify the number is readable. Accept any image orientation", "phase": "phase_1", "phase_id": p1, "cv_task": "OCR", "pass_criteria": "Turbidity sensor serial/model number is readable", "expected_values": {"sensor_number_readable": True}, "report_mapping": {"section": "mechanical", "row_index": 2}},
        # Phase 2: Precision Wiring & Labels
        {"step_number": 7, "name": "Inlet Label Verification", "description": "Verify the inlet identification labels on the enclosure: 'TURBIDITY INLET' and 'CHLORINE INLET' labels are present, correctly placed beside their respective ports, legible, and not swapped. FAIL if a label is missing, illegible, or on the wrong port", "phase": "phase_2", "phase_id": p2, "cv_task": "OCR", "pass_criteria": "Both inlet labels present, correctly placed, and legible", "expected_values": {"labels_present": True, "labels_correct": True}, "report_mapping": {"section": "technical", "row_index": 1}},
        {"step_number": 8, "name": "Inlet Sticker Verification", "description": "Verify the inlet stickers at the inlet valves (TURBIDITY INLET / CHLORINE INLET) and nearby power labels (230V AC POWER SUPPLY, MCB, TB). Stickers must be firmly applied, aligned, legible, and matching the correct valve/port. FAIL if any sticker is missing, peeling, or mismatched", "phase": "phase_2", "phase_id": p2, "cv_task": "OCR", "pass_criteria": "Inlet/power stickers present, firmly applied, legible, and correctly matched", "expected_values": {"stickers_present": True}, "report_mapping": {"section": "technical", "row_index": 1}},
        {"step_number": 9, "name": "Enclosure Outlet & Drain Sticker Verification", "description": "Verify the 'SAMPLE OUTLET' and 'DRAIN' stickers at the outlet/drain valves are present, firmly applied, aligned, and legible, and that they label the correct ports. FAIL if any sticker is missing, peeling, or mismatched", "phase": "phase_2", "phase_id": p2, "cv_task": "OCR", "pass_criteria": "Outlet and drain stickers present, legible, correctly placed", "expected_values": {"stickers_present": True}, "report_mapping": {"section": "technical", "row_index": 1}},
        {"step_number": 10, "name": "Enclosure Rotameter Sticker Verification", "description": "Verify the rotameter caution/identification sticker (flow-rate caution sticker) near the rotameter is present, firmly applied, legible, and correctly positioned. FAIL if missing, peeling, or illegible", "phase": "phase_2", "phase_id": p2, "cv_task": "OCR", "pass_criteria": "Rotameter sticker present, firmly applied, legible", "expected_values": {"sticker_present": True}, "report_mapping": {"section": "technical", "row_index": 1}},
        {"step_number": 11, "name": "Enclosure Flowcell Sticker Verification", "description": "Verify the 'CHLORINE FLOW CELL' and 'TURBIDITY FLOW CELL' stickers are present beside the correct flow cells, firmly applied, aligned, and legible, and not swapped. FAIL if a sticker is missing, illegible, or on the wrong flow cell", "phase": "phase_2", "phase_id": p2, "cv_task": "OCR", "pass_criteria": "Both flow cell stickers present, legible, correctly matched", "expected_values": {"stickers_present": True, "labels_correct": True}, "report_mapping": {"section": "technical", "row_index": 1}},
        {"step_number": 12, "name": "Check Tag Plate Number & Model Number", "description": "Read the AXIS metal tag plate ('AXIS SOLUTIONS LIMITED — Online Water Analyzer'). MANDATORY: the plate must be FIRMLY ATTACHED and clearly READABLE, and the part numbers must follow the expected AXIS pattern AB__-… (e.g. Turbidity ABTS-1-C10, Chlorine ABCL-E-10, Transmitter ABSC-02-01-AC) with a serial like ASPL…/…-…. Verify readability and pattern — do NOT exact-match the serial. FAIL if the plate is missing, loose, illegible, or clearly off-pattern.", "phase": "phase_2", "phase_id": p2, "cv_task": "OCR", "pass_criteria": "Tag plate firmly attached, readable, and part numbers match AXIS pattern AB__-…. FAIL if missing, loose, unreadable, or off-pattern", "expected_values": {"tag_plate_readable": True, "matches_pattern": True}, "mandatory": True, "expected_pattern": tagplate_pattern, "report_mapping": {"section": "mechanical", "row_index": 3}},
        {"step_number": 13, "name": "Check Wiring Connections", "description": "Inspect all internal wiring at the terminal blocks and MCB: (1) Wire colors match the wiring diagram (Red/VCC, Black/GND, Green-Yellow/Earth, plus signal colors), (2) All wire ends have ferrules crimped, (3) Terminals tight — no loose connections, (4) No exposed copper or loose strands, (5) Cables routed neatly through correct glands. FAIL for loose terminals, missing ferrules, or exposed conductors", "phase": "phase_2", "phase_id": p2, "cv_task": "Color Segmentation", "pass_criteria": "All wires correctly colored, ferruled, routed, and terminated; no loose strands", "expected_values": {"wiring_correct": True, "no_loose_strands": True}, "report_mapping": {"section": "electrical", "row_index": 0}},
        # Phase 3: Functional, Display & Enclosure
        {"step_number": 14, "name": "Display - Controller Version, Date & Time", "description": "Power on the unit and read the BRIX controller LCD. Check: (1) Firmware version — read and report it (PASS if readable), (2) Date — must show TODAY's date (only fail if year/month clearly wrong; do NOT compare against reference image dates), (3) Time — any valid time acceptable (only fail for 00:00:00 or nonsensical). Both Chlorine and Turbidity readouts should be visible on the dual-channel display.", "phase": "phase_3", "phase_id": p3, "cv_task": "OCR", "pass_criteria": "Firmware readable; date is current (year/month correct); any valid time acceptable. Do NOT compare date/time against reference images", "expected_values": {"firmware_current": True, "datetime_accurate": True}, "report_mapping": {"section": "electrical", "row_index": 1}},
        {"step_number": 15, "name": "Check 4-20 mA (Chlorine)", "description": "Verify the CHLORINE channel 4-20mA analog output. Read the mA value from the multimeter (e.g. 4.07 mA) and verify it is within the 4-20 mA range and consistent with the displayed chlorine reading. FAIL if out of range or no reading", "phase": "phase_3", "phase_id": p3, "cv_task": "OCR", "pass_criteria": "Chlorine 4-20mA output within range (±0.1mA) and consistent with display", "expected_values": {"chlorine_ma_ok": True}, "report_mapping": {"section": "technical", "row_index": 2}},
        {"step_number": 16, "name": "Check 4-20 mA (Turbidity)", "description": "Verify the TURBIDITY channel 4-20mA analog output. Read the mA value from the multimeter (e.g. 5.04 mA) and verify it is within the 4-20 mA range and consistent with the displayed turbidity reading. FAIL if out of range or no reading", "phase": "phase_3", "phase_id": p3, "cv_task": "OCR", "pass_criteria": "Turbidity 4-20mA output within range (±0.1mA) and consistent with display", "expected_values": {"turbidity_ma_ok": True}, "report_mapping": {"section": "technical", "row_index": 2}},
        {"step_number": 17, "name": "Power Supply Check 24V or 230V (Input & Output)", "description": "Verify the power supply: read the input voltage on the multimeter (e.g. 234.9 V confirms 230V AC) and confirm it matches the unit spec (24V DC or 230V AC). Also confirm: circuit breaker/MCB installed and ON, power LED indicators on, output voltage within spec. FAIL if voltage is out of spec or breaker is missing/OFF", "phase": "phase_3", "phase_id": p3, "cv_task": "OCR", "pass_criteria": "Measured input voltage matches spec (24V DC or 230V AC); breaker ON; output within spec", "expected_values": {"input_voltage_ok": True, "output_voltage_ok": True}, "report_mapping": {"section": "electrical", "row_index": 0}},
        {"step_number": 18, "name": "Check RS485", "description": "Verify RS485 Modbus communication by photographing BOTH: (1) the RS485 cable physically connected to the unit's RS485 port, AND (2) the laptop/PC screen showing the Modbus tool with successful data readout. PASS only if the cable is visibly connected AND the screen shows data WITHOUT error messages. FAIL if the cable is disconnected, the screen shows errors, or no data is visible", "phase": "phase_3", "phase_id": p3, "cv_task": "Object Detection", "pass_criteria": "RS485 cable visibly connected AND laptop shows data readout without errors", "expected_values": {"cable_connected": True, "no_errors_on_screen": True}, "report_mapping": {"section": "technical", "row_index": 3}},
        {"step_number": 19, "name": "Rotameter Functions", "description": "Verify the rotameter (MAXON, LPH WATER scale): (1) READ THE ACTUAL NUMBER where the float sits — do NOT estimate. If unreadable, report WARNING with confidence below 50%. (2) The float MUST be visibly ABOVE the 20 mark. If at/near 0 the rotameter is closed — FAIL. (3) If the scale is not readable from the photo, report WARNING and ask for a closer shot. (4) Check for leaks at connections. (5) Rotameter must be vertical. CRITICAL: do NOT pass zero/near-zero flow", "phase": "phase_3", "phase_id": p3, "cv_task": "OCR", "pass_criteria": "Rotameter flow reading MUST be above 20 LPH. FAIL if below 20 or closed/stopped", "expected_values": {"min_flow_lph": 20, "flow_above_threshold": True}, "report_mapping": {"section": "technical", "row_index": 4}},
        {"step_number": 20, "name": "Enclosure Front Body", "description": "Inspect the front face of the enclosure: (1) Glass/viewing window — no cracks, chips, or deep scratches, (2) Door seal gasket — properly seated all around, (3) Door latches/locks — present and functional, (4) Front screws — all present and flush, (5) Mounting bracket — secure. IGNORE dust and fingerprints. Only FAIL for permanent defects or missing components", "phase": "phase_3", "phase_id": p3, "cv_task": "Anomaly Detection", "pass_criteria": "No permanent defects (scratches, cracks, chips, dents); gasket seated; latches present. IGNORE dust/fingerprints", "expected_values": {"no_permanent_defects": True, "ignore_dust": True}, "report_mapping": {"section": "packing", "row_index": 0}},
        {"step_number": 21, "name": "Enclosure Outer Body & Label Verification", "description": "Inspect the outer body AND verify the project/identification nameplates: (1) Project nameplate present and legible ('Jal Jeevan Mission, Uttar Pradesh (JJM-UP) — Chlorine & Turbidity Analyzer System'), (2) AXIS tag plate present and legible, (3) Earthing lug installed, (4) Cable glands tight and sealed, (5) Outlet/drain ports intact, (6) Paint/surface — no deep scratches, dents, or cracks. IGNORE dust and fingerprints. FAIL if a nameplate is missing/illegible or earthing lug is missing", "phase": "phase_3", "phase_id": p3, "cv_task": "Anomaly Detection", "pass_criteria": "Project nameplate and tag plate present and legible; earthing lug installed; glands sealed; no permanent defects. IGNORE dust/fingerprints", "expected_values": {"nameplates_present": True, "no_permanent_defects": True, "ignore_dust": True}, "report_mapping": {"section": "packing", "row_index": 0}},
    ]

    p2_num_to_id = {}
    for step_data in steps_data:
        step_id = str(uuid.uuid4())
        step_doc = {
            "id": step_id,
            "product_id": product_id,
            "mandatory": False,
            "expected_pattern": None,
            **step_data,
            "reference_image_base64": None,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        await db.verification_steps.insert_one(step_doc)
        p2_num_to_id[step_data["step_number"]] = step_id

    # Auto-mirror finetuning (reference images) from Product 1 for the steps that are
    # functionally identical. Snapshot/copy approach — the two products stay independent.
    # Mapping: Product 1 step_number -> Product 2 step_number.
    mirror_map = {1: 1, 2: 2, 3: 3, 4: 5, 5: 12, 6: 13, 7: 14, 8: 15, 9: 17, 10: 18, 12: 19, 13: 20, 14: 21}
    mirrored_steps = []
    images_copied = 0
    product_1 = await db.products.find_one(
        {"name": {"$regex": "Water Quality Analyzer"}}, {"_id": 0, "id": 1}
    )
    if product_1:
        p1_steps = await db.verification_steps.find(
            {"product_id": product_1["id"]}, {"_id": 0}
        ).to_list(100)
        p1_num_to_step = {s["step_number"]: s for s in p1_steps}
        for p1_num, p2_num in mirror_map.items():
            src_step = p1_num_to_step.get(p1_num)
            dst_step_id = p2_num_to_id.get(p2_num)
            if not src_step or not dst_step_id:
                continue
            src_step_id = src_step["id"]

            # Copy the inline reference_image_base64 (and S3 URL) from Product 1's step document
            inline_ref = src_step.get("reference_image_base64")
            inline_url = src_step.get("reference_image_url")
            if inline_ref or inline_url:
                inline_set = {}
                if inline_ref:
                    inline_set["reference_image_base64"] = inline_ref
                if inline_url:
                    inline_set["reference_image_url"] = inline_url
                await db.verification_steps.update_one(
                    {"id": dst_step_id},
                    {"$set": inline_set}
                )

            # Copy gallery reference images from step_reference_images collection
            ref_imgs = await db.step_reference_images.find({"step_id": src_step_id}, {"_id": 0}).to_list(50)
            copied_here = 0
            for ref in ref_imgs:
                new_ref = {
                    **ref,
                    "id": str(uuid.uuid4()),
                    "step_id": dst_step_id,
                    "mirrored_from_step_id": src_step_id,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }
                await db.step_reference_images.insert_one(new_ref)
                copied_here += 1

            # If gallery had images but step had no inline, set the first one as inline
            if not inline_ref and ref_imgs:
                first_img = ref_imgs[0].get("image_base64")
                if first_img:
                    await db.verification_steps.update_one(
                        {"id": dst_step_id},
                        {"$set": {"reference_image_base64": first_img}}
                    )

            if copied_here or inline_ref:
                mirrored_steps.append({"product2_step": p2_num, "images_copied": copied_here, "inline_copied": bool(inline_ref)})
                images_copied += copied_here

    mandatory_list = [s["step_number"] for s in steps_data if s.get("mandatory")]
    return {
        "message": "Product 2 (Chlorine & Turbidity Analyzer System — JJM-UP) seeded with 21 steps",
        "product_id": product_id,
        "total_steps": len(steps_data),
        "mandatory_ocr_steps": mandatory_list,
        "finetuning_mirrored": {
            "from_product_1": bool(product_1),
            "steps_mirrored": mirrored_steps,
            "total_images_copied": images_copied,
            "train_separately": [4, 6, 7, 8, 9, 10, 11, 16],
        },
        "note": "Steps 2 (controller label) and 12 (tag plate) are MANDATORY OCR — test cannot be completed until they pass (readable + on-pattern). Common steps inherited Product 1's reference images (snapshot); steps 4,6,7,8,9,10,11,16 must be trained separately via Finetuning."
    }

@api_router.post("/update-steps")
async def update_seed_steps(user: dict = Depends(require_admin)):
    """Update existing verification step names, descriptions, and CV tasks without deleting data.
    Matches steps by step_number and updates in place. Preserves reference images and test history."""

    product = await db.products.find_one({}, {"_id": 0})
    if not product:
        raise HTTPException(status_code=404, detail="No product found. Run /api/seed first.")

    phases = await db.phases.find({}, {"_id": 0}).to_list(10)
    phase_map = {p["code"]: p["id"] for p in phases}
    phase_1_id = phase_map.get("configuration", "")
    phase_2_id = phase_map.get("wiring", "")
    phase_3_id = phase_map.get("functional", "")

    updates = [
        {"step_number": 1, "name": "Arrangement of Components", "description": "Verify ALL required internal components are INSTALLED IN THEIR CORRECT POSITIONS — not just present in the photo. A component sitting on top of the enclosure, lying beside the box, or placed on a table is NOT installed. Each component must be MOUNTED/FASTENED in its designated location: (1) Controller/PCB — MOUNTED on DIN rail with screws, not resting on it, (2) Rotameter — INSTALLED vertically in its bracket, (3) Flow cell — MOUNTED in its bracket with sensor port accessible, (4) Circuit breaker — CLIPPED onto DIN rail, (5) Power supply — FASTENED to mounting plate, (6) Terminal blocks — SCREWED to DIN rail, (7) Plumbing — ALL connections TIGHT. FAIL if any component is just placed/resting but not properly mounted, or if any component is outside the enclosure.", "cv_task": "Classification", "pass_criteria": "ALL listed components must be present and correctly positioned. FAIL if any component is missing or misplaced. Accept any orientation", "phase": "phase_1", "phase_id": phase_1_id, "expected_values": {"layout_correct": True}},
        {"step_number": 2, "name": "Check Controller Number", "description": "Read the controller serial/model number printed on the main PCB or label. The photo must show the controller INSTALLED inside the equipment panel. Report the number you read. The number may appear at any angle. IMPORTANT: Each unit has a UNIQUE serial number — do not compare against reference image numbers, just verify the number is readable and the controller is installed", "cv_task": "OCR", "pass_criteria": "Controller number is readable. Accept any image orientation", "phase": "phase_1", "phase_id": phase_1_id, "expected_values": {"controller_number_match": True}},
        {"step_number": 3, "name": "Chlorine Sensor", "description": "Verify the chlorine sensor AND its plumbing connections: (1) Sensor probe PHYSICALLY ASSEMBLED INTO the flow cell housing — not held in hand. (2) ALL inlet/outlet pipes CONNECTED to the flow cell fittings — no loose or disconnected tubes. If any white tube is hanging free or not pushed into its fitting, FAIL. (3) Flow cell clamp bracket secure — not just held in hand or lying on the table. The sensor must be INSERTED and MOUNTED in its designated port inside the equipment. FAIL if the sensor is shown outside the equipment, held in hand, or not installed. PASS only if the sensor is visibly installed in the flow cell with connector seated. Accept any image orientation", "cv_task": "Object Detection", "pass_criteria": "Sensor MUST be physically installed IN the flow cell housing inside the equipment. FAIL if sensor is held in hand, lying on table, or not assembled. PASS only when mounted in position", "phase": "phase_1", "phase_id": phase_1_id, "expected_values": {"sensor_present": True, "connector_seated": True}},
        {"step_number": 4, "name": "Check Sensor Number", "description": "Read the sensor serial number from the sensor body label. The sensor must be INSTALLED in the equipment (in the flow cell or port) — not held loose. Verify the number is readable. Accept any image orientation", "cv_task": "OCR", "pass_criteria": "Sensor serial number is readable. Accept any image orientation", "phase": "phase_1", "phase_id": phase_1_id, "expected_values": {"sensor_number_match": True}},
        {"step_number": 5, "name": "Check Tag Plate Number & Model Number", "description": "Read the tag plate on the unit showing model number, serial number, and manufacturing date. Verify: (1) Tag plate is FIRMLY ATTACHED (not loose, peeling, or crooked), (2) All text is legible and not faded, (3) No damage to the tag plate. FAIL if tag plate is missing, loose, or unreadable", "cv_task": "OCR", "pass_criteria": "Tag plate model number and serial number are readable", "phase": "phase_2", "phase_id": phase_2_id, "expected_values": {"tag_plate_match": True}},
        {"step_number": 6, "name": "Check Wiring Connection", "description": "Inspect all internal wiring: (1) Wire colors match wiring diagram (Red/VCC, Black/GND, Green-Yellow/Earth), (2) All wire ends have ferrules crimped, (3) Terminals are properly tightened — no loose connections, (4) No exposed copper or loose strands, (5) Cables routed neatly through correct glands, (6) No cable ties missing or broken", "cv_task": "Color Segmentation", "pass_criteria": "All wires correctly colored, routed, and terminated", "phase": "phase_2", "phase_id": phase_2_id, "expected_values": {"wiring_correct": True, "no_loose_strands": True}},
        {"step_number": 7, "name": "Display - Controller Version, Date & Time", "description": "Power on the unit and check the LCD display. Check THREE things: (1) Firmware version — read the version number (e.g., S.V. 4.2.0) and report it. PASS if readable. (2) Date — must show TODAY's date in correct format. Do NOT compare against reference image dates — those are old. The test date will ALWAYS differ from reference dates. ONLY fail if year or month is clearly wrong. (3) Time — any valid time is acceptable. 12:00 is a valid time. Do NOT assume 12:00 means RTC reset. ONLY fail if time shows obvious error like 00:00:00 or nonsensical value. IMPORTANT: The STATUS LED state does not matter for this step — focus only on the display readings", "cv_task": "OCR", "pass_criteria": "Firmware version readable. Date shows current date (year and month correct). Any valid time is acceptable. Do NOT compare date or time against reference images. Do NOT fail for STATUS LED state", "phase": "phase_2", "phase_id": phase_2_id, "expected_values": {"firmware_current": True, "datetime_accurate": True}},
        {"step_number": 8, "name": "Check 4-20mA Output", "description": "Verify the 4-20mA analog output for the CONFIGURED sensor channels only. For SINGLE CHANNEL units (chlorine only): check ONLY the chlorine mA output. For multi-channel units: check all configured channels. Do NOT fail for missing pH or Turbidity readings on single-channel units. Read the mA value from the multimeter or display and verify it is within the expected range", "cv_task": "OCR", "pass_criteria": "4-20mA output within ±0.1mA for configured channels ONLY. Single channel = chlorine only. Do NOT require pH or Turbidity on single-channel units", "phase": "phase_2", "phase_id": phase_2_id, "expected_values": {"chlorine_ma_ok": True, "single_channel_acceptable": True}},
        {"step_number": 9, "name": "Power Supply Check 24V or 230V (Input & Output)", "description": "Verify power supply and protection: (1) Power supply unit label matches spec (24V DC or 230V AC), (2) Circuit breaker — installed and in ON position, (3) Fuse — installed and intact (if applicable), (4) Power LED indicators — ON and green, (5) Output voltage at test points within spec. FAIL if circuit breaker is missing/OFF or fuse is blown", "cv_task": "Luminance Analysis", "pass_criteria": "Input voltage correct, output voltages within spec, power LEDs on", "phase": "phase_2", "phase_id": phase_2_id, "expected_values": {"input_voltage_ok": True, "output_voltage_ok": True, "power_led_on": True}},
        {"step_number": 10, "name": "Check RS485", "description": "Verify RS485 Modbus communication by photographing BOTH: (1) The RS485 cable physically connected to the unit's RS485 port, AND (2) The laptop/PC screen showing the Modbus communication tool. PASS only if: cable is visibly connected AND the laptop screen shows successful data readout with NO error messages. FAIL if: cable is disconnected, OR laptop shows errors, OR no communication data is visible on screen", "cv_task": "Object Detection", "pass_criteria": "RS485 cable MUST be visibly connected. Laptop screen MUST show data readout WITHOUT errors. FAIL if cable is not connected or if errors are visible on screen", "phase": "phase_3", "phase_id": phase_3_id, "expected_values": {"cable_connected": True, "no_errors_on_screen": True}},
        {"step_number": 11, "name": "Check Calibration Reading", "description": "Verify calibration readings for CONFIGURED channels only. For SINGLE CHANNEL units (chlorine only): check ONLY chlorine low and high calibration readings. For multi-channel: check all configured channels. Read values from the display and verify they are within acceptable tolerance. Do NOT fail for missing pH or Turbidity on single-channel units", "cv_task": "OCR", "pass_criteria": "Low and high readings within tolerance for CONFIGURED channels only. Single channel = chlorine only", "phase": "phase_3", "phase_id": phase_3_id, "expected_values": {"chlorine_low_ok": True, "chlorine_high_ok": True, "single_channel_acceptable": True}},
        {"step_number": 12, "name": "Rotameter Functions", "description": "Verify the rotameter: (1) READ THE ACTUAL NUMBER on the rotameter scale where the float sits — do NOT estimate or guess. If you cannot clearly read the number, report WARNING with confidence below 50%. (2) The float MUST be visibly ABOVE the 20 mark on the scale. If the float is at the bottom (0 or near 0), the rotameter is closed — FAIL immediately. (3) If the photo is taken from far away and the scale numbers are not readable, report WARNING and ask for a closer photo. (4) Check for visible leaks at connections. (5) Rotameter must be mounted vertically. CRITICAL: Do NOT pass a rotameter showing zero or near-zero flow. A photo showing pipes/plumbing without a clearly visible float position above 20 must FAIL or WARNING.", "cv_task": "OCR", "pass_criteria": "Rotameter flow reading MUST be above 20 LPH. FAIL if flow is below 20 or rotameter is closed/stopped", "phase": "phase_3", "phase_id": phase_3_id, "expected_values": {"min_flow_lph": 20, "flow_above_threshold": True}},
        {"step_number": 13, "name": "Enclosure Front Body", "description": "Inspect the front face of the enclosure: (1) Glass window — no cracks, chips, or deep scratches, (2) Door seal gasket — properly seated all around, (3) Door latches/locks — present and functional, (4) Labels — correctly placed and legible, (5) Front screws — all present and flush. IGNORE dust and fingerprints. Only FAIL for permanent defects or missing components", "cv_task": "Anomaly Detection", "pass_criteria": "No PERMANENT defects (scratches, cracks, chips, dents). IGNORE normal dust particles and fingerprints — these are not defects. Only fail for damage that cannot be wiped clean", "phase": "phase_3", "phase_id": phase_3_id, "expected_values": {"no_permanent_defects": True, "ignore_dust": True}},
        {"step_number": 14, "name": "Enclosure Outer Body", "description": "Inspect all outer surfaces of the enclosure AND verify required components: (1) EARTHING LUG — must be installed and visible on the enclosure body, (2) Cable glands — all tight and properly sealed, (3) Paint/surface — no deep scratches, dents, or cracks, (4) Gasket seating — properly seated for IP rating, (5) Mounting brackets — present if required. FAIL if earthing lug is missing or not installed. IGNORE dust and fingerprints", "cv_task": "Anomaly Detection", "pass_criteria": "Earthing lug MUST be installed. Cable glands tight. No permanent defects. IGNORE dust/fingerprints. FAIL if earthing lug missing", "phase": "phase_3", "phase_id": phase_3_id, "expected_values": {"no_permanent_defects": True, "ignore_dust": True}},
        {"step_number": 15, "name": "Enclosure Right Body", "description": "Inspect the right side panel: (1) Cable entry glands — all tight and sealed, (2) Cable labeling — all cables labeled correctly, (3) No pinched or protruding wires, (4) Ventilation openings — unobstructed, (5) Panel surface — no dents or scratches. IGNORE dust and fingerprints. Only FAIL for permanent defects or missing labels", "cv_task": "Anomaly Detection", "pass_criteria": "Right panel clean of permanent defects, glands sealed, no pinched wires. IGNORE dust and fingerprints", "phase": "phase_3", "phase_id": phase_3_id, "expected_values": {"no_permanent_defects": True, "ignore_dust": True}},
    ]

    updated_count = 0
    for step_update in updates:
        result = await db.verification_steps.update_one(
            {"product_id": product["id"], "step_number": step_update["step_number"]},
            {"$set": {
                "name": step_update["name"],
                "description": step_update["description"],
                "cv_task": step_update["cv_task"],
                "pass_criteria": step_update["pass_criteria"],
                "phase": step_update["phase"],
                "phase_id": step_update["phase_id"],
                "expected_values": step_update["expected_values"],
            }}
        )
        if result.modified_count > 0:
            updated_count += 1

    return {
        "message": f"Updated {updated_count} of {len(updates)} steps",
        "product": product["name"],
        "steps_updated": updated_count
    }

@api_router.post("/seed-phases")
async def seed_phases():
    """Create default phases if they don't exist"""
    existing_phases = await db.phases.count_documents({})
    if existing_phases > 0:
        return {"message": "Phases already exist", "count": existing_phases}
    
    # Get admin user for created_by field
    admin = await db.users.find_one({"role": "admin"}, {"_id": 0})
    admin_id = admin["id"] if admin else "system"
    
    phases_data = [
        {
            "name": "Configuration & Physical Setup",
            "code": "configuration",
            "description": "Initial configuration verification and physical inspection of the product assembly",
            "color": "#3b82f6",
            "icon": "settings",
            "order": 1
        },
        {
            "name": "Precision Wiring",
            "code": "wiring",
            "description": "Verification of all electrical connections, cable routing, and terminal integrity",
            "color": "#f59e0b",
            "icon": "cable",
            "order": 2
        },
        {
            "name": "Functional, Display & Data Sync",
            "code": "functional",
            "description": "Power-on testing, display verification, sensor calibration, and data synchronization",
            "color": "#10b981",
            "icon": "activity",
            "order": 3
        }
    ]
    
    created_phases = []
    for phase_data in phases_data:
        phase_doc = {
            "id": str(uuid.uuid4()),
            **phase_data,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "created_by": admin_id
        }
        await db.phases.insert_one(phase_doc)
        created_phases.append({"id": phase_doc["id"], "name": phase_doc["name"]})
    
    return {"message": f"Created {len(created_phases)} phases", "phases": created_phases}

# ==================== PDF REPORT GENERATION ====================

from fastapi.responses import Response
from io import BytesIO
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch, mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image as RLImage, Table, TableStyle, PageBreak, HRFlowable
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from pytz import timezone as pytz_timezone
import qrcode
import hashlib

def generate_qr_code(data: str) -> bytes:
    """Generate a QR code image from data"""
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=4,
    )
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buffer = BytesIO()
    img.save(buffer, format='PNG')
    buffer.seek(0)
    return buffer.getvalue()

def generate_digital_signature_hash(session: dict) -> str:
    """Generate a unique digital signature hash for report authenticity"""
    # Create a deterministic string from session data
    sig_data = f"{session['id']}|{session['product_name']}|{session['serial_number']}|{session['started_at']}|{session['status']}"
    # Add step results hashes
    for sr in session.get('step_results', []):
        sig_data += f"|{sr['step_id']}:{sr['status']}"
    # Generate SHA-256 hash
    return hashlib.sha256(sig_data.encode()).hexdigest()[:16].upper()

def format_datetime_ist(iso_string):
    """Convert ISO datetime to dd/mm/yyyy HH:MM:SS IST format"""
    if not iso_string:
        return "N/A"
    try:
        from datetime import datetime
        # Parse ISO format
        dt = datetime.fromisoformat(iso_string.replace('Z', '+00:00'))
        # Convert to IST
        ist = pytz_timezone('Asia/Kolkata')
        dt_ist = dt.astimezone(ist)
        return dt_ist.strftime('%d/%m/%Y %H:%M:%S IST')
    except Exception:
        return iso_string[:19].replace('T', ' ')

def format_date_ist(iso_string):
    """Convert ISO datetime to dd/mm/yyyy format"""
    if not iso_string:
        return "N/A"
    try:
        from datetime import datetime
        dt = datetime.fromisoformat(iso_string.replace('Z', '+00:00'))
        ist = pytz_timezone('Asia/Kolkata')
        dt_ist = dt.astimezone(ist)
        return dt_ist.strftime('%d/%m/%Y')
    except Exception:
        return iso_string[:10]

# AxisIndia Logo URL for PDF reports
AXISINDIA_LOGO_URL = "https://axisindia.in/wp-content/uploads/2024/03/logo-scaled.webp"

# Cache for logo image
_logo_cache = None

def get_logo_image():
    """Fetch and cache the AxisIndia logo for PDF reports"""
    global _logo_cache
    if _logo_cache is not None:
        return _logo_cache
    
    try:
        import requests
        from PIL import Image as PILImage
        from io import BytesIO
        
        response = requests.get(AXISINDIA_LOGO_URL, timeout=10)
        if response.status_code == 200:
            img = PILImage.open(BytesIO(response.content))
            # Convert WEBP to PNG for ReportLab compatibility
            png_buffer = BytesIO()
            img.save(png_buffer, format='PNG')
            png_buffer.seek(0)
            _logo_cache = png_buffer.getvalue()
            return _logo_cache
    except Exception as e:
        logger.warning(f"Failed to fetch logo: {e}")
    
    return None

@api_router.get("/tests/{test_id}/report/pdf")
async def generate_pdf_report(test_id: str, include_images: bool = True, user: dict = Depends(get_current_user)):
    """Generate a professional PDF report for a test session."""
    from pdf_builder import (
        get_pdf_styles, build_header, build_title_and_status,
        build_product_info, build_summary_table,
        build_step_details, build_signature_section,
    )
    from reportlab.platypus import SimpleDocTemplate
    
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")
    
    report_url = f"{os.environ.get('FRONTEND_URL', '')}/tester/verify/{test_id}"
    qr_bytes = generate_qr_code(report_url)
    digital_signature = generate_digital_signature_hash(session)
    certificate_id = f"VP-{test_id[:8].upper()}-{datetime.now(timezone.utc).strftime('%Y%m%d')}"
    
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=40, leftMargin=40, topMargin=50, bottomMargin=50)
    
    pdf_styles = get_pdf_styles()
    logo_data = get_logo_image()
    story = []
    
    build_header(story, test_id, pdf_styles["small"], logo_data)
    build_title_and_status(story, session, pdf_styles["title"], pdf_styles["subtitle"], format_datetime_ist)
    build_product_info(story, session, pdf_styles["section_header"], format_datetime_ist)
    build_summary_table(story, session, pdf_styles["section_header"])
    build_step_details(story, session, include_images, pdf_styles["section_header"], pdf_styles["normal"], pdf_styles["small"], format_datetime_ist)
    build_signature_section(story, session, qr_bytes, digital_signature, certificate_id, pdf_styles["section_header"], pdf_styles["small"], format_datetime_ist)
    
    doc.build(story)
    buffer.seek(0)
    
    serial = (session.get('serial_number') or test_id[:8]).replace('/', '-')
    filename = f"verification_report_{serial}.pdf"
    
    return Response(
        content=buffer.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )

# ==================== COMPARISON REPORT ENDPOINTS ====================

@api_router.post("/tests/compare")
async def generate_comparison_report(request: ComparisonReportRequest, user: dict = Depends(get_current_user)):
    """Generate a comparison analysis across multiple test sessions"""
    if len(request.test_ids) < 2:
        raise HTTPException(status_code=400, detail="At least 2 test IDs are required for comparison")
    
    if len(request.test_ids) > 10:
        raise HTTPException(status_code=400, detail="Maximum 10 tests can be compared at once")
    
    # Fetch all sessions
    sessions = []
    for test_id in request.test_ids:
        session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
        if session:
            sessions.append(session)
    
    if len(sessions) < 2:
        raise HTTPException(status_code=404, detail="Not enough valid test sessions found")
    
    # Analyze comparison
    comparison = {
        "test_count": len(sessions),
        "tests": [],
        "step_comparison": [],
        "summary": {
            "total_passed": 0,
            "total_failed": 0,
            "common_failures": [],
            "best_performing_test": None,
            "worst_performing_test": None,
            "average_pass_rate": 0
        },
        "generated_at": datetime.now(timezone.utc).isoformat()
    }
    
    # Collect step failure counts
    step_failures = {}
    pass_rates = []
    
    for session in sessions:
        passed_count = sum(1 for sr in session["step_results"] if sr["status"] == "pass")
        failed_count = sum(1 for sr in session["step_results"] if sr["status"] in ["fail", "warning"])
        total_steps = session["total_steps"]
        pass_rate = round((passed_count / total_steps) * 100, 1) if total_steps > 0 else 0
        pass_rates.append(pass_rate)
        
        test_info = {
            "id": session["id"],
            "serial_number": session.get("serial_number", "N/A"),
            "product_name": session["product_name"],
            "status": session["status"],
            "tester_name": session["tester_name"],
            "started_at": session["started_at"],
            "completed_at": session.get("completed_at"),
            "passed_steps": passed_count,
            "failed_steps": failed_count,
            "pass_rate": pass_rate
        }
        comparison["tests"].append(test_info)
        
        if session["status"] == "passed":
            comparison["summary"]["total_passed"] += 1
        else:
            comparison["summary"]["total_failed"] += 1
        
        # Track step failures
        for sr in session["step_results"]:
            if sr["status"] in ["fail", "warning"]:
                step_key = sr["step_name"]
                if step_key not in step_failures:
                    step_failures[step_key] = {"name": step_key, "failure_count": 0, "tests": []}
                step_failures[step_key]["failure_count"] += 1
                step_failures[step_key]["tests"].append(session.get("serial_number", session["id"][:8]))
    
    # Calculate averages and find best/worst
    comparison["summary"]["average_pass_rate"] = round(sum(pass_rates) / len(pass_rates), 1) if pass_rates else 0
    
    # Sort by pass rate to find best and worst
    sorted_tests = sorted(comparison["tests"], key=lambda x: x["pass_rate"], reverse=True)
    if sorted_tests:
        comparison["summary"]["best_performing_test"] = {
            "serial": sorted_tests[0]["serial_number"],
            "pass_rate": sorted_tests[0]["pass_rate"]
        }
        comparison["summary"]["worst_performing_test"] = {
            "serial": sorted_tests[-1]["serial_number"],
            "pass_rate": sorted_tests[-1]["pass_rate"]
        }
    
    # Get common failures (failures that occur in > 50% of tests)
    threshold = len(sessions) / 2
    common_failures = [
        {"step": k, "failure_count": v["failure_count"], "affected_tests": v["tests"]}
        for k, v in step_failures.items() 
        if v["failure_count"] >= threshold
    ]
    comparison["summary"]["common_failures"] = sorted(common_failures, key=lambda x: -x["failure_count"])[:5]
    
    # Step-by-step comparison
    all_steps = set()
    for session in sessions:
        for sr in session["step_results"]:
            all_steps.add((sr["step_number"], sr["step_name"]))
    
    for step_num, step_name in sorted(all_steps):
        step_data = {
            "step_number": step_num,
            "step_name": step_name,
            "results": []
        }
        for session in sessions:
            sr = next((s for s in session["step_results"] if s["step_number"] == step_num), None)
            if sr:
                step_data["results"].append({
                    "test_serial": session.get("serial_number", session["id"][:8]),
                    "status": sr["status"],
                    "confidence": (sr.get("ai_analysis") or {}).get("confidence", 0)
                })
        comparison["step_comparison"].append(step_data)
    
    return comparison

@api_router.post("/tests/compare/pdf")
async def generate_comparison_pdf(request: ComparisonReportRequest, user: dict = Depends(get_current_user)):
    """Generate a PDF comparison report across multiple test sessions"""
    # First get the comparison data
    if len(request.test_ids) < 2:
        raise HTTPException(status_code=400, detail="At least 2 test IDs are required for comparison")
    
    sessions = []
    for test_id in request.test_ids:
        session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
        if session:
            sessions.append(session)
    
    if len(sessions) < 2:
        raise HTTPException(status_code=404, detail="Not enough valid test sessions found")
    
    # Create PDF buffer
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=40, leftMargin=40, topMargin=50, bottomMargin=50)
    
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle('Title', parent=styles['Heading1'], fontSize=20, alignment=TA_CENTER, textColor=colors.HexColor('#1e293b'))
    section_style = ParagraphStyle('Section', parent=styles['Heading2'], fontSize=14, textColor=colors.HexColor('#0f172a'), spaceBefore=15)
    small_style = ParagraphStyle('Small', fontSize=9, textColor=colors.HexColor('#64748b'))
    
    story = []
    
    # Header with AxisIndia logo
    logo_data = get_logo_image()
    if logo_data:
        logo_img = RLImage(BytesIO(logo_data), width=80, height=30)
        header_data = [
            [logo_img,
             Paragraph("<b>VerifyPro</b> - Test Comparison Report", ParagraphStyle('Title', fontSize=14, textColor=colors.HexColor('#1e293b'), alignment=TA_CENTER))]
        ]
        header_table = Table(header_data, colWidths=[100, 415])
        header_table.setStyle(TableStyle([
            ('ALIGN', (0, 0), (0, 0), 'LEFT'),
            ('ALIGN', (1, 0), (1, 0), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ]))
        story.append(header_table)
        story.append(Spacer(1, 5))
        story.append(HRFlowable(width="100%", thickness=2, color=colors.HexColor('#f97316')))
        story.append(Spacer(1, 15))
    else:
        story.append(Paragraph("AxisIndia VerifyPro - Test Comparison Report", title_style))
    
    story.append(Paragraph(f"Comparing {len(sessions)} test sessions", ParagraphStyle('Subtitle', fontSize=11, alignment=TA_CENTER, textColor=colors.HexColor('#64748b'))))
    story.append(Spacer(1, 20))
    
    # Summary Table
    story.append(Paragraph("Summary Overview", section_style))
    
    passed = sum(1 for s in sessions if s["status"] == "passed")
    failed = len(sessions) - passed
    avg_pass_rate = sum(
        (sum(1 for sr in s["step_results"] if sr["status"] == "pass") / s["total_steps"]) * 100
        for s in sessions
    ) / len(sessions)
    
    summary_data = [
        ["Total Tests", str(len(sessions))],
        ["Passed", str(passed)],
        ["Failed", str(failed)],
        ["Avg Pass Rate", f"{avg_pass_rate:.1f}%"]
    ]
    
    summary_table = Table(summary_data, colWidths=[200, 315])
    summary_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#f1f5f9')),
        ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#e2e8f0')),
        ('TOPPADDING', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ('LEFTPADDING', (0, 0), (-1, -1), 10),
    ]))
    story.append(summary_table)
    story.append(Spacer(1, 15))
    
    # Test Details Table
    story.append(Paragraph("Test Sessions Compared", section_style))
    
    test_header = ["Serial #", "Product", "Status", "Pass Rate", "Date"]
    test_rows = [test_header]
    
    for s in sessions:
        passed_count = sum(1 for sr in s["step_results"] if sr["status"] == "pass")
        pass_rate = (passed_count / s["total_steps"]) * 100 if s["total_steps"] > 0 else 0
        test_rows.append([
            s.get("serial_number", "N/A")[:15],
            s["product_name"][:20],
            s["status"].upper(),
            f"{pass_rate:.1f}%",
            format_date_ist(s["started_at"])
        ])
    
    test_table = Table(test_rows, colWidths=[80, 140, 80, 80, 135])
    test_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1e293b')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#e2e8f0')),
        ('TOPPADDING', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ('ALIGN', (2, 0), (3, -1), 'CENTER'),
    ]))
    story.append(test_table)
    
    # Footer
    story.append(Spacer(1, 30))
    story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor('#e2e8f0')))
    story.append(Paragraph(f"Generated on {format_datetime_ist(datetime.now(timezone.utc).isoformat())}", small_style))
    
    doc.build(story)
    buffer.seek(0)
    
    return Response(
        content=buffer.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=comparison_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"}
    )

# Endpoint for sample tests creation
@api_router.post("/create-sample-tests")
async def create_sample_tests(user: dict = Depends(require_admin)):
    """Create two sample test reports - one without images, one with images"""
    import glob
    
    # Get product
    product = await db.products.find_one({}, {"_id": 0})
    if not product:
        raise HTTPException(status_code=404, detail="No product found. Please seed data first.")
    
    # Get steps
    steps = await db.verification_steps.find(
        {"product_id": product["id"]}, {"_id": 0}
    ).sort("step_number", 1).to_list(100)
    
    if not steps:
        raise HTTPException(status_code=404, detail="No verification steps found.")
    
    # Get images from Excel
    image_files = sorted(glob.glob("/tmp/excel_images/xl/media/image*.jpeg"))
    images_base64 = []
    for img_path in image_files[:15]:
        try:
            with open(img_path, "rb") as f:
                images_base64.append(base64.b64encode(f.read()).decode())
        except Exception:
            pass
    
    created_tests = []
    
    # Test 1: Without images - all passed
    test1_id = str(uuid.uuid4())
    test1_results = []
    for i, step in enumerate(steps):
        test1_results.append({
            "step_id": step["id"],
            "step_number": step["step_number"],
            "step_name": step["name"],
            "status": "pass",
            "captured_image_base64": None,
            "ai_analysis": {
                "status": "pass",
                "confidence": 95 + (i % 5),
                "summary": f"Step {step['step_number']} verification completed successfully.",
                "detected_values": {},
                "issues": []
            },
            "notes": "Verified by QC operator",
            "verified_at": datetime.now(timezone.utc).isoformat()
        })
    
    test1_doc = {
        "id": test1_id,
        "product_id": product["id"],
        "product_name": product["name"],
        "sensor_count": 2,
        "power_supply": "24W DC",
        "serial_number": "WQA-2024-001",
        "status": "passed",
        "current_step": 15,
        "total_steps": len(steps),
        "step_results": test1_results,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "tester_id": user["id"],
        "tester_name": user["name"]
    }
    await db.test_sessions.insert_one(test1_doc)
    test1_doc.pop("_id", None)
    created_tests.append({"id": test1_id, "serial": "WQA-2024-001", "type": "without_images"})
    
    # Test 2: With images - mixed results
    test2_id = str(uuid.uuid4())
    test2_results = []
    statuses = ["pass", "pass", "pass", "pass", "warning", "pass", "pass", "fail", "pass", "pass", "pass", "pass", "pass", "pass", "pass"]
    
    for i, step in enumerate(steps):
        status = statuses[i] if i < len(statuses) else "pass"
        img_base64 = images_base64[i] if i < len(images_base64) else None
        
        issues = []
        if status == "warning":
            issues = ["Minor deviation detected", "Manual verification recommended"]
        elif status == "fail":
            issues = ["Critical deviation detected", "Component needs replacement"]
        
        test2_results.append({
            "step_id": step["id"],
            "step_number": step["step_number"],
            "step_name": step["name"],
            "status": status,
            "captured_image_base64": img_base64,
            "ai_analysis": {
                "status": status,
                "confidence": 92 if status == "pass" else 75 if status == "warning" else 45,
                "summary": f"Step {step['step_number']}: {'Passed' if status == 'pass' else 'Warning detected' if status == 'warning' else 'Failed'}",
                "detected_values": {"value": 0.5 + (i * 0.1)},
                "issues": issues
            },
            "notes": f"Visual inspection {'passed' if status == 'pass' else 'needs attention'}",
            "verified_at": datetime.now(timezone.utc).isoformat()
        })
    
    test2_doc = {
        "id": test2_id,
        "product_id": product["id"],
        "product_name": product["name"],
        "sensor_count": 3,
        "power_supply": "230W AC",
        "serial_number": "WQA-2024-002",
        "status": "failed",
        "current_step": 15,
        "total_steps": len(steps),
        "step_results": test2_results,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "tester_id": user["id"],
        "tester_name": user["name"]
    }
    await db.test_sessions.insert_one(test2_doc)
    test2_doc.pop("_id", None)
    created_tests.append({"id": test2_id, "serial": "WQA-2024-002", "type": "with_images"})
    
    return {
        "message": "Created 2 sample tests",
        "tests": created_tests,
        "pdf_urls": {
            "without_images": f"/api/tests/{test1_id}/report/pdf?include_images=false",
            "with_images": f"/api/tests/{test2_id}/report/pdf?include_images=true"
        }
    }

# ==================== REFERENCE IMAGE UPLOAD ====================

class ReferenceImageUpdate(BaseModel):
    reference_image_base64: str

@api_router.put("/steps/{step_id}/reference-image")
async def update_step_reference_image(step_id: str, data: ReferenceImageUpdate, user: dict = Depends(require_admin)):
    """Update the reference image for a verification step"""
    existing = await db.verification_steps.find_one({"id": step_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Step not found")
    
    update_fields = {"reference_image_base64": data.reference_image_base64}
    # Upload to S3 (CDN-backed) and store the URL; base64 kept as fallback
    if data.reference_image_base64:
        s3_url = upload_base64_to_s3(data.reference_image_base64, f"step-references/{step_id}.jpg")
        if s3_url:
            update_fields["reference_image_url"] = s3_url

    await db.verification_steps.update_one(
        {"id": step_id},
        {"$set": update_fields}
    )

    updated = await db.verification_steps.find_one({"id": step_id}, {"_id": 0})
    return VerificationStepResponse(**updated)

@api_router.post("/steps/upload-reference-images")
async def upload_reference_images_from_excel(user: dict = Depends(require_admin)):
    """Load reference images from the uploaded Excel file and assign to steps"""
    import glob
    
    # Get all steps
    steps = await db.verification_steps.find({}, {"_id": 0}).sort("step_number", 1).to_list(100)
    
    # Get images from the extracted folder
    image_files = sorted(glob.glob("/tmp/excel_images/xl/media/image*.jpeg"))
    
    updated_count = 0
    for i, step in enumerate(steps[:min(len(image_files), len(steps))]):
        if i < len(image_files):
            try:
                with open(image_files[i], "rb") as f:
                    img_base64 = base64.b64encode(f.read()).decode()
                
                await db.verification_steps.update_one(
                    {"id": step["id"]},
                    {"$set": {"reference_image_base64": img_base64}}
                )
                updated_count += 1
            except Exception as e:
                logger.error(f"Failed to update image for step {step['step_number']}: {e}")
    
    return {"message": f"Updated {updated_count} steps with reference images", "total_images": len(image_files)}

# ==================== DOCUMENTATION ENDPOINT ====================

from fastapi.responses import FileResponse

@api_router.get("/documentation/technical-pdf")
async def get_technical_documentation():
    """Download technical documentation PDF (public access)"""
    pdf_path = "/app/backend/static/technical_documentation.pdf"
    
    if not os.path.exists(pdf_path):
        # Generate if not exists
        from generate_docs import create_documentation
        pdf_data = create_documentation()
        os.makedirs("/app/backend/static", exist_ok=True)
        with open(pdf_path, "wb") as f:
            f.write(pdf_data)
    
    return FileResponse(
        pdf_path,
        media_type="application/pdf",
        filename="AxisIndia_VerifyPro_Technical_Documentation.pdf"
    )

@api_router.get("/documentation/deployment-pdf")
async def get_deployment_guide():
    """Download deployment guide PDF (public access)"""
    pdf_path = "/app/frontend/public/AxisIndia_VerifyPro_Deployment_Guide.pdf"
    if not os.path.exists(pdf_path):
        raise HTTPException(status_code=404, detail="Deployment guide not found")
    return FileResponse(
        pdf_path,
        media_type="application/pdf",
        filename="AxisIndia_VerifyPro_Deployment_Guide.pdf"
    )

@api_router.get("/documentation/demo-deck")
async def get_demo_deck():
    """Download demo presentation"""
    import glob
    for path in ["/app/docs/VerifyPro_Axis_Demo.pptx", "docs/VerifyPro_Axis_Demo.pptx"]:
        if os.path.exists(path):
            return FileResponse(path, media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation", filename="VerifyPro_Axis_Demo.pptx")
    raise HTTPException(status_code=404, detail="Demo deck not found")


@api_router.get("/")
async def root():
    return {"message": "Product Verification System API"}

@api_router.get("/health")
async def health_check():
    """Diagnostic endpoint — checks MongoDB, env vars, and returns status"""
    checks = {}
    # MongoDB
    try:
        await db.command("ping")
        checks["mongodb"] = "connected"
    except Exception as e:
        checks["mongodb"] = f"FAILED: {str(e)}"
    # Env vars
    checks["MONGO_URL"] = "set" if os.environ.get("MONGO_URL") else "MISSING"
    checks["DB_NAME"] = db.name
    # Find authorized databases
    try:
        result = await client.admin.command("listDatabases", nameOnly=True)
        checks["available_databases"] = [d["name"] for d in result.get("databases", [])]
    except Exception:
        # Try connectionStatus to see auth info
        try:
            status = await db.command("connectionStatus")
            users = status.get("authInfo", {}).get("authenticatedUsers", [])
            checks["auth_user"] = [{"user": u.get("user"), "db": u.get("db")} for u in users]
        except Exception:
            checks["available_databases"] = "unable to list"
    checks["JWT_SECRET_KEY"] = "set" if os.environ.get("JWT_SECRET_KEY") else "MISSING"
    checks["GEMINI_API_KEY"] = "set" if os.environ.get("GEMINI_API_KEY") else "MISSING"
    checks["CORS_ORIGINS"] = os.environ.get("CORS_ORIGINS", "NOT SET (default: localhost:3000)")
    # User count
    try:
        user_count = await db.users.count_documents({})
        checks["users_in_db"] = user_count
    except Exception as e:
        checks["users_in_db"] = f"FAILED: {str(e)}"
    all_ok = checks["mongodb"] == "connected" and checks["MONGO_URL"] == "set" and checks["JWT_SECRET_KEY"] != "MISSING"
    return {"status": "healthy" if all_ok else "unhealthy", "checks": checks}

# ==================== CUSTOM QC REPORT ENDPOINTS ====================

# ---- New template-driven helpers ----

def _is_new_template_schema(template: dict) -> bool:
    """True if the template uses new schema: rows have 'id' and 'source' fields."""
    if not template or not template.get("sections"):
        return False
    for section in template["sections"]:
        for row in section.get("rows", []):
            if "id" in row and "source" in row:
                return True
    return False


def _normalize_template(template: dict) -> dict:
    """Ensure every template row has 'id' and 'source' so the new code path always runs.
    Old templates have neither; we derive stable ids from section key + row index."""
    if not template:
        return template
    sections = []
    for section in template.get("sections", []):
        sec_key = section.get("key", f"s{len(sections)}")
        rows = []
        for idx, row in enumerate(section.get("rows", [])):
            row = dict(row)
            if "id" not in row:
                row["id"] = f"{sec_key}_r{str(idx + 1).zfill(2)}"
            if "source" not in row:
                row["source"] = "step_result"
            if "label" not in row:
                row["label"] = row.get("particulars", row["id"])
            rows.append(row)
        sections.append({**section, "rows": rows})
    return {**template, "sections": sections}


def _status_to_symbol(status: str) -> str:
    """Convert step status to QC report observation symbol."""
    if status == "pass":
        return "○"
    if status == "fail":
        return "×"
    if status == "warning":
        return "△"
    return ""   # pending / skipped → blank, engineer fills manually


_SYMBOL_SEVERITY = {"×": 3, "△": 2, "○": 1, "": 0, "/": -1}


def _worse_symbol(a, b) -> str:
    """Return the symbol with higher severity. None means no result yet (lowest priority)."""
    if a is None:
        return b
    if b is None:
        return a
    return a if _SYMBOL_SEVERITY.get(a, 0) >= _SYMBOL_SEVERITY.get(b, 0) else b


_PACKING_SEVERITY = {"Needs Attention": 2, "Not Included": 2, "Pending": 2,
                     "Properly Done": 1, "Not Required": 1, "Included": 1, "Not Done": 0, "": 0}


def _worse_packing(a: str, b: str) -> str:
    return a if _PACKING_SEVERITY.get(a, 0) >= _PACKING_SEVERITY.get(b, 0) else b


def _get_session_field_value(session: dict, field_key: str, value_map: dict = None) -> str:
    """Read a value from session.custom_values or top-level session fields, apply optional value_map."""
    val = (session.get("custom_values") or {}).get(field_key)
    if val is None:
        val = session.get(field_key)
    if val is None:
        return ""
    val_str = str(val)
    return (value_map or {}).get(val_str, val_str)


def _build_qc_sections_new(template: dict, session: dict, step_results: list, step_defs: dict, session_field_mappings: dict = None) -> dict:
    """Build final section rows from new-schema template + session + step results.

    Symbol rows:  worst_status aggregation across all mapped steps.
    Text rows:    all_values aggregation — collects every unique extracted value, joins with separator.
    Packing/touchup/inclusion rows: worst-severity aggregation.
    session_field rows: filled from session.custom_values.
    static rows: fixed value from template.

    Returns { section_key: [row_list] } ready for JSON.
    """
    # Accumulators keyed by (section_key, row_id)
    symbol_acc = {}   # -> worst symbol string
    text_acc = {}     # -> list of unique text values
    packing_acc = {}  # -> worst packing/touchup/inclusion string

    # Build row state from template — static + session_field filled immediately
    section_rows = {}  # section_key -> ordered list of row dicts
    for section_def in template.get("sections", []):
        sec_key = section_def["key"]
        rows = []
        for row_def in section_def.get("rows", []):
            row_id = row_def["id"]
            obs_type = row_def.get("observationType", "symbol")
            source = row_def.get("source", "step_result")
            obs = ""
            if source == "static":
                obs = str(row_def.get("static_value") or "")
            elif source == "session_field":
                # Priority: product mapping → explicit row key → label-derived key
                field_key = (session_field_mappings or {}).get(row_id) or \
                            row_def.get("session_field") or \
                            re.sub(r'[^a-z0-9]+', '_', row_def.get("label", "").lower()).strip('_')
                obs = _get_session_field_value(session, field_key, row_def.get("value_map"))
            rows.append({
                "id": row_id,
                "check_point": row_def.get("label", ""),
                "observation": obs,
                "remarks": "",
                "observationType": obs_type,
                "source": source,
                "required": bool(row_def.get("required", False)),
                "_separator": row_def.get("separator", ", "),
            })
            key = (sec_key, row_id)
            if source == "step_result":
                if obs_type == "text":
                    text_acc[key] = []
                elif obs_type in ("packing", "touchup", "inclusion"):
                    packing_acc[key] = ""
                else:
                    symbol_acc[key] = None
        section_rows[sec_key] = rows

    # Process each step result
    for sr in step_results:
        step_def = step_defs.get(sr.get("step_id"), {})
        # Support qc_mappings (list) with fallback to legacy qc_mapping (single)
        raw_mappings = step_def.get("qc_mappings") or []
        if not raw_mappings and step_def.get("qc_mapping"):
            raw_mappings = [step_def["qc_mapping"]]
        if not raw_mappings:
            continue

        status = sr.get("status", "pending")
        ai_analysis = sr.get("ai_analysis") or {}
        ocr_text = sr.get("ocr_text")

        for qc_map in raw_mappings:
            if not isinstance(qc_map, dict):
                continue
            sec_key = qc_map.get("section_key")
            row_id = qc_map.get("row_id")
            if not sec_key or not row_id or sec_key not in section_rows:
                continue
            target = next((r for r in section_rows[sec_key] if r["id"] == row_id), None)
            if not target or target.get("source") != "step_result":
                continue

            obs_type = target["observationType"]
            key = (sec_key, row_id)

            if obs_type == "text":
                extraction_key = qc_map.get("extraction_key") or ""
                dv = ai_analysis.get("detected_values") or {}
                extracted_parts = []
                if extraction_key and isinstance(dv, dict):
                    for ek in [k.strip() for k in extraction_key.split(",") if k.strip()]:
                        raw = dv.get(ek)
                        if raw is not None:
                            raw_str = str(raw).strip()
                            if raw_str and raw_str.lower() not in ("true", "false", "none", "null"):
                                extracted_parts.append(raw_str)
                val = "; ".join(extracted_parts) if extracted_parts else (ocr_text or None)
                if val:
                    existing = text_acc.get(key, [])
                    if val not in existing:
                        existing.append(val)
                    text_acc[key] = existing

            elif obs_type in ("packing", "touchup", "inclusion"):
                if obs_type == "packing":
                    val = "Properly Done" if status == "pass" else ("Needs Attention" if status in ("fail", "warning") else "Not Done")
                elif obs_type == "touchup":
                    val = "Not Required" if status == "pass" else ("Pending" if status in ("fail", "warning") else "Not Required")
                else:
                    val = "Included" if status == "pass" else "Not Included"
                packing_acc[key] = _worse_packing(packing_acc.get(key, ""), val)

            else:  # symbol
                symbol_acc[key] = _worse_symbol(symbol_acc.get(key), _status_to_symbol(status))

    # Apply accumulators back to rows, strip internal fields
    result = {}
    for sec_key, rows in section_rows.items():
        clean = []
        for row in rows:
            configured = True
            if row["source"] == "step_result":
                key = (sec_key, row["id"])
                obs_type = row["observationType"]
                if obs_type == "text":
                    row["observation"] = row["_separator"].join(text_acc.get(key, []))
                elif obs_type in ("packing", "touchup", "inclusion"):
                    row["observation"] = packing_acc.get(key, "")
                else:
                    row["observation"] = symbol_acc.get(key) or ""
                configured = bool(row["observation"])
                if not configured and row.get("required"):
                    obs_type = row["observationType"]
                    row["observation"] = "/" if obs_type == "symbol" else "Not Applicable"
            clean.append({
                "id": row["id"],
                "check_point": row["check_point"],
                "observation": row["observation"],
                "remarks": row["remarks"],
                "observationType": row["observationType"],
                "source": row["source"],
                "required": bool(row.get("required", False)),
                "configured": configured,
            })
        result[sec_key] = clean
    return result


# ---- Legacy keyword-based helpers (kept for products without qc_mapping) ----

def _categorize_step_to_sections(step_name: str, status: str, ai_analysis: dict, ocr_text: str = None):
    name_lower = step_name.lower()
    detected_values = (ai_analysis or {}).get("detected_values", {})
    if isinstance(detected_values, str):
        detected_values = {}

    if status == "pass":
        obs_symbol = "○"
    elif status == "fail":
        obs_symbol = "×"
    elif status == "warning":
        obs_symbol = "⊗"
    else:
        obs_symbol = "/"

    matches = []

    summary = (ai_analysis or {}).get("summary", "")

    def _ocr_val(*dv_keys):
        # 1. Explicit ocr_text (stored from AI analysis for OCR steps)
        if ocr_text:
            return ocr_text
        # 2. Try specific detected_values keys
        for k in dv_keys:
            v = detected_values.get(k)
            if v and str(v).strip() and str(v).strip() not in ("true", "false", "True", "False", "None"):
                return str(v).strip()
        # 3. Try ANY string value from detected_values (Gemini uses arbitrary keys)
        #    Prefer the longest meaningful value (more likely to be the actual reading)
        candidates = []
        for k, v in detected_values.items():
            if isinstance(v, str) and v.strip() and len(v.strip()) > 2 and v.strip().lower() not in ("true", "false", "ok", "pass", "fail", "yes", "no", "none", "n/a"):
                candidates.append(v.strip())
            elif isinstance(v, (int, float)) and not isinstance(v, bool) and k.lower() not in ("confidence",):
                candidates.append(str(v))
        if candidates:
            return max(candidates, key=len)
        # 4. Try the AI summary if it contains useful text for OCR steps
        if summary and len(summary) > 5 and any(c.isdigit() for c in summary):
            short = summary[:100].strip()
            if short:
                return short
        return obs_symbol

    # --- Mechanical ---
    if any(kw in name_lower for kw in ("arrangement", "component", "panel")) and "sensor" not in name_lower:
        matches.append(("mechanical", 0, "Arrangement of Components", obs_symbol))

    # "Check Controller Number" but NOT "Chlorine Sensor" or "Check Sensor Number"
    if "controller" in name_lower and "sensor" not in name_lower and "display" not in name_lower and "version" not in name_lower:
        matches.append(("mechanical", 1, "Controller Number", _ocr_val("controller_number", "model_number", "part_number")))

    # "Check Sensor Number" / "Check Chlorine Sensor Number" — OCR steps that read sensor labels
    # NOT "Chlorine Sensor" (which is an Object Detection presence check, not OCR)
    if "sensor" in name_lower and ("number" in name_lower or "serial" in name_lower):
        matches.append(("mechanical", 2, "Sensor Number", _ocr_val("sensor_number", "serial_number")))

    if any(kw in name_lower for kw in ("tag plate", "tag_plate", "model number")) and "sensor" not in name_lower:
        matches.append(("mechanical", 3, "Tag Plate Number", _ocr_val("tag_plate_number", "model_number", "part_number")))

    # --- Electrical ---
    if ("power supply" in name_lower or "supply check" in name_lower or ("voltage" in name_lower and "version" not in name_lower)):
        matches.append(("electrical", 0, "Power Supply", obs_symbol))

    if any(kw in name_lower for kw in ("power on", "boot", "display", "version, date", "date & time", "date and time")):
        matches.append(("electrical", 1, "Power On Check", _ocr_val("firmware_version", "software_version")))

    # --- Technical ---
    if "channel" in name_lower:
        matches.append(("technical", 0, "Channel", _ocr_val("channel_type")))

    # "Chlorine Sensor" / "Turbidity Sensor" (presence checks, not number reads)
    if "sensor" in name_lower and "number" not in name_lower and "serial" not in name_lower and "check" not in name_lower and "cleaning" not in name_lower:
        matches.append(("technical", 1, "Sensors/Electrodes", obs_symbol))

    if any(kw in name_lower for kw in ("4-20", "4 -20", "4-20ma", "ma output")):
        matches.append(("technical", 2, "Outputs 4-20mA", obs_symbol))

    if any(kw in name_lower for kw in ("rs485", "modbus", "rs 485")):
        matches.append(("technical", 3, "Outputs RS485", obs_symbol))

    if any(kw in name_lower for kw in ("calibration", "low and high", "rotameter")):
        matches.append(("technical", 4, "Check readings", obs_symbol))

    # --- Wiring (unmatched before — map to electrical section remarks) ---
    if "wiring" in name_lower:
        matches.append(("electrical", 0, "Power Supply", obs_symbol))

    # --- Sticker / label verifications → visual/labeling quality checks ---
    if any(kw in name_lower for kw in ("sticker", "label verification", "inlet label", "outlet", "drain")):
        matches.append(("technical", 1, "Sensors/Electrodes", obs_symbol))

    # --- Enclosure / Packing ---
    # Enclosure inspections directly map to packing checkpoints:
    #   Front/Outer/Right body → Visual Finish (surface quality) + Cleaning (dust check)
    #   Any enclosure fail/warning → Touch Up needed
    if "enclosure" in name_lower and any(kw in name_lower for kw in ("front", "outer", "right", "body")):
        packing_val = "Properly Done" if status == "pass" else ("Needs Attention" if status in ("fail", "warning") else "Not Done")
        matches.append(("packing", 0, "Visual Finish", packing_val))
        matches.append(("packing", 1, "Cleaning", packing_val))
        if status in ("fail", "warning"):
            matches.append(("packing", 2, "Touch Up", "Pending"))
        else:
            matches.append(("packing", 2, "Touch Up", "Not Required"))

    return matches


def _merge_extracted_into_report(report_data: dict, extracted: dict):
    """Merge Gemini-extracted identifiers/packing observations into the report sections.
    The extraction stores keys like 'identifiers_<step_id>' and 'packing_<step_id>'."""
    for key, values in extracted.items():
        if not isinstance(values, dict) or values.get("error"):
            continue
        if key.startswith("identifiers_"):
            mech = report_data.get("mechanical", [])
            if values.get("controller_number") and len(mech) > 1 and not mech[1].get("observation"):
                mech[1]["observation"] = values["controller_number"]
            if values.get("sensor_number") and len(mech) > 2 and not mech[2].get("observation"):
                mech[2]["observation"] = values["sensor_number"]
            if values.get("tag_plate_number") and len(mech) > 3 and not mech[3].get("observation"):
                mech[3]["observation"] = values["tag_plate_number"]
        elif key.startswith("packing_"):
            packing = report_data.get("packing", [])
            field_map = [
                ("finish_quality", 0),
                ("cleanliness", 1),
                ("touch_up_needed", 2),
                ("sensor_kit_present", 3),
                ("packing_quality", 4),
            ]
            for field, idx in field_map:
                val = values.get(field)
                if val and idx < len(packing) and not packing[idx].get("observation"):
                    packing[idx]["observation"] = str(val)


def _build_empty_report_sections():
    mechanical = [
        {"index": 0, "check_point": "Arrangement of Components", "observation": "", "remarks": ""},
        {"index": 1, "check_point": "Controller Number", "observation": "", "remarks": ""},
        {"index": 2, "check_point": "Sensor Number", "observation": "", "remarks": ""},
        {"index": 3, "check_point": "Tag Plate Number", "observation": "", "remarks": ""},
    ]
    electrical = [
        {"index": 0, "check_point": "Power Supply", "observation": "", "remarks": ""},
        {"index": 1, "check_point": "Power On Check", "observation": "", "remarks": ""},
    ]
    technical = [
        {"index": 0, "check_point": "Channel", "observation": "", "remarks": ""},
        {"index": 1, "check_point": "Sensors/Electrodes", "observation": "", "remarks": ""},
        {"index": 2, "check_point": "Outputs 4-20mA", "observation": "", "remarks": ""},
        {"index": 3, "check_point": "Outputs RS485", "observation": "", "remarks": ""},
        {"index": 4, "check_point": "Check readings", "observation": "", "remarks": ""},
    ]
    packing = [
        {"index": 0, "check_point": "Visual Finish", "observation": "", "remarks": ""},
        {"index": 1, "check_point": "Cleaning", "observation": "", "remarks": ""},
        {"index": 2, "check_point": "Touch Up", "observation": "", "remarks": ""},
        {"index": 3, "check_point": "Sensor/Electrode Cleaning Kit", "observation": "", "remarks": ""},
        {"index": 4, "check_point": "Sensor/Electrode Packing", "observation": "", "remarks": ""},
    ]
    return mechanical, electrical, technical, packing


def _build_sections_from_template(template):
    """Build report sections from a product type's report_template.
    Falls back to _build_empty_report_sections() if template is None."""
    if not template or not template.get("sections"):
        return _build_empty_report_sections(), None

    sections = {}
    for section_def in template["sections"]:
        key = section_def["key"]
        rows = []
        for idx, row_def in enumerate(section_def.get("rows", [])):
            rows.append({
                "index": idx,
                "check_point": row_def.get("particulars", ""),
                "observation": "",
                "remarks": "",
                "observationType": row_def.get("observationType", "symbol"),
            })
        sections[key] = rows
    return sections, template


def _get_observation_value(status, ai_analysis, ocr_text, observation_type, detected_values=None):
    """Determine observation value based on step status and observation type."""
    if detected_values is None:
        detected_values = (ai_analysis or {}).get("detected_values", {})
        if isinstance(detected_values, str):
            detected_values = {}

    # Status to symbol mapping
    if status == "pass":
        obs_symbol = "○"
    elif status == "fail":
        obs_symbol = "×"
    elif status == "warning":
        obs_symbol = "⊗"
    else:
        obs_symbol = "/"

    # For OCR/text types, prefer actual text values
    if observation_type == "text":
        if ocr_text:
            return ocr_text
        # Try detected_values
        candidates = []
        for k, v in detected_values.items():
            if isinstance(v, str) and v.strip() and len(v.strip()) > 2 and v.strip().lower() not in ("true", "false", "ok", "pass", "fail", "yes", "no", "none", "n/a"):
                candidates.append(v.strip())
            elif isinstance(v, (int, float)) and not isinstance(v, bool) and k.lower() not in ("confidence",):
                candidates.append(str(v))
        if candidates:
            return max(candidates, key=len)
        summary = (ai_analysis or {}).get("summary", "")
        if summary and len(summary) > 5 and any(c.isdigit() for c in summary):
            return summary[:100].strip()
        return obs_symbol

    # Packing-type observations
    if observation_type == "packing":
        if status == "pass":
            return "Properly Done"
        elif status in ("fail", "warning"):
            return "Needs Attention"
        else:
            return "Not Done"

    # Touchup-type observations
    if observation_type == "touchup":
        if status in ("fail", "warning"):
            return "Pending"
        elif status == "pass":
            return "Not Required"
        else:
            return "Not Required"

    # Inclusion-type observations
    if observation_type == "inclusion":
        if status == "pass":
            return "Included"
        elif status in ("fail", "warning"):
            return "Not Included"
        else:
            return "Not Included"

    # Default: symbol type
    return obs_symbol


@api_router.post("/tests/{test_id}/custom-qc-report/prepare")
async def prepare_custom_qc_report(test_id: str, background_tasks: BackgroundTasks, user: dict = Depends(get_current_user)):
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")

    existing_report = session.get("custom_qc_report")

    # Load product type + template
    report_template = None
    report_title = None
    session_field_mappings = {}
    product = await db.products.find_one({"id": session.get("product_id")}, {"_id": 0, "product_type_id": 1, "qc_session_mappings": 1})
    if product and product.get("product_type_id"):
        session_field_mappings = product.get("qc_session_mappings") or {}
        product_type = await db.product_types.find_one({"id": product["product_type_id"]}, {"_id": 0})
        if product_type:
            report_template = product_type.get("report_template")
            if report_template:
                report_title = (report_template.get("title") or product_type.get("name", "System Inspection Report"))

    # Auto-fill known keys from session data
    _AUTO_FILL = {
        "qc_engineer":         session.get("tester_name", ""),
        "date_of_inspection":  (session.get("completed_at") or session.get("started_at", "")).split("T")[0],
        "enclosure_serial_no": session.get("serial_number", ""),
    }

    # If template defines general_detail_fields, build from those; otherwise use defaults
    gd_fields = (report_template or {}).get("general_detail_fields") if report_template else None
    if gd_fields:
        general_details = {f["key"]: _AUTO_FILL.get(f["key"], "") for f in gd_fields}
    else:
        general_details = {
            "qc_engineer":         _AUTO_FILL["qc_engineer"],
            "date_of_inspection":  _AUTO_FILL["date_of_inspection"],
            "enclosure_serial_no": _AUTO_FILL["enclosure_serial_no"],
            "customer_name":       "",
            "customer_po_wo":      "",
            "asl_so_no":           "",
        }

    step_results = session.get("step_results", [])

    # Upgrade old templates so the new qc_mapping code path always runs
    if report_template:
        report_template = _normalize_template(report_template)

    if _is_new_template_schema(report_template):
        # ---- New template-driven path ----
        step_ids = [sr.get("step_id") for sr in step_results if sr.get("step_id")]
        step_defs = {}
        if step_ids:
            step_docs = await db.verification_steps.find(
                {"id": {"$in": step_ids}},
                {"_id": 0, "id": 1, "cv_task": 1, "qc_mapping": 1, "qc_mappings": 1}
            ).to_list(500)
            step_defs = {s["id"]: s for s in step_docs}

        sections = _build_qc_sections_new(report_template, session, step_results, step_defs, session_field_mappings)

        # If a saved report exists, overlay it:
        # - keep saved general_details (engineer may have filled them in)
        # - keep saved remarks and manually-entered observations for non-step_result rows
        # - always use freshly computed observation for step_result rows
        if existing_report:
            saved_gd = existing_report.get("general_details") or {}
            merged_gd = {**general_details, **{k: v for k, v in saved_gd.items() if v}}
            general_details = merged_gd
            saved_sections = existing_report.get("sections") or {}
            for sec_key, fresh_rows in sections.items():
                saved_rows = saved_sections.get(sec_key, [])
                for i, fresh_row in enumerate(fresh_rows):
                    saved_row = saved_rows[i] if i < len(saved_rows) else {}
                    # Always keep remarks from saved
                    if saved_row.get("remarks"):
                        fresh_row["remarks"] = saved_row["remarks"]
                    # For non-step_result rows keep saved observation if engineer filled it
                    if fresh_row.get("source") != "step_result" and saved_row.get("observation"):
                        fresh_row["observation"] = saved_row["observation"]

        report_data = {
            "general_details": general_details,
            "report_title": report_title,
            "report_template": report_template,
            "sections": sections,
            "extraction_done": False,
            "previously_saved": bool(existing_report),
        }

        # Merge any previously completed extraction
        existing_extracted = session.get("custom_qc_extracted")
        if existing_extracted and existing_extracted.get("status") not in ("error", "skipped"):
            _merge_new_extraction(report_data, existing_extracted, report_template)
            report_data["extraction_done"] = True
        elif existing_extracted:
            report_data["extraction_done"] = True
        else:
            background_tasks.add_task(_extract_details_for_qc_report, test_id)

    elif report_template and report_template.get("sections"):
        # ---- Old template format (rows have no 'id'/'source') — keyword fallback ----
        template_sections = {}
        for section_def in report_template["sections"]:
            key = section_def["key"]
            rows = []
            for idx, row_def in enumerate(section_def.get("rows", [])):
                rows.append({
                    "index": idx,
                    "check_point": row_def.get("particulars", row_def.get("label", "")),
                    "observation": "",
                    "remarks": "",
                    "observationType": row_def.get("observationType", "symbol"),
                })
            template_sections[key] = rows

        step_ids = [sr.get("step_id") for sr in step_results if sr.get("step_id")]
        step_defs_legacy = {}
        if step_ids:
            step_docs = await db.verification_steps.find(
                {"id": {"$in": step_ids}}, {"_id": 0, "id": 1, "report_mapping": 1}
            ).to_list(500)
            step_defs_legacy = {s["id"]: s for s in step_docs}

        _SYMBOLS = {"○", "×", "⊗", "/"}

        def _write_to_row(target, obs_str):
            existing = target["observation"]
            is_new_sym = obs_str in _SYMBOLS
            is_exist_sym = existing in _SYMBOLS or not existing
            if not existing:
                target["observation"] = obs_str
            elif not is_new_sym and is_exist_sym:
                target["observation"] = obs_str
            elif is_new_sym and not is_exist_sym:
                pass
            else:
                if obs_str not in existing:
                    target["observation"] += f", {obs_str}"

        for sr in step_results:
            sname = sr.get("step_name", "")
            status = sr.get("status", "pending")
            ai = sr.get("ai_analysis") or {}
            ocr = sr.get("ocr_text")
            step_def = step_defs_legacy.get(sr.get("step_id"), {})
            mapping = step_def.get("report_mapping")
            if mapping and mapping.get("section") in template_sections:
                sec = mapping["section"]
                idx = mapping.get("row_index", 0)
                rows = template_sections[sec]
                if idx < len(rows):
                    obs = _get_observation_value(status, ai, ocr, rows[idx].get("observationType", "symbol"))
                    _write_to_row(rows[idx], str(obs))
            else:
                for sec, idx, _cp, obs in _categorize_step_to_sections(sname, status, ai, ocr):
                    if sec in template_sections and idx < len(template_sections[sec]):
                        _write_to_row(template_sections[sec][idx], str(obs))

        report_data = {
            "general_details": general_details,
            "report_title": report_title,
            "report_template": report_template,
            "sections": template_sections,
            "extraction_done": False,
        }
        existing_extracted = session.get("custom_qc_extracted")
        if existing_extracted:
            if existing_extracted.get("status") not in ("error", "skipped"):
                _merge_extracted_into_report(report_data, existing_extracted)
            report_data["extraction_done"] = True
        else:
            background_tasks.add_task(_extract_details_for_qc_report, test_id)

    else:
        # ---- Legacy hardcoded path (no template at all) ----
        mechanical, electrical, technical, packing = _build_empty_report_sections()
        sensor_count = session.get("sensor_count", 1)
        try:
            sc = int(sensor_count)
        except (ValueError, TypeError):
            sc = 1
        technical[0]["observation"] = "Dual" if sc >= 2 else "Single"

        _SYMBOLS = {"○", "×", "⊗", "/"}

        def _write_legacy(target, obs_str):
            existing = target["observation"]
            is_new_sym = obs_str in _SYMBOLS
            is_exist_sym = existing in _SYMBOLS or not existing
            if not existing:
                target["observation"] = obs_str
            elif not is_new_sym and is_exist_sym:
                target["observation"] = obs_str
            elif is_new_sym and not is_exist_sym:
                pass
            else:
                if obs_str not in existing:
                    target["observation"] += f", {obs_str}"

        for sr in step_results:
            sname = sr.get("step_name", "")
            status = sr.get("status", "pending")
            ai = sr.get("ai_analysis") or {}
            ocr = sr.get("ocr_text")
            for sec, idx, _cp, obs in _categorize_step_to_sections(sname, status, ai, ocr):
                tgt = None
                if sec == "mechanical" and idx < len(mechanical): tgt = mechanical[idx]
                elif sec == "electrical" and idx < len(electrical): tgt = electrical[idx]
                elif sec == "technical" and idx < len(technical): tgt = technical[idx]
                elif sec == "packing" and idx < len(packing): tgt = packing[idx]
                if tgt:
                    _write_legacy(tgt, str(obs))

        report_data = {
            "general_details": general_details,
            "mechanical": mechanical,
            "electrical": electrical,
            "technical": technical,
            "packing": packing,
            "extraction_done": False,
        }
        existing_extracted = session.get("custom_qc_extracted")
        if existing_extracted:
            if existing_extracted.get("status") not in ("error", "skipped"):
                _merge_extracted_into_report(report_data, existing_extracted)
            report_data["extraction_done"] = True
        else:
            background_tasks.add_task(_extract_details_for_qc_report, test_id)

    return report_data


def _merge_new_extraction(report_data: dict, extracted: dict, template: dict):
    """Merge new-format extracted data ({ sec__row__step: {key: val} }) into report sections."""
    sections = report_data.get("sections", {})
    sep_map = {}  # (sec_key, row_id) -> separator
    for sec in template.get("sections", []):
        for row_def in sec.get("rows", []):
            sep_map[(sec["key"], row_def["id"])] = row_def.get("separator", ", ")

    # Group values by (section_key, row_id)
    grouped = {}
    for store_key, values in extracted.items():
        if not isinstance(values, dict) or values.get("error"):
            continue
        parts = store_key.split("__")
        if len(parts) < 2:
            continue
        sec_key, row_id = parts[0], parts[1]
        extraction_key = values.get("_extraction_key")
        val = values.get(extraction_key) if extraction_key else None
        if val is None:
            # Try any non-meta value
            val = next((str(v) for k, v in values.items() if k != "_extraction_key" and v), None)
        if val:
            grouped.setdefault((sec_key, row_id), []).append(str(val))

    for (sec_key, row_id), vals in grouped.items():
        rows = sections.get(sec_key, [])
        target = next((r for r in rows if r.get("id") == row_id), None)
        if target and not target.get("observation"):
            sep = sep_map.get((sec_key, row_id), ", ")
            target["observation"] = sep.join(v for v in vals if v not in (target.get("observation") or "").split(sep))


async def _extract_details_for_qc_report(test_id: str):
    """Background task: for each empty text row in the QC template, send a targeted
    Gemini prompt using the row's extractionKey to get a clean, focused value."""
    import json as _json
    try:
        from google import genai as google_genai

        api_key = os.environ.get('GEMINI_API_KEY', '').strip()
        if not api_key or len(api_key) < 30:
            logger.warning("[CustomQC] Gemini API key not configured, skipping extraction")
            await db.test_sessions.update_one(
                {"id": test_id},
                {"$set": {"custom_qc_extracted": {"status": "skipped", "reason": "Gemini API key not configured"}}}
            )
            return

        session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
        if not session:
            return

        # Load template
        report_template = None
        product = await db.products.find_one({"id": session.get("product_id")}, {"_id": 0, "product_type_id": 1})
        if product and product.get("product_type_id"):
            pt = await db.product_types.find_one({"id": product["product_type_id"]}, {"_id": 0, "report_template": 1})
            if pt:
                report_template = pt.get("report_template")

        step_results = session.get("step_results", [])
        step_ids = [sr.get("step_id") for sr in step_results if sr.get("step_id")]
        step_defs = {}
        if step_ids:
            step_docs = await db.verification_steps.find(
                {"id": {"$in": step_ids}}, {"_id": 0, "id": 1, "qc_mapping": 1, "qc_mappings": 1}
            ).to_list(500)
            step_defs = {s["id"]: s for s in step_docs}

        # Normalize template so old-schema rows get ids/source
        if report_template:
            report_template = _normalize_template(report_template)

        # Build lookup: (section_key, row_id) -> list of step_results with images
        row_to_steps = {}
        for sr in step_results:
            if not sr.get("captured_image_base64"):
                continue
            step_def = step_defs.get(sr.get("step_id"), {})
            qm = step_def.get("qc_mapping")
            if not qm or not isinstance(qm, dict):
                continue
            key = (qm.get("section_key"), qm.get("row_id"))
            if key[0] and key[1]:
                row_to_steps.setdefault(key, []).append(sr)

        genai_client = google_genai.Client(api_key=api_key)
        extracted = {}

        if _is_new_template_schema(report_template):
            # Build row label lookup from template
            row_labels = {}
            for section_def in report_template.get("sections", []):
                for row_def in section_def.get("rows", []):
                    row_labels[(section_def["key"], row_def["id"])] = row_def.get("label", row_def["id"])

            # Drive extraction from steps: each step that has extraction_key in its qc_mapping
            for step_id, step_def in step_defs.items():
                qm = step_def.get("qc_mapping")
                if not qm or not isinstance(qm, dict):
                    continue
                extraction_key = qm.get("extraction_key")
                if not extraction_key:
                    continue
                sec_key = qm.get("section_key")
                row_id = qm.get("row_id")
                if not sec_key or not row_id:
                    continue
                label = row_labels.get((sec_key, row_id), row_id)
                # Only process step_results that belong to this specific step
                sr_for_step = [sr for sr in row_to_steps.get((sec_key, row_id), []) if sr.get("step_id") == step_id]

                for sr in sr_for_step:
                    store_key = f"{sec_key}__{row_id}__{sr.get('step_id', 'unknown')}"
                    prompt = (
                        f"Extract the '{label}' from this image.\n"
                        f"Return JSON with exactly one key: {{\"{extraction_key}\": \"<value>\"}}.\n"
                        f"Return only the value as a plain string (no booleans, no descriptions).\n"
                        f"If not visible or unreadable, return {{\"{extraction_key}\": null}}."
                    )
                    try:
                        img_b64 = sr["captured_image_base64"]
                        content_parts = [
                            {"text": prompt},
                            {"inline_data": {"mime_type": "image/jpeg", "data": img_b64}}
                        ]
                        response = genai_client.models.generate_content(
                            model=GEMINI_MODEL,
                            contents=[{"parts": content_parts}]
                        )
                        raw = response.text.strip()
                        if "```json" in raw:
                            raw = raw.split("```json")[1].split("```")[0]
                        elif "```" in raw:
                            raw = raw.split("```")[1].split("```")[0]
                        result = _json.loads(raw)
                        result["_extraction_key"] = extraction_key
                        extracted[store_key] = result
                        logger.info(f"[CustomQC] Extracted '{label}' for row {row_id}: {result.get(extraction_key)}")
                    except Exception as e:
                        logger.warning(f"[CustomQC] Extraction failed for step '{step_id}' row '{row_id}': {e}")
                        extracted[store_key] = {"error": str(e), "_extraction_key": extraction_key}
        else:
            # Legacy extraction for old-format templates
            for sr in step_results:
                image_b64 = sr.get("captured_image_base64")
                if not image_b64:
                    continue
                name_lower = sr.get("step_name", "").lower()
                prompt = extract_key = None
                if any(kw in name_lower for kw in ("controller", "sensor", "tag", "plate", "label", "serial")):
                    prompt = ("Extract controller model/serial number, sensor serial number, tag plate number. "
                              "Return JSON: {controller_number, sensor_number, tag_plate_number}. Null if not visible.")
                    extract_key = f"identifiers_{sr.get('step_id', name_lower)}"
                elif any(kw in name_lower for kw in ("pack", "finish", "clean", "kit")):
                    prompt = ("Assess: visual finish quality, cleanliness, touch-up needed, sensor kit presence, packing quality. "
                              "Return JSON: {finish_quality, cleanliness, touch_up_needed, sensor_kit_present, packing_quality}.")
                    extract_key = f"packing_{sr.get('step_id', name_lower)}"
                if not prompt:
                    continue
                try:
                    content_parts = [{"text": prompt}, {"inline_data": {"mime_type": "image/jpeg", "data": image_b64}}]
                    response = genai_client.models.generate_content(model=GEMINI_MODEL, contents=[{"parts": content_parts}])
                    raw = response.text.strip()
                    if "```json" in raw: raw = raw.split("```json")[1].split("```")[0]
                    elif "```" in raw: raw = raw.split("```")[1].split("```")[0]
                    extracted[extract_key] = _json.loads(raw)
                except Exception as e:
                    extracted[extract_key] = {"error": str(e)}

        await db.test_sessions.update_one(
            {"id": test_id},
            {"$set": {"custom_qc_extracted": extracted}}
        )
        logger.info(f"[CustomQC] Extraction complete for {test_id[:8]}, {len(extracted)} entries")

    except Exception as e:
        logger.error(f"[CustomQC] Background extraction failed for {test_id[:8]}: {e}")
        await db.test_sessions.update_one(
            {"id": test_id},
            {"$set": {"custom_qc_extracted": {"status": "error", "reason": str(e)}}}
        )


@api_router.get("/tests/{test_id}/custom-qc-report/extraction-status")
async def get_extraction_status(test_id: str, user: dict = Depends(get_current_user)):
    session = await db.test_sessions.find_one(
        {"id": test_id}, {"_id": 0, "custom_qc_extracted": 1, "product_id": 1}
    )
    extracted = (session or {}).get("custom_qc_extracted")
    if not extracted:
        return {"status": "extracting", "extracted_data": None}
    if extracted.get("status") in ("skipped", "error"):
        return {"status": "complete", "extracted_data": None}

    # Detect format: new keys contain "__", legacy use "identifiers_" / "packing_" prefixes
    is_new_format = any("__" in k for k in extracted if not k.startswith("_"))

    if is_new_format:
        # Load template for separator info
        report_template = None
        product = await db.products.find_one({"id": session.get("product_id")}, {"_id": 0, "product_type_id": 1})
        if product and product.get("product_type_id"):
            pt = await db.product_types.find_one({"id": product["product_type_id"]}, {"_id": 0, "report_template": 1})
            if pt:
                report_template = pt.get("report_template")

        sep_map = {}
        if report_template:
            for sec in report_template.get("sections", []):
                for row_def in sec.get("rows", []):
                    sep_map[(sec["key"], row_def["id"])] = row_def.get("separator", ", ")

        grouped = {}
        for store_key, values in extracted.items():
            if store_key.startswith("_") or not isinstance(values, dict) or values.get("error"):
                continue
            parts = store_key.split("__")
            if len(parts) < 2:
                continue
            sec_key, row_id = parts[0], parts[1]
            extraction_key = values.get("_extraction_key")
            val = values.get(extraction_key) if extraction_key else None
            if val is None:
                val = next((str(v) for k, v in values.items() if k != "_extraction_key" and v and str(v).lower() not in ("true", "false", "null", "none")), None)
            if val:
                grouped.setdefault((sec_key, row_id), []).append(str(val))

        merged = {}
        for (sec_key, row_id), vals in grouped.items():
            sep = sep_map.get((sec_key, row_id), ", ")
            unique_vals = list(dict.fromkeys(vals))  # preserve order, deduplicate
            merged.setdefault(sec_key, {})[row_id] = sep.join(unique_vals)

        return {"status": "complete", "extracted_data": merged}

    else:
        # Legacy format
        merged = {"mechanical": {}, "packing": {}}
        for key, values in extracted.items():
            if not isinstance(values, dict) or values.get("error"):
                continue
            if key.startswith("identifiers_"):
                if values.get("controller_number"): merged["mechanical"][1] = values["controller_number"]
                if values.get("sensor_number"): merged["mechanical"][2] = values["sensor_number"]
                if values.get("tag_plate_number"): merged["mechanical"][3] = values["tag_plate_number"]
            elif key.startswith("packing_"):
                for field, idx in {"finish_quality": 0, "cleanliness": 1, "touch_up_needed": 2, "sensor_kit_present": 3, "packing_quality": 4}.items():
                    if values.get(field):
                        merged["packing"][idx] = str(values[field])
        return {"status": "complete", "extracted_data": merged}


@api_router.post("/tests/{test_id}/custom-qc-report/save")
async def save_custom_qc_report(test_id: str, report_data: CustomQCReportSave, user: dict = Depends(get_current_user)):
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0, "id": 1})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")
    await db.test_sessions.update_one(
        {"id": test_id},
        {"$set": {
            "custom_qc_report": report_data.dict(),
            "custom_qc_report_saved_at": datetime.now(timezone.utc).isoformat(),
            "custom_qc_report_saved_by": user["name"]
        }}
    )
    return {"status": "saved"}


@api_router.get("/tests/{test_id}/custom-qc-report/pdf")
async def generate_custom_qc_report_pdf(test_id: str, user: dict = Depends(get_current_user)):
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")
    report_data = session.get("custom_qc_report")
    if not report_data:
        raise HTTPException(status_code=400, detail="Custom QC report not saved yet. Please prepare and save first.")
    try:
        from custom_qc_pdf_builder import build_custom_qc_report
        pdf_bytes = build_custom_qc_report(report_data)
    except Exception as e:
        logger.error(f"[CustomQC] PDF generation failed for test {test_id[:8]}: {e}")
        raise HTTPException(status_code=500, detail=f"PDF generation failed: {str(e)}")
    serial = session.get('serial_number', test_id[:8]).replace('/', '-')
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=custom_qc_report_{serial}.pdf"}
    )

# Include the router in the main app
app.include_router(api_router)

cors_origins_str = os.environ.get('CORS_ORIGINS', 'http://localhost:3000')
cors_origins = [o.strip() for o in cors_origins_str.split(',') if o.strip() and o.strip() != '*']

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=cors_origins if cors_origins else [],
    allow_origin_regex=None,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()

