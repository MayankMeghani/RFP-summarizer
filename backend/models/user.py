from pydantic import BaseModel, EmailStr
from typing import Optional, Dict, Any

ROLE_HIERARCHY = {
    "superadmin": 3,
    "admin": 2,
    "quality_engineer": 1
}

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
