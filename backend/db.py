import os
import logging
from motor.motor_asyncio import AsyncIOMotorClient
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

logger = logging.getLogger(__name__)

mongo_url = os.environ.get('MONGO_URL')
client = AsyncIOMotorClient(mongo_url)

try:
    db = client.get_default_database()
    logging.info(f"[DB] Using database from MONGO_URL: '{db.name}'")
except Exception:
    _fallback = os.environ.get('DB_NAME', 'test_database')
    db = client[_fallback]
    logging.info(f"[DB] No database in MONGO_URL, using DB_NAME: '{_fallback}'")


async def verify_db_access():
    """Auto-detect the correct authorized database on startup."""
    global db
    try:
        await db.command({"count": "users", "query": {}})
        logger.info(f"[DB] Database '{db.name}' is accessible")
        return
    except Exception:
        logger.warning(f"[DB] Configured database '{db.name}' not authorized, auto-detecting...")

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


async def close_db():
    client.close()
