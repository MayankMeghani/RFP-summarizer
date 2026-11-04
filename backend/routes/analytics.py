import logging
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from typing import Optional
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from db import db
from models import AnalyticsResponse
from services.auth import get_current_user, require_admin

logger = logging.getLogger(__name__)
router = APIRouter()

@router.get("/analytics/failure-trends")
async def get_failure_trends(days: int = 30, product_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    """Step-level failure trends over time."""
    from collections import defaultdict
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    query = {"started_at": {"$gte": cutoff}}
    if product_id:
        query["product_id"] = product_id

    sessions = await db.test_sessions.find(query, {"_id": 0, "step_results": 1, "started_at": 1, "product_name": 1}).to_list(5000)

    step_stats = defaultdict(lambda: {"total": 0, "pass": 0, "fail": 0, "warning": 0, "skipped": 0, "trend": defaultdict(lambda: {"pass": 0, "fail": 0})})
    for sess in sessions:
        week = sess["started_at"][:10]
        for sr in sess.get("step_results", []):
            name = sr["step_name"]
            step_stats[name]["total"] += 1
            st = sr["status"]
            if st in ("pass", "fail", "warning", "skipped"):
                step_stats[name][st] += 1
            step_stats[name]["trend"][week][st if st in ("pass", "fail") else "pass"] += 1

    results = []
    for name, stats in step_stats.items():
        fail_rate = round(stats["fail"] / stats["total"] * 100, 1) if stats["total"] > 0 else 0
        trend = [{"date": d, **counts} for d, counts in sorted(stats["trend"].items())]
        results.append({
            "step_name": name,
            "total": stats["total"],
            "pass": stats["pass"],
            "fail": stats["fail"],
            "warning": stats["warning"],
            "skipped": stats["skipped"],
            "fail_rate": fail_rate,
            "trend": trend[-14:]
        })
    results.sort(key=lambda x: -x["fail_rate"])
    return results

@router.get("/analytics/retry-history")
async def get_retry_analytics(product_id: Optional[str] = None, days: int = 30, user: dict = Depends(get_current_user)):
    """Retry history aggregated per step — shows which steps need the most retries."""
    from collections import defaultdict
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    query = {"started_at": {"$gte": cutoff}}
    if product_id:
        query["product_id"] = product_id

    sessions = await db.test_sessions.find(query, {"_id": 0, "step_results": 1, "product_name": 1, "product_id": 1, "serial_number": 1}).to_list(5000)

    step_retries = defaultdict(lambda: {"total_tests": 0, "total_retries": 0, "max_retries": 0, "tests_with_retries": 0, "recent": []})

    for sess in sessions:
        for sr in sess.get("step_results", []):
            name = sr["step_name"]
            rc = sr.get("retry_count", 0)
            step_retries[name]["total_tests"] += 1
            step_retries[name]["total_retries"] += rc
            if rc > step_retries[name]["max_retries"]:
                step_retries[name]["max_retries"] = rc
            if rc > 0:
                step_retries[name]["tests_with_retries"] += 1
                if len(step_retries[name]["recent"]) < 5:
                    step_retries[name]["recent"].append({
                        "serial": sess.get("serial_number", ""),
                        "product": sess.get("product_name", ""),
                        "retries": rc,
                        "final_status": sr["status"],
                    })

    results = []
    for name, data in step_retries.items():
        retry_rate = round(data["tests_with_retries"] / max(data["total_tests"], 1) * 100, 1)
        avg_retries = round(data["total_retries"] / max(data["tests_with_retries"], 1), 1) if data["tests_with_retries"] > 0 else 0
        results.append({
            "step_name": name,
            "total_tests": data["total_tests"],
            "tests_with_retries": data["tests_with_retries"],
            "retry_rate": retry_rate,
            "total_retries": data["total_retries"],
            "avg_retries_when_retried": avg_retries,
            "max_retries": data["max_retries"],
            "recent_retries": data["recent"]
        })
    results.sort(key=lambda x: -x["retry_rate"])
    return results

@router.get("/analytics/confidence-distribution")
async def get_confidence_distribution(days: int = 30, product_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    """AI confidence score distribution across all verified steps."""
    from collections import defaultdict
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    query = {"started_at": {"$gte": cutoff}}
    if product_id:
        query["product_id"] = product_id

    sessions = await db.test_sessions.find(query, {"_id": 0, "step_results": 1, "product_name": 1}).to_list(5000)

    # Overall distribution buckets
    buckets = {"0-20": 0, "21-40": 0, "41-60": 0, "61-80": 0, "81-90": 0, "91-95": 0, "96-100": 0}
    per_step = defaultdict(lambda: {"scores": [], "pass": 0, "fail": 0, "warning": 0, "total": 0})
    all_scores = []

    for sess in sessions:
        for sr in sess.get("step_results", []):
            ai = (sr.get("ai_analysis") or {})
            confidence = ai.get("confidence")
            if confidence is None:
                continue
            confidence = float(confidence)
            all_scores.append(confidence)

            # Bucket
            if confidence <= 20: buckets["0-20"] += 1
            elif confidence <= 40: buckets["21-40"] += 1
            elif confidence <= 60: buckets["41-60"] += 1
            elif confidence <= 80: buckets["61-80"] += 1
            elif confidence <= 90: buckets["81-90"] += 1
            elif confidence <= 95: buckets["91-95"] += 1
            else: buckets["96-100"] += 1

            # Per step
            name = sr["step_name"]
            per_step[name]["scores"].append(confidence)
            per_step[name]["total"] += 1
            st = sr["status"]
            if st in ("pass", "fail", "warning"):
                per_step[name][st] += 1

    # Build per-step summary
    step_confidence = []
    for name, data in per_step.items():
        scores = data["scores"]
        if not scores:
            continue
        step_confidence.append({
            "step_name": name,
            "avg_confidence": round(sum(scores) / len(scores), 1),
            "min_confidence": round(min(scores), 1),
            "max_confidence": round(max(scores), 1),
            "median_confidence": round(sorted(scores)[len(scores) // 2], 1),
            "total": data["total"],
            "pass": data["pass"],
            "fail": data["fail"],
            "warning": data["warning"],
            "low_confidence_count": sum(1 for s in scores if s < 60),
            "needs_more_references": sum(1 for s in scores if s < 70) > len(scores) * 0.3
        })
    step_confidence.sort(key=lambda x: x["avg_confidence"])

    avg_overall = round(sum(all_scores) / len(all_scores), 1) if all_scores else 0
    distribution = [{"range": k, "count": v} for k, v in buckets.items()]

    return {
        "total_verifications": len(all_scores),
        "avg_confidence": avg_overall,
        "distribution": distribution,
        "per_step": step_confidence,
        "steps_needing_references": [s["step_name"] for s in step_confidence if s.get("needs_more_references")]
    }

@router.get("/analytics/export-excel")
async def export_analytics_excel(user: dict = Depends(get_current_user)):
    """Export all test session data as Excel."""
    import openpyxl
    from io import BytesIO

    sessions = await db.test_sessions.find({}, {"_id": 0, "step_results.captured_image_base64": 0}).sort("started_at", -1).to_list(5000)

    wb = openpyxl.Workbook()

    # Sheet 1: Test Summary
    ws = wb.active
    ws.title = "Test Summary"
    ws.append(["Test ID", "Product", "Serial Number", "Status", "Tester", "Started", "Completed", "Total Steps", "Passed", "Failed", "Skipped", "Pass Rate"])
    for s in sessions:
        results = s.get("step_results", [])
        p = sum(1 for r in results if r["status"] == "pass")
        f = sum(1 for r in results if r["status"] == "fail")
        sk = sum(1 for r in results if r.get("status") == "skipped")
        total = len(results)
        rate = round(p / total * 100, 1) if total > 0 else 0
        ws.append([
            s["id"][:12], s.get("product_name", ""), s.get("serial_number", ""),
            s["status"], s.get("tester_name", ""),
            s.get("started_at", "")[:19], (s.get("completed_at") or "")[:19],
            total, p, f, sk, rate
        ])

    # Sheet 2: Step Details
    ws2 = wb.create_sheet("Step Details")
    ws2.append(["Test ID", "Serial", "Step #", "Step Name", "Status", "Confidence", "AI Summary", "Manual Override", "Retries", "Skip Reason", "Verified At"])
    for s in sessions:
        for sr in s.get("step_results", []):
            ai = (sr.get("ai_analysis") or {})
            mo = sr.get("manual_override")
            ws2.append([
                s["id"][:12], s.get("serial_number", ""),
                sr["step_number"], sr["step_name"], sr["status"],
                ai.get("confidence", ""), (ai.get("summary") or "")[:100],
                f"{mo['action']}: {mo['comments']}" if mo else "",
                sr.get("retry_count", 0),
                sr.get("skip_reason") or "",
                (sr.get("verified_at") or "")[:19]
            ])

    # Sheet 3: Failure Trends
    ws3 = wb.create_sheet("Step Pass Rates")
    ws3.append(["Step Name", "Total Verifications", "Pass", "Fail", "Warning", "Skipped", "Fail Rate %"])
    from collections import defaultdict
    step_agg = defaultdict(lambda: {"total": 0, "pass": 0, "fail": 0, "warning": 0, "skipped": 0})
    for s in sessions:
        for sr in s.get("step_results", []):
            name = sr["step_name"]
            step_agg[name]["total"] += 1
            st = sr["status"]
            if st in step_agg[name]:
                step_agg[name][st] += 1
    for name, stats in sorted(step_agg.items(), key=lambda x: -x[1]["fail"]):
        fr = round(stats["fail"] / stats["total"] * 100, 1) if stats["total"] > 0 else 0
        ws3.append([name, stats["total"], stats["pass"], stats["fail"], stats["warning"], stats["skipped"], fr])

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)

    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=verifypro_export.xlsx"}
    )

@router.post("/tests/{test_id}/complete")
async def complete_test(test_id: str, user: dict = Depends(get_current_user)):
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")

    # Mandatory-step gate: certain steps (e.g. controller part label, tag plate OCR)
    # MUST pass before a test can be finalized. Look up the product's mandatory steps
    # and block completion if any has not passed.
    mandatory_steps = await db.verification_steps.find(
        {"product_id": session["product_id"], "mandatory": True}, {"_id": 0}
    ).to_list(100)
    if mandatory_steps:
        status_by_step = {sr["step_id"]: sr["status"] for sr in session["step_results"]}
        unmet = [
            s for s in mandatory_steps
            if status_by_step.get(s["id"]) not in ("pass", "skipped")
        ]
        if unmet:
            names = ", ".join(f"Step {s['step_number']} ({s['name']})" for s in sorted(unmet, key=lambda x: x["step_number"]))
            raise HTTPException(
                status_code=400,
                detail=f"Cannot complete test: mandatory verification not passed — {names}. "
                       f"The required label/tag must be photographed and read successfully (readable and on-pattern) before this test can be finalized."
            )

    # Calculate final status
    passed_count = sum(1 for sr in session["step_results"] if sr["status"] in ("pass", "skipped"))
    final_status = "passed" if passed_count == session["total_steps"] else "failed"
    
    await db.test_sessions.update_one(
        {"id": test_id},
        {"$set": {
            "status": final_status,
            "completed_at": datetime.now(timezone.utc).isoformat()
        }}
    )
    
    updated = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    return updated

# ==================== ANALYTICS ENDPOINTS ====================

def _aggregate_tests_by_date(all_tests):
    from collections import defaultdict
    tests_by_date = defaultdict(lambda: {"passed": 0, "failed": 0, "in_progress": 0})
    for t in all_tests:
        dt = t["started_at"][:10]
        tests_by_date[dt][t["status"]] += 1
    return [{"date": d, **counts} for d, counts in sorted(tests_by_date.items(), reverse=True)[:7]]


def _aggregate_tests_by_product(all_tests):
    from collections import defaultdict
    tests_by_product = defaultdict(lambda: {"total": 0, "passed": 0, "failed": 0})
    for t in all_tests:
        prod_name = t["product_name"]
        tests_by_product[prod_name]["total"] += 1
        if t["status"] == "passed":
            tests_by_product[prod_name]["passed"] += 1
        elif t["status"] == "failed":
            tests_by_product[prod_name]["failed"] += 1
    return [{"product": pn, **counts} for pn, counts in tests_by_product.items()]


def _aggregate_failures_by_step(all_tests):
    from collections import defaultdict
    step_failures = defaultdict(int)
    for t in all_tests:
        for sr in t.get("step_results", []):
            if sr["status"] == "fail":
                step_failures[sr["step_name"]] += 1
    return [{"step": name, "failures": count} for name, count in sorted(step_failures.items(), key=lambda x: -x[1])[:10]]


@router.get("/analytics", response_model=AnalyticsResponse)
async def get_analytics(user: dict = Depends(get_current_user)):
    all_tests = await db.test_sessions.find({}, {"_id": 0, "step_results.captured_image_base64": 0, "step_results.retry_history": 0}).to_list(5000)
    
    total = len(all_tests)
    passed = sum(1 for t in all_tests if t["status"] == "passed")
    failed = sum(1 for t in all_tests if t["status"] == "failed")
    completed = passed + failed
    pass_rate = (passed / completed * 100) if completed > 0 else 0
    
    return AnalyticsResponse(
        total_tests=total,
        passed_tests=passed,
        failed_tests=failed,
        pass_rate=round(pass_rate, 1),
        tests_by_date=_aggregate_tests_by_date(all_tests),
        tests_by_product=_aggregate_tests_by_product(all_tests),
        failure_by_step=_aggregate_failures_by_step(all_tests)
    )
