import uuid
import logging
from datetime import datetime, timezone
from typing import List
from fastapi import APIRouter, HTTPException, Depends, Response

from db import db
from config import COOKIE_NAME, COOKIE_MAX_AGE, COOKIE_SECURE, COOKIE_SAMESITE, GEMINI_MODEL
from models import UserCreate, UserLogin, UserResponse, HelpChatRequest
from services.auth import (
    hash_password, verify_password, create_token,
    log_operation, get_current_user, require_admin,
)
from services.ai import chat_with_ai

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/help/chat")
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


# ==================== AUTH ====================

@router.post("/auth/register", response_model=dict)
async def register(user: UserCreate):
    existing = await db.users.find_one({"email": user.email})
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")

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


@router.post("/auth/login", response_model=dict)
async def login(credentials: UserLogin, response: Response):
    user = await db.users.find_one({"email": credentials.email}, {"_id": 0})
    if not user or not verify_password(credentials.password, user["password"]):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    token = create_token(user["id"], user["email"], user["role"])

    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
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


@router.get("/auth/me", response_model=UserResponse)
async def get_me(user: dict = Depends(get_current_user)):
    return UserResponse(
        id=user["id"],
        email=user["email"],
        name=user["name"],
        role=user["role"],
        created_at=user["created_at"]
    )


@router.post("/auth/logout")
async def logout(response: Response):
    response.delete_cookie(key=COOKIE_NAME, path="/", samesite=COOKIE_SAMESITE, secure=COOKIE_SECURE)
    return {"message": "Logged out"}


# ==================== USER MANAGEMENT ====================

@router.get("/users", response_model=List[dict])
async def get_users(user: dict = Depends(require_admin)):
    users = await db.users.find({}, {"_id": 0, "password": 0}).sort("created_at", -1).to_list(100)
    return users


@router.post("/users", response_model=dict)
async def create_user(new_user: UserCreate, user: dict = Depends(require_admin)):
    existing = await db.users.find_one({"email": new_user.email})
    if existing:
        raise HTTPException(status_code=400, detail="Email already exists")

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


@router.put("/users/{user_id}", response_model=dict)
async def update_user(user_id: str, update_data: dict, user: dict = Depends(require_admin)):
    target_user = await db.users.find_one({"id": user_id})
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")

    if target_user["role"] == "superadmin" and user["role"] != "superadmin":
        raise HTTPException(status_code=403, detail="Only Super Admins can edit Super Admin accounts")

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


@router.delete("/users/{user_id}")
async def delete_user(user_id: str, user: dict = Depends(require_admin)):
    target_user = await db.users.find_one({"id": user_id})
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")

    if target_user["id"] == user["id"]:
        raise HTTPException(status_code=400, detail="Cannot delete your own account")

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
