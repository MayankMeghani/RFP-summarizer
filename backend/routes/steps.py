import uuid
import logging
from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, HTTPException, Depends

from db import db
from models import (
    VerificationStepCreate, VerificationStepResponse,
    ParameterCreate, ParameterResponse,
    CompressionSettings,
)
from services.auth import get_current_user, require_admin, log_operation
from services.ocr_validation import process_rules as ocr_process_rules

logger = logging.getLogger(__name__)
router = APIRouter()


# ==================== VERIFICATION STEP ENDPOINTS ====================

async def enrich_step_with_phase(step: dict) -> dict:
    if step.get("phase_id"):
        phase = await db.phases.find_one({"id": step["phase_id"]}, {"_id": 0})
        if phase:
            step["phase_name"] = phase["name"]
            step["phase_color"] = phase["color"]
    return step


def _enrich_ocr_validation(step_dict: dict) -> dict:
    """Derive anchor/shape for OCR rules at config time."""
    ocr = step_dict.get("ocr_validation")
    if ocr and ocr.get("enabled") and ocr.get("rules"):
        step_dict["ocr_validation"]["rules"] = ocr_process_rules(ocr["rules"])
    return step_dict


@router.post("/steps", response_model=VerificationStepResponse)
async def create_step(step: VerificationStepCreate, user: dict = Depends(require_admin)):
    step_doc = _enrich_ocr_validation({
        "id": str(uuid.uuid4()),
        **step.model_dump(),
        "created_at": datetime.now(timezone.utc).isoformat()
    })
    await db.verification_steps.insert_one(step_doc)
    step_doc = await enrich_step_with_phase(step_doc)
    return VerificationStepResponse(**step_doc)


@router.get("/steps", response_model=List[VerificationStepResponse])
async def get_steps(product_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    query = {"product_id": product_id} if product_id else {}
    steps = await db.verification_steps.find(query, {"_id": 0}).sort("step_number", 1).to_list(100)
    enriched = []
    for s in steps:
        s = await enrich_step_with_phase(s)
        enriched.append(VerificationStepResponse(**s))
    return enriched


@router.get("/steps/{step_id}", response_model=VerificationStepResponse)
async def get_step(step_id: str, user: dict = Depends(get_current_user)):
    step = await db.verification_steps.find_one({"id": step_id}, {"_id": 0})
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")
    step = await enrich_step_with_phase(step)
    return VerificationStepResponse(**step)


@router.put("/steps/{step_id}", response_model=VerificationStepResponse)
async def update_step(step_id: str, step: VerificationStepCreate, user: dict = Depends(require_admin)):
    existing = await db.verification_steps.find_one({"id": step_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Step not found")

    enriched = _enrich_ocr_validation(step.model_dump())
    await db.verification_steps.update_one({"id": step_id}, {"$set": enriched})
    updated = await db.verification_steps.find_one({"id": step_id}, {"_id": 0})
    updated = await enrich_step_with_phase(updated)
    return VerificationStepResponse(**updated)


@router.delete("/steps/{step_id}")
async def delete_step(step_id: str, user: dict = Depends(require_admin)):
    result = await db.verification_steps.delete_one({"id": step_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Step not found")
    return {"message": "Step deleted"}


# ==================== PARAMETER ENDPOINTS ====================

@router.post("/parameters", response_model=ParameterResponse)
async def create_parameter(param: ParameterCreate, user: dict = Depends(require_admin)):
    param_doc = {
        "id": str(uuid.uuid4()),
        **param.model_dump(),
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    await db.parameters.insert_one(param_doc)
    return ParameterResponse(**param_doc)


@router.get("/parameters", response_model=List[ParameterResponse])
async def get_parameters(user: dict = Depends(get_current_user)):
    params = await db.parameters.find({}, {"_id": 0}).to_list(100)
    return [ParameterResponse(**p) for p in params]


@router.put("/parameters/{param_id}", response_model=ParameterResponse)
async def update_parameter(param_id: str, param: ParameterCreate, user: dict = Depends(require_admin)):
    existing = await db.parameters.find_one({"id": param_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Parameter not found")

    await db.parameters.update_one({"id": param_id}, {"$set": param.model_dump()})
    updated = await db.parameters.find_one({"id": param_id}, {"_id": 0})
    return ParameterResponse(**updated)


@router.delete("/parameters/{param_id}")
async def delete_parameter(param_id: str, user: dict = Depends(require_admin)):
    result = await db.parameters.delete_one({"id": param_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Parameter not found")
    return {"message": "Parameter deleted"}


# ==================== COMPRESSION SETTINGS ENDPOINTS ====================

@router.get("/settings/compression")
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


@router.put("/settings/compression")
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
