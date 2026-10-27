import asyncio
import uuid
import re
import logging
import base64
from io import BytesIO
from datetime import datetime, timezone, timedelta
from typing import List, Optional
from fastapi import APIRouter, HTTPException, Depends, UploadFile, File, Form

from db import db
from models import CV_TASK_TEMPLATES, StepReferenceImage, ReferenceImageUpdate, MAX_IMAGE_SIZE_BYTES
from services.auth import get_current_user, require_admin, require_superadmin, log_operation
from services.storage import upload_to_s3, upload_base64_to_s3, s3_enabled
from services.ai import _prepare_ref_image_for_ai

logger = logging.getLogger(__name__)
router = APIRouter()

# ==================== CV TASK TEMPLATES ENDPOINT ====================

@router.get("/cv-templates")
async def get_cv_templates(user: dict = Depends(get_current_user)):
    """Get all CV task templates with descriptions"""
    return CV_TASK_TEMPLATES

@router.get("/cv-templates/{template_key}")
async def get_cv_template(template_key: str, user: dict = Depends(get_current_user)):
    """Get a specific CV task template"""
    if template_key not in CV_TASK_TEMPLATES:
        raise HTTPException(status_code=404, detail="Template not found")
    return {template_key: CV_TASK_TEMPLATES[template_key]}

# ==================== OPERATION LOGS ENDPOINTS (SUPERADMIN ONLY) ====================

@router.get("/operation-logs")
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

@router.get("/operation-logs/stats")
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

@router.delete("/operation-logs/clear")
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


# ==================== TOKEN USAGE (NOC) ====================

@router.get("/noc/token-usage")
async def get_token_usage_stats(days: int = 30, user: dict = Depends(require_superadmin)):
    """Aggregate Gemini token usage across test sessions and deleted tests for the NOC dashboard."""
    from collections import defaultdict
    now = datetime.now(timezone.utc)
    if days == 0:
        cutoff = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    else:
        cutoff = (now - timedelta(days=days)).isoformat()

    sessions = await db.test_sessions.find(
        {"started_at": {"$gte": cutoff}, "token_usage": {"$exists": True, "$ne": None}},
        {"_id": 0, "id": 1, "token_usage": 1, "product_name": 1, "serial_number": 1, "tester_name": 1, "started_at": 1}
    ).to_list(5000)

    _latency_match = {
        "step_results.ai_elapsed_ms": {"$exists": True, "$ne": None},
        "step_results.ai_analysis.source": {"$not": {"$in": ["ocr_validation", "cv_gauge_reader"]}},
    }

    # Latency by model
    latency_by_model = await db.test_sessions.aggregate([
        {"$match": {"started_at": {"$gte": cutoff}}},
        {"$unwind": "$step_results"},
        {"$match": _latency_match},
        {"$group": {
            "_id": "$step_results.ai_analysis.ai_model",
            "avg_ms": {"$avg": "$step_results.ai_elapsed_ms"},
            "min_ms": {"$min": "$step_results.ai_elapsed_ms"},
            "max_ms": {"$max": "$step_results.ai_elapsed_ms"},
            "count": {"$sum": 1},
        }},
        {"$sort": {"count": -1}},
    ]).to_list(20)

    # Tokens by model
    tokens_by_model = await db.test_sessions.aggregate([
        {"$match": {"started_at": {"$gte": cutoff}}},
        {"$unwind": "$step_results"},
        {"$match": {"step_results.token_usage": {"$exists": True, "$ne": None}}},
        {"$group": {
            "_id": "$step_results.ai_analysis.ai_model",
            "prompt_tokens": {"$sum": "$step_results.token_usage.prompt_tokens"},
            "output_tokens": {"$sum": "$step_results.token_usage.output_tokens"},
            "total_tokens": {"$sum": "$step_results.token_usage.total_tokens"},
            "step_count": {"$sum": 1},
        }},
        {"$sort": {"total_tokens": -1}},
    ]).to_list(20)

    # Slowest individual steps
    slowest_steps = await db.test_sessions.aggregate([
        {"$match": {"started_at": {"$gte": cutoff}}},
        {"$unwind": "$step_results"},
        {"$match": _latency_match},
        {"$sort": {"step_results.ai_elapsed_ms": -1}},
        {"$limit": 15},
        {"$project": {
            "_id": 0,
            "test_id": "$id",
            "product_name": 1,
            "serial_number": 1,
            "step_name": "$step_results.step_name",
            "status": "$step_results.status",
            "ai_elapsed_ms": "$step_results.ai_elapsed_ms",
            "ai_model": "$step_results.ai_analysis.ai_model",
            "verified_at": "$step_results.verified_at",
        }},
    ]).to_list(15)

    deleted = await db.token_usage_log.find(
        {"deleted_at": {"$gte": cutoff}},
        {"_id": 0, "token_usage": 1}
    ).to_list(1000)

    total_prompt = total_output = total_tokens = 0
    by_product = defaultdict(lambda: {"prompt_tokens": 0, "output_tokens": 0, "total_tokens": 0, "test_count": 0})
    top_tests = []

    for sess in sessions:
        tu = sess.get("token_usage") or {}
        p = tu.get("prompt_tokens") or 0
        o = tu.get("output_tokens") or 0
        t = tu.get("total_tokens") or 0
        total_prompt += p
        total_output += o
        total_tokens += t
        prod = sess.get("product_name", "Unknown")
        by_product[prod]["prompt_tokens"] += p
        by_product[prod]["output_tokens"] += o
        by_product[prod]["total_tokens"] += t
        by_product[prod]["test_count"] += 1
        top_tests.append({
            "test_id": sess["id"],
            "product_name": prod,
            "serial_number": sess.get("serial_number", ""),
            "tester_name": sess.get("tester_name", ""),
            "total_tokens": t,
            "prompt_tokens": p,
            "output_tokens": o,
            "started_at": sess.get("started_at", ""),
        })

    test_count = len(sessions)
    del_prompt = del_output = del_total = 0
    for d in deleted:
        tu = d.get("token_usage") or {}
        del_prompt += tu.get("prompt_tokens") or 0
        del_output += tu.get("output_tokens") or 0
        del_total += tu.get("total_tokens") or 0

    top_tests.sort(key=lambda x: -x["total_tokens"])

    all_avg_ms = None
    if latency_by_model:
        total_steps = sum(m["count"] for m in latency_by_model)
        all_avg_ms = round(sum(m["avg_ms"] * m["count"] for m in latency_by_model) / total_steps) if total_steps else None

    return {
        "period_days": days,
        "total": {
            "prompt_tokens": total_prompt,
            "output_tokens": total_output,
            "total_tokens": total_tokens,
            "test_count": test_count,
        },
        "avg_per_test": {
            "prompt_tokens": round(total_prompt / test_count) if test_count else 0,
            "output_tokens": round(total_output / test_count) if test_count else 0,
            "total_tokens": round(total_tokens / test_count) if test_count else 0,
        },
        "by_product": sorted(
            [{"product_name": k, **v} for k, v in by_product.items()],
            key=lambda x: -x["total_tokens"]
        ),
        "deleted_tests": {
            "prompt_tokens": del_prompt,
            "output_tokens": del_output,
            "total_tokens": del_total,
            "count": len(deleted),
        },
        "top_tests": top_tests[:10],
        "tokens_by_model": [
            {
                "model": m["_id"] or "unknown",
                "prompt_tokens": m["prompt_tokens"],
                "output_tokens": m["output_tokens"],
                "total_tokens": m["total_tokens"],
                "step_count": m["step_count"],
            }
            for m in tokens_by_model
        ],
        "latency": {
            "avg_ms": all_avg_ms,
            "by_model": [
                {
                    "model": m["_id"] or "unknown",
                    "avg_ms": round(m["avg_ms"]),
                    "min_ms": round(m["min_ms"]),
                    "max_ms": round(m["max_ms"]),
                    "count": m["count"],
                }
                for m in latency_by_model
            ],
            "slowest_steps": [
                {
                    "test_id": s.get("test_id", ""),
                    "product_name": s.get("product_name", ""),
                    "serial_number": s.get("serial_number", ""),
                    "step_name": s.get("step_name", ""),
                    "status": s.get("status", ""),
                    "ai_elapsed_ms": s.get("ai_elapsed_ms"),
                    "ai_model": s.get("ai_model", ""),
                    "verified_at": s.get("verified_at", ""),
                }
                for s in slowest_steps
            ],
        },
    }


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


@router.get("/step-testing-logs")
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

@router.get("/step-testing-logs/{test_id}/detail")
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

@router.post("/steps/{step_id}/reference-images")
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
    ai_image_base64 = await asyncio.to_thread(_prepare_ref_image_for_ai, image_content)

    ref_id = str(uuid.uuid4())

    # Upload to S3 for CDN-backed serving
    s3_url = await asyncio.to_thread(upload_to_s3, image_content, f"references/{step_id}/{ref_id}.jpg")

    ref_image = {
        "id": ref_id,
        "step_id": step_id,
        "image_base64": image_base64,
        "ai_image_base64": ai_image_base64,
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

@router.get("/steps/{step_id}/reference-images")
async def get_reference_images(step_id: str, include_image: bool = False, user: dict = Depends(get_current_user)):
    """Get reference images for a step. Excludes image data by default for fast listing."""
    projection = {"_id": 0}
    if not include_image:
        projection["image_base64"] = 0
    images = await db.step_reference_images.find({"step_id": step_id}, projection).to_list(100)
    return images

@router.get("/steps/{step_id}/reference-images/{image_id}")
async def get_reference_image(step_id: str, image_id: str, user: dict = Depends(get_current_user)):
    """Get a single reference image with full data."""
    image = await db.step_reference_images.find_one({"id": image_id, "step_id": step_id}, {"_id": 0})
    if not image:
        raise HTTPException(status_code=404, detail="Reference image not found")
    return image

@router.delete("/steps/{step_id}/reference-images/{image_id}")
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

@router.get("/steps/{step_id}/reference-history")
async def get_reference_image_history(step_id: str, user: dict = Depends(get_current_user)):
    """Get the add/delete history of reference images for a step."""
    history = await db.ref_image_history.find(
        {"step_id": step_id}, {"_id": 0}
    ).sort("timestamp", -1).to_list(100)
    return history

@router.post("/steps/{step_id}/finetune")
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
        ai_image_base64 = await asyncio.to_thread(_prepare_ref_image_for_ai, image_content)
        ref_id = str(uuid.uuid4())

        s3_url = await asyncio.to_thread(upload_to_s3, image_content, f"references/{step_id}/{ref_id}.jpg")
        ref_image = {
            "id": ref_id,
            "step_id": step_id,
            "image_base64": image_base64,
            "ai_image_base64": ai_image_base64,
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

# ==================== SEED DATA ENDPOINT ====================

@router.post("/init")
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

@router.post("/seed")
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

@router.post("/seed-product-2")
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
    water_type = await db.product_types.find_one({"name": "Water Analyzer"}, {"_id": 0})
    if not water_type:
        water_type_id = str(uuid.uuid4())
        await db.product_types.insert_one({
            "id": water_type_id, "name": "Water Analyzer",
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

@router.post("/update-steps")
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

@router.post("/seed-phases")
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


# ==================== EMAIL REPORT CONFIG ====================

from pydantic import BaseModel, EmailStr

class EmailConfig(BaseModel):
    recipients: List[EmailStr]
    enabled: bool = True
    schedule_day: str = "monday"   # monday–sunday
    schedule_hour: int = 9
    schedule_minute: int = 0

@router.get("/noc/email-config")
async def get_email_config(user: dict = Depends(require_superadmin)):
    doc = await db.email_config.find_one({}, {"_id": 0})
    if not doc:
        return {"recipients": [], "enabled": False, "schedule_day": "monday", "schedule_hour": 9, "schedule_minute": 0}
    return doc

@router.put("/noc/email-config")
async def update_email_config(config: EmailConfig, user: dict = Depends(require_superadmin)):
    data = config.model_dump()
    await db.email_config.replace_one({}, data, upsert=True)
    # Reschedule the job with the new settings
    from services.scheduler import reschedule_weekly_report
    reschedule_weekly_report(data)
    return {"message": "Email config updated", **data}

class SendNowRequest(BaseModel):
    date_from: Optional[str] = None  # ISO date string YYYY-MM-DD
    date_to:   Optional[str] = None  # ISO date string YYYY-MM-DD

@router.post("/noc/email-config/send-now")
async def send_report_now(body: SendNowRequest = SendNowRequest(), user: dict = Depends(require_superadmin)):
    """Send the report immediately for a custom or default (last 7 days) period."""
    from services.email_report import send_weekly_report
    from datetime import datetime, timezone, timedelta
    doc = await db.email_config.find_one({}, {"_id": 0})
    if not doc or not doc.get("recipients"):
        raise HTTPException(status_code=400, detail="No recipients configured.")
    try:
        start = end = None
        if body.date_from:
            start = datetime.fromisoformat(body.date_from).replace(tzinfo=timezone.utc)
        if body.date_to:
            end = datetime.fromisoformat(body.date_to).replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)
        await send_weekly_report(doc["recipients"], start=start, end=end)
        return {"message": f"Report sent to {len(doc['recipients'])} recipient(s)."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
