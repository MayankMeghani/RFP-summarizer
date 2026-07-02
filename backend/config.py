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

# S3-compatible storage (DigitalOcean Spaces)
S3_ENDPOINT = os.environ.get('S3_ENDPOINT', 'https://sgp1.digitaloceanspaces.com')
S3_BUCKET = os.environ.get('S3_BUCKET', 'verify-pro')
S3_ACCESS_KEY = os.environ.get('S3_ACCESS_KEY', '')
S3_SECRET_KEY = os.environ.get('S3_SECRET_KEY', '')
S3_CDN_URL = os.environ.get('S3_CDN_URL', f'https://{S3_BUCKET}.sgp1.digitaloceanspaces.com')
