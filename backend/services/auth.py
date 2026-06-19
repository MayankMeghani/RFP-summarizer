import uuid
import logging
import bcrypt
import jwt
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass
from fastapi import HTTPException, Request, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from config import JWT_SECRET, JWT_ALGORITHM, JWT_EXPIRATION_HOURS, COOKIE_NAME
from db import db
from models.user import ROLE_HIERARCHY

logger = logging.getLogger(__name__)
security = HTTPBearer(auto_error=False)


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
    """Log operation for superadmin monitoring."""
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
    if credentials and credentials.credentials and credentials.credentials not in ("null", "undefined", ""):
        token = credentials.credentials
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
    """Requires admin or superadmin role."""
    if user["role"] not in ["admin", "superadmin"]:
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


async def require_superadmin(user: dict = Depends(get_current_user)):
    """Requires superadmin role only."""
    if user["role"] != "superadmin":
        raise HTTPException(status_code=403, detail="Super Admin access required")
    return user
