import os
import logging
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# JWT
JWT_SECRET = os.environ.get('JWT_SECRET_KEY', '')
if not JWT_SECRET:
    JWT_SECRET = 'dev-only-secret-change-in-production'
    logging.warning("[SECURITY] JWT_SECRET_KEY not set! Using insecure default. Set JWT_SECRET_KEY env var in production.")
JWT_ALGORITHM = "HS256"
JWT_EXPIRATION_HOURS = 24

COOKIE_NAME = "access_token"
COOKIE_MAX_AGE = JWT_EXPIRATION_HOURS * 3600

FRONTEND_URL = os.environ.get('FRONTEND_URL', 'http://localhost:3000')
COOKIE_SECURE = FRONTEND_URL.startswith('https://')
COOKIE_SAMESITE = "none" if COOKIE_SECURE else "lax"

# Gemini
GEMINI_MODEL = os.environ.get('GEMINI_MODEL', 'gemini-flash-latest')

# Azure AI Document Intelligence (OCR)
AZURE_DOCUMENT_AI_ENDPOINT = os.environ.get(
    'AZURE_DOCUMENT_AI_ENDPOINT', 'https://skyai-document-ai.cognitiveservices.azure.com'
).rstrip('/')
AZURE_DOCUMENT_AI_KEY = os.environ.get('AZURE_DOCUMENT_AI_KEY', '')
if not AZURE_DOCUMENT_AI_KEY:
    logging.warning("[OCR] AZURE_DOCUMENT_AI_KEY not set! OCR-config steps will fail until it is added to .env.")

# Set to a local directory path to dump screen-detection crops/composite
# images/OCR results per request for debugging — leave unset in production.
# A relative path is resolved against the backend directory (ROOT_DIR), not
# whatever the server process's cwd happens to be — otherwise, e.g. running
# uvicorn from inside backend/ with OCR_DEBUG_DIR=backend/model/Debug would
# silently double up into backend/backend/model/Debug.
_ocr_debug_dir = os.environ.get('OCR_DEBUG_DIR', '').strip()
OCR_DEBUG_DIR = str(ROOT_DIR / _ocr_debug_dir) if _ocr_debug_dir else ''

# S3-compatible storage (DigitalOcean Spaces)
S3_ENDPOINT = os.environ.get('S3_ENDPOINT', 'https://sgp1.digitaloceanspaces.com')
S3_BUCKET = os.environ.get('S3_BUCKET', 'verify-pro')
S3_ACCESS_KEY = os.environ.get('S3_ACCESS_KEY', '')
S3_SECRET_KEY = os.environ.get('S3_SECRET_KEY', '')
S3_CDN_URL = os.environ.get('S3_CDN_URL', f'https://{S3_BUCKET}.sgp1.digitaloceanspaces.com')
