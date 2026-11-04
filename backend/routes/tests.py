import asyncio
import uuid
import re
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Optional
from fastapi import APIRouter, HTTPException, Depends, BackgroundTasks

from db import db
from config import GEMINI_MODEL
from models import (
    TestSessionCreate, StepResultCreate, ManualOverride, StepSkip,
    OCRCorrection, ReAnalyzeRequest, MAX_IMAGE_SIZE_BYTES,
)
from services.auth import get_current_user, require_admin, log_operation
from services.ai import analyze_image_with_ai
from services.storage import upload_to_s3, upload_base64_to_s3, s3_enabled
from services.ocr_validation import validate_rules as ocr_validate_rules
from services.gauge_reader import read_pressure as cv_read_pressure

logger = logging.getLogger(__name__)
router = APIRouter()


def _slim_session(session: dict, keep_step_id: str = None) -> dict:
    """Strip captured_image_base64 from step results to keep API responses small.
    Pass keep_step_id to preserve base64 for one specific step (e.g. the one just submitted)."""
    if not session:
        return session
    slim = {**session}
    slim["step_results"] = [
        sr if sr.get("step_id") == keep_step_id
        else {k: v for k, v in sr.items() if k != "captured_image_base64"}
        for sr in session.get("step_results", [])
    ]
    return slim


# ==================== TEST SESSION ENDPOINTS ====================

@router.post("/tests", response_model=dict)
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

    merged_custom_values = dict(session.custom_values or {})

    # Filter out conditional steps whose condition isn't met by the provided custom_values or power_supply.
    # step_condition.conditions is a list of {when_field, when_values}; a step is included when EVERY
    # condition's field matches ANY of that condition's values (AND across conditions, OR within values).
    custom_vals = {**merged_custom_values}
    if session.power_supply:
        custom_vals["power_supply"] = session.power_supply

    def _step_condition_matches(step_condition):
        if not step_condition:
            return True
        conditions = step_condition.get("conditions")
        if conditions is None:
            # legacy shape: a single {when_field, when_value} pair
            when_field = step_condition.get("when_field", "")
            if not when_field:
                return True
            conditions = [{"when_field": when_field, "when_values": [step_condition.get("when_value", "")]}]
        for condition in conditions:
            when_field = condition.get("when_field", "")
            if not when_field:
                continue
            allowed_values = {str(v) for v in (condition.get("when_values") or [])}
            if allowed_values and str(custom_vals.get(when_field, "")) not in allowed_values:
                return False
        return True

    steps = [s for s in steps if _step_condition_matches(s.get("step_condition"))]
    if not steps:
        raise HTTPException(status_code=400, detail="No verification steps are applicable for the selected configuration.")

    # Guard: ensure required test_input_fields are provided. Validate against the product
    # type's live field list, not the product's stored copy, so this can't diverge from what
    # the tester's form (which also reads live fields) actually shows.
    product_type = await db.product_types.find_one({"id": product.get("product_type_id")}, {"_id": 0})
    required_input_fields = [
        f for f in ((product_type or {}).get("default_test_input_fields") or [])
        if f.get("required")
    ]
    if required_input_fields:
        missing_fields = [
            f["label"] for f in required_input_fields
            if not merged_custom_values.get(f["key"]) and merged_custom_values.get(f["key"]) != 0
        ]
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
            "is_optional": step.get("is_optional", False),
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
        "model_name": product.get("model_name"),
        "power_supply": session.power_supply,
        "serial_number": session.serial_number,
        "custom_values": merged_custom_values,
        "step_variables": dict(session.step_variables or {}),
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

@router.get("/tests", response_model=List[dict])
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

    effective_limit = min(limit, 200)
    skip = (max(1, page) - 1) * effective_limit
    projection = {"_id": 0, "step_results.captured_image_base64": 0, "step_results.ai_analysis": 0, "step_results.retry_history": 0}
    sessions = await db.test_sessions.find(query, projection).sort("started_at", -1).skip(skip).to_list(effective_limit)
    return sessions

@router.get("/tests/stats")
async def get_test_stats(
    date_filter: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    user: dict = Depends(get_current_user)
):
    """Return test counts by status for the given filters. Used by the reports page stats cards."""
    query = {}
    if date_filter:
        now = datetime.now(timezone.utc)
        if date_filter == "today":
            start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
            query["started_at"] = {"$gte": start_of_day.isoformat()}
        elif date_filter == "last_week":
            query["started_at"] = {"$gte": (now - timedelta(days=7)).isoformat()}
        elif date_filter == "this_month":
            query["started_at"] = {"$gte": now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat()}
    elif date_from or date_to:
        date_query = {}
        if date_from:
            date_query["$gte"] = date_from
        if date_to:
            date_query["$lte"] = date_to
        if date_query:
            query["started_at"] = date_query

    if user["role"] not in ["admin", "superadmin"]:
        query["tester_id"] = user["id"]

    result = await db.test_sessions.aggregate([
        {"$match": query},
        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
    ]).to_list(10)
    counts = {r["_id"]: r["count"] for r in result}
    total = sum(counts.values())
    return {
        "total": total,
        "passed": counts.get("passed", 0),
        "failed": counts.get("failed", 0),
        "in_progress": counts.get("in_progress", 0),
    }


@router.get("/tests/{test_id}", response_model=dict)
async def get_test_session(test_id: str, user: dict = Depends(get_current_user)):
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")
    return session

@router.delete("/tests/{test_id}")
async def delete_test_session(test_id: str, user: dict = Depends(get_current_user)):
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")
    if session.get("status") != "in_progress":
        raise HTTPException(status_code=400, detail="Only in-progress tests can be deleted")

    # Snapshot token usage before deletion so spend isn't lost
    total_prompt = total_output = total_tokens = 0
    for sr in session.get("step_results", []):
        for tu in [sr.get("token_usage")] + [h.get("token_usage") for h in sr.get("retry_history", [])]:
            if not tu:
                continue
            total_prompt += tu.get("prompt_tokens") or 0
            total_output += tu.get("output_tokens") or 0
            total_tokens += tu.get("total_tokens") or 0

    if total_tokens:
        await db.token_usage_log.insert_one({
            "id": str(uuid.uuid4()),
            "test_id": test_id,
            "product_id": session.get("product_id"),
            "product_name": session.get("product_name"),
            "tester_id": session.get("tester_id"),
            "tester_name": session.get("tester_name"),
            "token_usage": {"prompt_tokens": total_prompt, "output_tokens": total_output, "total_tokens": total_tokens},
            "reason": "test_deleted",
            "deleted_at": datetime.now(timezone.utc).isoformat(),
        })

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

    # Optional steps: a failure/warning does not count against the test outcome
    required_results = [sr for sr in session["step_results"] if not sr.get("is_optional", False)]
    passed_required = sum(1 for sr in required_results if sr["status"] in ("pass", "skipped"))

    final_status = session["status"]
    completed_at = session["completed_at"]

    if completed == session["total_steps"]:
        final_status = "passed" if passed_required == len(required_results) else "failed"
        completed_at = datetime.now(timezone.utc).isoformat()

    return current, final_status, completed_at


@router.post("/tests/{test_id}/verify-step")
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
    retry_history = None  # None means "don't overwrite" — set only when we have a completed attempt
    retry_count = 0
    for i, sr in enumerate(session["step_results"]):
        if sr["step_id"] == step_result.step_id:
            # Always carry forward the existing history so a retry mid-analysis never wipes it.
            # Only strip base64 from entries that already have a URL (S3 backed); keep it otherwise.
            existing_history = [
                {k: v for k, v in h.items() if not (k == "captured_image_base64" and h.get("captured_image_url"))}
                for h in sr.get("retry_history", [])
            ]
            retry_count = sr.get("retry_count", 0)
            if sr["status"] not in ("pending", "analyzing"):
                # Completed attempt — push it into history before starting the new one.
                # Include base64 as fallback when no S3 URL exists so images stay visible in history.
                prev_attempt = {
                    "attempt": retry_count,
                    "status": sr["status"],
                    "ai_analysis": sr.get("ai_analysis"),
                    "ai_elapsed_ms": sr.get("ai_elapsed_ms"),
                    "captured_image_url": sr.get("captured_image_url"),
                    "captured_image_base64": None if sr.get("captured_image_url") else sr.get("captured_image_base64"),
                    "notes": sr.get("notes"),
                    "verified_at": sr.get("verified_at"),
                    "manual_override": sr.get("manual_override"),
                    "token_usage": sr.get("token_usage"),
                }
                existing_history.append(prev_attempt)
                retry_count += 1
            retry_history = existing_history
            session["step_results"][i]["retry_history"] = retry_history
            session["step_results"][i]["retry_count"] = retry_count
            break

    _update_step_result(session, step_result.step_id, "analyzing", step_result.captured_image_base64, {"status": "analyzing", "message": "AI analysis in progress..."}, step_result.notes)
    for sr in session["step_results"]:
        if sr["step_id"] == step_result.step_id:
            sr["manual_override"] = None
            break

    current_step, _, _ = _calculate_session_progress(session, step["step_number"])

    # Use positional update to avoid sending entire step_results array (can exceed 16MB with images).
    step_update = {
        "step_results.$.status": "analyzing",
        "step_results.$.captured_image_base64": step_result.captured_image_base64,
        "step_results.$.ai_analysis": {"status": "analyzing", "message": "AI analysis in progress..."},
        "step_results.$.notes": step_result.notes,
        "step_results.$.verified_at": datetime.now(timezone.utc).isoformat(),
        "step_results.$.manual_override": None,
        "step_results.$.retry_count": retry_count,
        "current_step": current_step,
    }
    # Only write retry_history when we have built it — avoids wiping history when the previous
    # attempt was still analyzing (retry_history stays None in that case)
    if retry_history is not None:
        step_update["step_results.$.retry_history"] = retry_history
    await db.test_sessions.update_one(
        {"id": test_id, "step_results.step_id": step_result.step_id},
        {"$set": step_update}
    )
    
    # Fetch product tolerance config and product type name for AI context
    product = await db.products.find_one({"id": session["product_id"]}, {"_id": 0, "tolerance_config": 1, "name": 1, "product_type_name": 1})
    tolerance_config = (product or {}).get("tolerance_config")
    product_type_name = (product or {}).get("product_type_name") or "Industrial"

    # Run AI analysis in the background
    step_variables = (session or {}).get("step_variables") or {}
    background_tasks.add_task(
        _run_ai_analysis_background,
        test_id, step_result.step_id, step_result.captured_image_base64,
        step, step_result.notes, tolerance_config, product_type_name, False, step_variables
    )
    
    updated = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    return _slim_session(updated, keep_step_id=step_result.step_id)

def _ocr_validation_to_ai_analysis(ocr_val_result: dict) -> dict:
    """
    Map ocr_validation.validate_rules()'s result directly into the ai_analysis shape
    stored on step results. This is now the DEFINITIVE result for OCR-config steps —
    there is no Gemini fallback, so a rule that can't be located/read confidently
    (passed=None) surfaces as "warning" for the QC engineer to Manual Accept/Reject,
    same as any other inconclusive AI result.
    """
    results = ocr_val_result.get("results", [])
    detected_values = {}
    issues = []
    for r in results:
        found = r.get("found")
        detected_values[r["label"]] = found if found is not None else "unreadable"
        expected = r.get("expected")
        if r["passed"] is False:
            issues.append(f"{r['label']}: read '{found}' — expected '{expected}' — {r.get('reason')}")
        elif r["passed"] is None:
            issues.append(f"{r['label']}: could not be read — expected '{expected}' — {r.get('reason')}")

    overall = ocr_val_result.get("passed")
    if overall is True:
        status = "pass"
    elif overall is False:
        status = "fail"
    else:
        status = "warning"

    checks = ", ".join(f"{r['label']}={detected_values[r['label']]}" for r in results)
    if status == "pass":
        summary = f"All {len(results)} OCR checks passed: {checks}"
    elif status == "fail":
        summary = f"OCR check failed — {'; '.join(issues)}"
    else:
        summary = f"Could not verify all values — {'; '.join(issues)}" if issues else "OCR could not read any configured fields"

    ocr_results = [{
        "label": r["label"],
        "found": r.get("found"),
        "expected": r.get("expected"),
        "passed": r["passed"],
        "reason": r.get("reason"),
    } for r in results]

    readable = sum(1 for r in results if r["passed"] is not None)
    confidence = int(90 * readable / len(results)) if results else 0

    return {
        "status": status,
        "confidence": confidence,
        "source": "ocr_validation",
        "detected_values": detected_values,
        "issues": issues,
        "summary": summary,
        "ocr_results": ocr_results,
        "combined_text": ocr_val_result.get("combined_text"),
        "screens_found": ocr_val_result.get("screens_found"),
    }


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


async def _record_ai_failure(test_id: str, step_id: str, step_name: str, attempt: int, max_attempts: int,
                              error_type: str, error_message: str, will_retry: bool):
    """Persist every failed Gemini attempt (quota/unavailable/other) so failures can be counted
    and monitored, not just the final outcome of a step's retry loop."""
    try:
        await db.ai_failures.insert_one({
            "id": str(uuid.uuid4()),
            "test_id": test_id,
            "step_id": step_id,
            "step_name": step_name,
            "attempt": attempt,
            "max_attempts": max_attempts,
            "error_type": error_type,
            "error_message": error_message,
            "will_retry": will_retry,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    except Exception as e:
        logger.warning(f"[VERIFY][BG] Failed to record ai_failures entry: {e}")


async def _run_ai_analysis_background(test_id: str, step_id: str, image_base64: str, step: dict, notes: str, tolerance_config: dict = None, product_type_name: str = "Industrial", force_gemini: bool = False, step_variables: dict = None):
    """Background task: run Gemini AI analysis with auto-retry on transient failures."""
    import time as _time
    try:
        await _run_ai_analysis_inner(test_id, step_id, image_base64, step, notes, tolerance_config, product_type_name, force_gemini, step_variables)
    except Exception as _top_exc:
        logger.error("[VERIFY][BG] Unhandled exception for step '%s': %s", step.get("name"), _top_exc, exc_info=True)
        try:
            verified_at = datetime.now(timezone.utc).isoformat()
            await db.test_sessions.update_one(
                {"id": test_id, "step_results.step_id": step_id},
                {"$set": {
                    "step_results.$.status": "warning",
                    "step_results.$.ai_analysis": {"status": "warning", "error_type": "ai_failed", "summary": "AI analysis failed. Please retry.", "confidence": 0},
                    "step_results.$.verified_at": verified_at,
                }}
            )
        except Exception:
            pass  # DB write failed too — nothing we can do, step stays stuck


async def _run_ai_analysis_inner(test_id: str, step_id: str, image_base64: str, step: dict, notes: str, tolerance_config: dict = None, product_type_name: str = "Industrial", force_gemini: bool = False, step_variables: dict = None):
    import time as _time
    import random as _random
    max_attempts = 5
    status = "warning"
    ai_result = {"status": "warning", "error_type": "ai_failed", "summary": "AI analysis failed. Please retry.", "confidence": 0}
    ai_elapsed = None
    s3_url = None
    s3_key = f"captures/{test_id}/{step_id}.jpg"

    ocr_config = step.get("ocr_validation") or {}
    is_ocr_step = bool(ocr_config.get("enabled") and ocr_config.get("rules")) and not force_gemini
    is_gauge_step = step.get("cv_task") == "Analog Gauge Reading" and not force_gemini

    if is_gauge_step:
        import time as _time
        gauge_start = _time.time()
        try:
            s3_outcome = await asyncio.to_thread(upload_base64_to_s3, image_base64, s3_key)
            if isinstance(s3_outcome, str):
                s3_url = s3_outcome
        except Exception:
            pass

        gauge_result = await asyncio.to_thread(cv_read_pressure, image_base64)
        ai_elapsed = _time.time() - gauge_start
        reading = gauge_result.get("reading")
        cv_confidence = gauge_result.get("confidence", "none")

        # Determine pass/fail bounds from gauge_config on the step
        gauge_cfg = step.get("gauge_config") or {}
        mode = gauge_cfg.get("mode", "test_value")   # "test_value" | "fixed_range"

        conf_pct = 90 if cv_confidence == "high" else (75 if cv_confidence == "medium" else 60)
        detected = {"pressure": reading, "unit": "bar"} if reading is not None else {}

        if reading is None:
            status = "warning"
            ai_result = {
                "status": "warning",
                "confidence": 30,
                "source": "cv_gauge_reader",
                "detected_values": {},
                "issues": ["Could not detect gauge needle. Ensure the gauge face is clearly visible."],
                "summary": f"Analog gauge read failed (cv_confidence={cv_confidence}). Manual check required.",
            }

        elif mode == "fixed_range":
            # Admin configured a hard min/max
            try:
                min_bar = float(gauge_cfg.get("min_bar", 0.0))
                max_bar = float(gauge_cfg.get("max_bar", 7.0))
            except (ValueError, TypeError):
                min_bar, max_bar = 0.0, 7.0
            if min_bar <= reading <= max_bar:
                status = "pass"
                ai_result = {
                    "status": "pass",
                    "confidence": conf_pct,
                    "source": "cv_gauge_reader",
                    "detected_values": detected,
                    "issues": [],
                    "summary": f"Pressure gauge reads {reading} bar — within configured range {min_bar}–{max_bar} bar. PASS.",
                }
            else:
                status = "fail"
                ai_result = {
                    "status": "fail",
                    "confidence": conf_pct,
                    "source": "cv_gauge_reader",
                    "detected_values": detected,
                    "issues": [f"Gauge reads {reading} bar — outside configured range {min_bar}–{max_bar} bar."],
                    "summary": f"Pressure gauge reads {reading} bar — outside configured range {min_bar}–{max_bar} bar. FAIL.",
                }

        else:
            # "test_value" mode: compare against custom_values.pressure ± tolerance
            session_ctx = await db.test_sessions.find_one({"id": test_id}, {"custom_values": 1, "_id": 0})
            custom_vals = (session_ctx or {}).get("custom_values") or {}
            expected_pressure = None
            try:
                if "pressure" in custom_vals:
                    expected_pressure = float(custom_vals["pressure"])
            except (ValueError, TypeError):
                pass

            try:
                tol = float(gauge_cfg.get("tolerance", 0.5))
            except (ValueError, TypeError):
                tol = 0.5

            if expected_pressure is not None:
                diff = abs(reading - expected_pressure)
                lo = round(expected_pressure - tol, 2)
                hi = round(expected_pressure + tol, 2)
                if diff <= tol:
                    status = "pass"
                    ai_result = {
                        "status": "pass",
                        "confidence": conf_pct,
                        "source": "cv_gauge_reader",
                        "detected_values": detected,
                        "issues": [],
                        "summary": f"Pressure gauge reads {reading} bar (expected {expected_pressure} bar, range {lo}–{hi} bar). PASS.",
                    }
                else:
                    status = "fail"
                    ai_result = {
                        "status": "fail",
                        "confidence": conf_pct,
                        "source": "cv_gauge_reader",
                        "detected_values": detected,
                        "issues": [f"Gauge reads {reading} bar — outside acceptable range {lo}–{hi} bar (deviation {diff:.2f} bar)."],
                        "summary": f"Pressure gauge reads {reading} bar — outside acceptable range {lo}–{hi} bar. FAIL.",
                    }
            else:
                # No expected value entered by tester — report reading, flag for manual review
                status = "warning"
                ai_result = {
                    "status": "warning",
                    "confidence": conf_pct,
                    "source": "cv_gauge_reader",
                    "detected_values": detected,
                    "issues": ["No expected pressure value configured for comparison. Manual verification required."],
                    "summary": f"Gauge reads {reading} bar. No expected value to compare against.",
                }
        logger.info(
            "[VERIFY][GAUGE] Step '%s' for test %s | cv=%.2fs | reading=%s bar | cv_conf=%s | status=%s",
            step.get("name"), test_id[:8], ai_elapsed, reading, cv_confidence, status,
        )

    elif is_ocr_step:
        # OCR-config steps are decided entirely by Azure Document Intelligence OCR + Python verdicts —
        # no Gemini fallback. A step that can't be read confidently ends up
        # "warning" (inconclusive), same as any other unreadable OCR field,
        # for the QC engineer to Manual Accept/Reject.
        ocr_start = _time.time()
        try:
            ocr_outcome, s3_outcome = await asyncio.gather(
                ocr_validate_rules(ocr_config["rules"], image_base64,
                    screen_detection=ocr_config.get("screen_detection", True),
                    step_variables=step_variables or {}),
                asyncio.to_thread(upload_base64_to_s3, image_base64, s3_key),
                return_exceptions=True,
            )
            if isinstance(s3_outcome, str):
                s3_url = s3_outcome
            if isinstance(ocr_outcome, Exception):
                raise ocr_outcome
            ai_elapsed = _time.time() - ocr_start
            ai_result = _ocr_validation_to_ai_analysis(ocr_outcome)
            status = ai_result["status"]
            logger.info("[VERIFY][OCR] Step '%s' for test %s | ocr=%.2fs | status=%s (%d rules)",
                        step.get("name"), test_id[:8], ai_elapsed, status, len(ocr_outcome.get("results", [])))
            if ai_elapsed > 5:
                logger.warning(f"[VERIFY][OCR][SLOW] OCR took {ai_elapsed:.2f}s for step '{step.get('name')}'")
        except Exception as e:
            ai_elapsed = _time.time() - ocr_start
            logger.error("[VERIFY][OCR] OCR validation failed for '%s' after %.2fs: %s",
                         step.get("name"), ai_elapsed, e)
            status = "warning"
            ai_result = {"status": "warning", "error_type": "ai_failed",
                         "summary": "OCR analysis failed. Please retry.", "confidence": 0, "source": "ocr_validation"}

    else:
        # Fetch reference images and session context once — unchanged across retries
        reference_images = await db.step_reference_images.find(
            {"step_id": step_id}, {"_id": 0}
        ).to_list(5)
        # Fall back to the step's own legacy reference_image_base64 if no gallery images exist
        if not reference_images and step.get("reference_image_base64"):
            reference_images = [{"image_base64": step["reference_image_base64"], "label": "reference", "is_positive_example": True}]
            logger.info(f"[VERIFY][BG] Using legacy reference_image_base64 for step '{step.get('name')}' (no step_reference_images found)")

        session_ctx = await db.test_sessions.find_one({"id": test_id}, {"power_supply": 1, "serial_number": 1, "custom_values": 1, "step_variables": 1, "_id": 0})
        step_with_context = {**step}
        sv = step_variables or (session_ctx.get("step_variables") if session_ctx else None) or {}
        if sv:
            # Substitute {{var_name}} in description and pass_criteria with tester-provided values
            def _inject_vars(text):
                if not text:
                    return text
                for k, v in sv.items():
                    text = text.replace(f"{{{{{k}}}}}", str(v))
                return text
            step_with_context["description"]    = _inject_vars(step.get("description", ""))
            step_with_context["pass_criteria"]  = _inject_vars(step.get("pass_criteria", ""))
        if session_ctx:
            power_supply = session_ctx.get("power_supply")
            step_with_context["_power_supply"] = power_supply
            step_with_context["_serial_number"] = session_ctx.get("serial_number", "")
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

        # S3 upload runs concurrently with the first AI attempt so neither blocks the other
        for attempt in range(1, max_attempts + 1):
            ai_start = _time.time()
            try:
                if attempt == 1:
                    ai_outcome, s3_outcome = await asyncio.gather(
                        analyze_image_with_ai(image_base64, step_with_context, resolved_expected_values, reference_images, product_type_name),
                        asyncio.to_thread(upload_base64_to_s3, image_base64, s3_key),
                        return_exceptions=True,
                    )
                    ai_result = ai_outcome if not isinstance(ai_outcome, Exception) else None
                    if isinstance(s3_outcome, str):
                        s3_url = s3_outcome
                    if ai_result is None:
                        raise ai_outcome
                else:
                    ai_result = await analyze_image_with_ai(
                        image_base64, step_with_context, resolved_expected_values, reference_images, product_type_name
                    )
                ai_elapsed = _time.time() - ai_start
                status = ai_result.get("status", "warning")
                error_type = ai_result.get("error_type")

                if error_type in ("quota_exceeded", "ai_failed"):
                    will_retry = error_type == "ai_failed" and attempt < max_attempts
                    error_message = (ai_result.get("issues") or [ai_result.get("summary", "")])[0]
                    await _record_ai_failure(test_id, step_id, step.get("name"), attempt, max_attempts,
                                              error_type, error_message, will_retry)

                # Quota exhausted — retrying won't help, give up immediately
                if error_type == "quota_exceeded":
                    logger.warning(f"[VERIFY][BG] Quota exceeded for '{step.get('name')}', not retrying")
                    break

                # Transient AI failure — retry if attempts remain
                if error_type == "ai_failed" and attempt < max_attempts:
                    delay = _random.uniform(1, 3)
                    logger.warning(f"[VERIFY][BG] Attempt {attempt}/{max_attempts} failed for '{step.get('name')}', retrying in {delay:.1f}s...")
                    await asyncio.sleep(delay)
                    continue

                logger.info(f"[VERIFY][BG] Step '{step.get('name')}' for test {test_id[:8]} | attempt={attempt} | ai={ai_elapsed:.1f}s | result={status}")
                if ai_elapsed > 20:
                    logger.warning(f"[VERIFY][BG][SLOW] AI took {ai_elapsed:.1f}s for step '{step.get('name')}'")
                break

            except Exception as e:
                ai_elapsed = _time.time() - ai_start
                err_str = str(e)
                is_quota = "429" in err_str or "RESOURCE_EXHAUSTED" in err_str or "quota" in err_str.lower()
                will_retry = attempt < max_attempts
                await _record_ai_failure(test_id, step_id, step.get("name"), attempt, max_attempts,
                                          "quota_exceeded" if is_quota else "ai_failed", err_str, will_retry)
                if will_retry:
                    delay = _random.uniform(1, 3)
                    logger.warning(f"[VERIFY][BG] Attempt {attempt}/{max_attempts} exception for '{step.get('name')}': {e}, retrying in {delay:.1f}s...")
                    await asyncio.sleep(delay)
                    continue
                logger.error(f"[VERIFY][BG] AI analysis failed for step '{step.get('name')}' after {max_attempts} attempts: {e}")
                if is_quota:
                    status = "warning"
                    ai_result = {"status": "warning", "error_type": "quota_exceeded", "summary": "AI quota exceeded. Please wait a moment and retry.", "confidence": 0}
                else:
                    status = "warning"
                    ai_result = {"status": "warning", "error_type": "ai_failed", "summary": "AI analysis failed. Please retry.", "confidence": 0}
                break

    # Convert any remaining "error" status to "warning" so session progress is not blocked
    if status == "error":
        status = "warning"
        ai_result = {**ai_result, "status": "warning"}

    # For OCR steps, extract the read text into an explicit, stored field so it can be
    # shown in the UI and report and queried directly (kept alongside ai_analysis).
    ocr_text = _extract_ocr_text(step, ai_result)

    # Atomic update of just this step's fields to avoid race conditions
    verified_at = datetime.now(timezone.utc).isoformat()
    token_usage = ai_result.get("token_usage")
    ai_update = {
        "step_results.$.status": status,
        "step_results.$.ai_analysis": ai_result,
        "step_results.$.ocr_text": ocr_text,
        "step_results.$.verified_at": verified_at,
        "step_results.$.ai_elapsed_ms": round(ai_elapsed * 1000) if ai_elapsed is not None else None,
        "step_results.$.token_usage": token_usage,
    }
    if s3_url:
        ai_update["step_results.$.captured_image_url"] = s3_url
    await db.test_sessions.update_one(
        {"id": test_id, "step_results.step_id": step_id},
        {"$set": ai_update}
    )

    # Re-fetch to calculate session progress and aggregate token usage
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        return

    current_step, final_status, completed_at = _calculate_session_progress(session, step.get("step_number", 1))

    # Sum token usage across all steps — current attempt + all retry history attempts
    total_prompt = total_output = total_tokens = 0
    for sr in session.get("step_results", []):
        for tu in [sr.get("token_usage")] + [h.get("token_usage") for h in sr.get("retry_history", [])]:
            if not tu:
                continue
            total_prompt += tu.get("prompt_tokens") or 0
            total_output += tu.get("output_tokens") or 0
            total_tokens += tu.get("total_tokens") or 0

    session_token_usage = {"prompt_tokens": total_prompt, "output_tokens": total_output, "total_tokens": total_tokens} if total_tokens else None

    await db.test_sessions.update_one(
        {"id": test_id},
        {"$set": {
            "current_step": current_step,
            "status": final_status,
            "completed_at": completed_at,
            "token_usage": session_token_usage,
        }}
    )

@router.get("/tests/{test_id}/step-status/{step_id}")
async def get_step_status(test_id: str, step_id: str, user: dict = Depends(get_current_user)):
    """Poll endpoint: check if a step's AI analysis is complete."""
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")
    for sr in session["step_results"]:
        if sr["step_id"] == step_id:
            return {"status": sr["status"], "ai_analysis": sr.get("ai_analysis"), "ocr_text": sr.get("ocr_text"), "ocr_corrected": sr.get("ocr_corrected"), "test": _slim_session(session)}
    raise HTTPException(status_code=404, detail="Step result not found")


@router.post("/tests/{test_id}/correct-ocr")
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
        s3_url = await asyncio.to_thread(upload_base64_to_s3, captured_b64, f"ocr-training/{req.step_id}/{training_id}.jpg")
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


@router.get("/ocr-training-data")
async def list_ocr_training_data(product_id: Optional[str] = None, include_images: bool = False, user: dict = Depends(require_admin)):
    """List OCR correction training points (admin). These are human-verified labels captured when an
    OCR reading was wrong, usable for finetuning. Images omitted by default to keep the payload small."""
    query = {"product_id": product_id} if product_id else {}
    projection = {"_id": 0} if include_images else {"_id": 0, "image_base64": 0}
    items = await db.ocr_training_data.find(query, projection).sort("created_at", -1).to_list(500)
    return {"count": len(items), "training_data": items}


@router.post("/admin/migrate-images-to-s3")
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
        url = await asyncio.to_thread(upload_base64_to_s3, ref["image_base64"], f"references/{ref.get('step_id')}/{ref['id']}.jpg")
        if url:
            await db.step_reference_images.update_one({"id": ref["id"]}, {"$set": {"image_url": url}})
            report["reference_images"] += 1
        else:
            report["failures"] += 1

    # 2. verification_steps inline reference_image_base64
    async for step in db.verification_steps.find(
        {"reference_image_base64": {"$ne": None}, "reference_image_url": {"$in": [None, ""]}}, {"_id": 0, "id": 1, "reference_image_base64": 1}
    ):
        url = await asyncio.to_thread(upload_base64_to_s3, step["reference_image_base64"], f"step-references/{step['id']}.jpg")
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
            url = await asyncio.to_thread(upload_base64_to_s3, b64, f"captured/{sess['id']}/{sr.get('step_id')}.jpg")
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
        url = await asyncio.to_thread(upload_base64_to_s3, td["image_base64"], f"ocr-training/{td.get('step_id')}/{td['id']}.jpg")
        if url:
            await db.ocr_training_data.update_one({"id": td["id"]}, {"$set": {"image_url": url}})
            report["ocr_training"] += 1
        else:
            report["failures"] += 1

    total = report["reference_images"] + report["step_inline"] + report["captured"] + report["ocr_training"]
    logger.info(f"[S3-MIGRATE] Migrated {total} images to S3: {report}")
    return {"message": f"Migrated {total} images to S3", "details": report}


@router.post("/admin/copy-finetuning")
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


@router.post("/tests/{test_id}/re-analyze")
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
    re_retry_history = []
    re_retry_count = 0
    for i, s in enumerate(session["step_results"]):
        if s["step_id"] == req.step_id and s["status"] not in ("pending", "analyzing"):
            prev = {
                "attempt": s.get("retry_count", 0),
                "status": s["status"],
                "ai_analysis": s.get("ai_analysis"),
                "ai_elapsed_ms": s.get("ai_elapsed_ms"),
                "captured_image_url": s.get("captured_image_url"),
                "notes": s.get("notes"),
                "verified_at": s.get("verified_at"),
                "manual_override": s.get("manual_override"),
                "token_usage": s.get("token_usage"),
            }
            # Strip any legacy base64 from existing history entries before appending
            history = [{k: v for k, v in h.items() if k != "captured_image_base64"}
                       for h in s.get("retry_history", [])]
            history.append(prev)
            session["step_results"][i]["retry_history"] = history
            session["step_results"][i]["retry_count"] = s.get("retry_count", 0) + 1
            re_retry_history = history
            re_retry_count = s.get("retry_count", 0) + 1
            break

    # Mark as analyzing — positional update to avoid sending entire image array.
    analyzing_message = "Re-analyzing with Gemini AI..." if req.force_gemini else "Re-analyzing with updated AI settings..."
    await db.test_sessions.update_one(
        {"id": test_id, "step_results.step_id": req.step_id},
        {"$set": {
            "step_results.$.status": "analyzing",
            "step_results.$.ai_analysis": {"status": "analyzing", "message": analyzing_message},
            "step_results.$.manual_override": None,
            "step_results.$.retry_history": re_retry_history,
            "step_results.$.retry_count": re_retry_count,
        }}
    )

    # Fetch tolerance config and product type name
    product = await db.products.find_one({"id": session["product_id"]}, {"_id": 0, "tolerance_config": 1, "product_type_name": 1})
    tolerance_config = (product or {}).get("tolerance_config")
    product_type_name = (product or {}).get("product_type_name") or "Industrial"

    # Run AI in background with the SAME image but UPDATED step description
    background_tasks.add_task(
        _run_ai_analysis_background,
        test_id, req.step_id, image_base64, step, sr.get("notes"), tolerance_config, product_type_name, req.force_gemini
    )

    updated = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    return _slim_session(updated)

@router.post("/tests/{test_id}/manual-override")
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
    return _slim_session(updated)

@router.post("/tests/{test_id}/skip-step")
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
    return _slim_session(updated)
