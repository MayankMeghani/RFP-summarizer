import os
import logging
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, APIRouter
from starlette.middleware.cors import CORSMiddleware

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

from db import verify_db_access, close_db
from config import GEMINI_MODEL

# Configure logging early so startup event can use logger.
# force=True guarantees this actually takes effect even if uvicorn's own
# startup already attached handlers to the root logger first (basicConfig is
# a documented no-op otherwise) — without it, every logger.info() call in the
# app's own modules can silently go nowhere while uvicorn's own access logs
# (which have their own dedicated handler) keep showing up fine.
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', force=True)
logger = logging.getLogger(__name__)

# Startup diagnostic: verify critical env vars
_gemini_key = os.environ.get('GEMINI_API_KEY', '').strip()
if _gemini_key and len(_gemini_key) > 50:
    logger.info(f"[STARTUP] GEMINI_API_KEY loaded: {_gemini_key[:8]}...{_gemini_key[-4:]} (len={len(_gemini_key)})")
elif _gemini_key:
    logger.error(f"[STARTUP] GEMINI_API_KEY appears INVALID (len={len(_gemini_key)}, starts='{_gemini_key[:8]}'). Looks like a placeholder — set a real key!")
else:
    logger.error("[STARTUP] GEMINI_API_KEY is NOT configured!")

# Create the main app
app = FastAPI(title="Product Verification System")

def _custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    from fastapi.openapi.utils import get_openapi
    schema = get_openapi(title=app.title, version="1.0.0", routes=app.routes)
    schema["openapi"] = "3.0.3"
    app.openapi_schema = schema
    return schema

app.openapi = _custom_openapi

@app.on_event("startup")
async def startup():
    await verify_db_access()
    try:
        api_key = os.environ.get('GEMINI_API_KEY', '').strip()
        if api_key and len(api_key) > 50:
            from google import genai as google_genai
            _client = google_genai.Client(api_key=api_key)
            _client.models.generate_content(model=GEMINI_MODEL, contents="hi")
            logger.info(f"[STARTUP] Gemini pre-warmed with model={GEMINI_MODEL}")
    except Exception as e:
        logger.warning(f"[STARTUP] Gemini pre-warm failed (non-critical): {e}")
    from services.scheduler import start_scheduler
    await start_scheduler()

@app.on_event("shutdown")
async def shutdown():
    from services.scheduler import stop_scheduler
    stop_scheduler()
    await close_db()

# Create a router with the /api prefix
api_router = APIRouter(prefix="/api")

from routes.auth import router as auth_router
from routes.products import router as products_router
from routes.steps import router as steps_router
from routes.tests import router as tests_router
from routes.analytics import router as analytics_router
from routes.admin import router as admin_router
from routes.reports import router as reports_router
from routes.ocr import router as ocr_router

api_router.include_router(auth_router)
api_router.include_router(products_router)
api_router.include_router(steps_router)
api_router.include_router(tests_router)
api_router.include_router(analytics_router)
api_router.include_router(admin_router)
api_router.include_router(reports_router)
api_router.include_router(ocr_router)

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
