import asyncio
import os
import re
import uuid
import glob
import base64
import logging
from io import BytesIO
from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, HTTPException, Depends, BackgroundTasks
from fastapi.responses import Response, FileResponse, StreamingResponse

from db import db, client
from config import GEMINI_MODEL
from models import (
    ComparisonReportRequest, CustomQCReportData, CustomQCReportSave,
    DigitalSignature, ReferenceImageUpdate, VerificationStepResponse,
)
from services.auth import get_current_user, require_admin, log_operation
from services.storage import upload_to_s3, upload_base64_to_s3, s3_enabled
from services.pdf import (
    generate_qr_code, generate_digital_signature_hash,
    format_datetime_ist, format_date_ist, get_logo_image,
)
from services.qc_report import (
    _is_new_template_schema, _normalize_template, _build_qc_sections_new,
    _categorize_step_to_sections, _merge_extracted_into_report,
    _build_empty_report_sections, _get_observation_value,
)

logger = logging.getLogger(__name__)
router = APIRouter()

# ==================== PDF REPORT GENERATION ====================

from fastapi.responses import Response
from io import BytesIO
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch, mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image as RLImage, Table, TableStyle, PageBreak, HRFlowable
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from pytz import timezone as pytz_timezone
import qrcode
import hashlib

@router.get("/tests/{test_id}/report/pdf")
async def generate_pdf_report(test_id: str, include_images: bool = True, user: dict = Depends(get_current_user)):
    """Generate a professional PDF report for a test session."""
    from pdf_builder import (
        get_pdf_styles, build_header, build_title_and_status,
        build_product_info, build_summary_table,
        build_step_details, build_signature_section,
    )
    from reportlab.platypus import SimpleDocTemplate
    
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")
    
    report_url = f"{os.environ.get('FRONTEND_URL', '')}/tester/verify/{test_id}"
    qr_bytes = generate_qr_code(report_url)
    digital_signature = generate_digital_signature_hash(session)
    certificate_id = f"VP-{test_id[:8].upper()}-{datetime.now(timezone.utc).strftime('%Y%m%d')}"
    
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=40, leftMargin=40, topMargin=50, bottomMargin=50)
    
    pdf_styles = get_pdf_styles()
    logo_data = get_logo_image()
    story = []
    
    build_header(story, test_id, pdf_styles["small"], logo_data)
    build_title_and_status(story, session, pdf_styles["title"], pdf_styles["subtitle"], format_datetime_ist)
    build_product_info(story, session, pdf_styles["section_header"], format_datetime_ist)
    build_summary_table(story, session, pdf_styles["section_header"])
    build_step_details(story, session, include_images, pdf_styles["section_header"], pdf_styles["normal"], pdf_styles["small"], format_datetime_ist)
    build_signature_section(story, session, qr_bytes, digital_signature, certificate_id, pdf_styles["section_header"], pdf_styles["small"], format_datetime_ist)
    
    doc.build(story)
    buffer.seek(0)
    
    serial = (session.get('serial_number') or test_id[:8]).replace('/', '-')
    filename = f"verification_report_{serial}.pdf"
    
    return Response(
        content=buffer.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )

# ==================== COMPARISON REPORT ENDPOINTS ====================

@router.post("/tests/compare")
async def generate_comparison_report(request: ComparisonReportRequest, user: dict = Depends(get_current_user)):
    """Generate a comparison analysis across multiple test sessions"""
    if len(request.test_ids) < 2:
        raise HTTPException(status_code=400, detail="At least 2 test IDs are required for comparison")
    
    if len(request.test_ids) > 10:
        raise HTTPException(status_code=400, detail="Maximum 10 tests can be compared at once")
    
    # Fetch all sessions
    sessions = []
    for test_id in request.test_ids:
        session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
        if session:
            sessions.append(session)
    
    if len(sessions) < 2:
        raise HTTPException(status_code=404, detail="Not enough valid test sessions found")
    
    # Analyze comparison
    comparison = {
        "test_count": len(sessions),
        "tests": [],
        "step_comparison": [],
        "summary": {
            "total_passed": 0,
            "total_failed": 0,
            "common_failures": [],
            "best_performing_test": None,
            "worst_performing_test": None,
            "average_pass_rate": 0
        },
        "generated_at": datetime.now(timezone.utc).isoformat()
    }
    
    # Collect step failure counts
    step_failures = {}
    pass_rates = []
    
    for session in sessions:
        passed_count = sum(1 for sr in session["step_results"] if sr["status"] == "pass")
        failed_count = sum(1 for sr in session["step_results"] if sr["status"] in ["fail", "warning"])
        total_steps = session["total_steps"]
        pass_rate = round((passed_count / total_steps) * 100, 1) if total_steps > 0 else 0
        pass_rates.append(pass_rate)
        
        test_info = {
            "id": session["id"],
            "serial_number": session.get("serial_number", "N/A"),
            "product_name": session["product_name"],
            "status": session["status"],
            "tester_name": session["tester_name"],
            "started_at": session["started_at"],
            "completed_at": session.get("completed_at"),
            "passed_steps": passed_count,
            "failed_steps": failed_count,
            "pass_rate": pass_rate
        }
        comparison["tests"].append(test_info)
        
        if session["status"] == "passed":
            comparison["summary"]["total_passed"] += 1
        else:
            comparison["summary"]["total_failed"] += 1
        
        # Track step failures
        for sr in session["step_results"]:
            if sr["status"] in ["fail", "warning"]:
                step_key = sr["step_name"]
                if step_key not in step_failures:
                    step_failures[step_key] = {"name": step_key, "failure_count": 0, "tests": []}
                step_failures[step_key]["failure_count"] += 1
                step_failures[step_key]["tests"].append(session.get("serial_number", session["id"][:8]))
    
    # Calculate averages and find best/worst
    comparison["summary"]["average_pass_rate"] = round(sum(pass_rates) / len(pass_rates), 1) if pass_rates else 0
    
    # Sort by pass rate to find best and worst
    sorted_tests = sorted(comparison["tests"], key=lambda x: x["pass_rate"], reverse=True)
    if sorted_tests:
        comparison["summary"]["best_performing_test"] = {
            "serial": sorted_tests[0].get("serial_number") or "",
            "pass_rate": sorted_tests[0]["pass_rate"]
        }
        comparison["summary"]["worst_performing_test"] = {
            "serial": sorted_tests[-1].get("serial_number") or "",
            "pass_rate": sorted_tests[-1]["pass_rate"]
        }
    
    # Get common failures (failures that occur in > 50% of tests)
    threshold = len(sessions) / 2
    common_failures = [
        {"step": k, "failure_count": v["failure_count"], "affected_tests": v["tests"]}
        for k, v in step_failures.items() 
        if v["failure_count"] >= threshold
    ]
    comparison["summary"]["common_failures"] = sorted(common_failures, key=lambda x: -x["failure_count"])[:5]
    
    # Step-by-step comparison
    all_steps = set()
    for session in sessions:
        for sr in session["step_results"]:
            all_steps.add((sr["step_number"], sr["step_name"]))
    
    for step_num, step_name in sorted(all_steps):
        step_data = {
            "step_number": step_num,
            "step_name": step_name,
            "results": []
        }
        for session in sessions:
            sr = next((s for s in session["step_results"] if s["step_number"] == step_num), None)
            if sr:
                step_data["results"].append({
                    "test_serial": session.get("serial_number", session["id"][:8]),
                    "status": sr["status"],
                    "confidence": (sr.get("ai_analysis") or {}).get("confidence", 0)
                })
        comparison["step_comparison"].append(step_data)
    
    return comparison

@router.post("/tests/compare/pdf")
async def generate_comparison_pdf(request: ComparisonReportRequest, user: dict = Depends(get_current_user)):
    """Generate a PDF comparison report across multiple test sessions"""
    # First get the comparison data
    if len(request.test_ids) < 2:
        raise HTTPException(status_code=400, detail="At least 2 test IDs are required for comparison")
    
    sessions = []
    for test_id in request.test_ids:
        session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
        if session:
            sessions.append(session)
    
    if len(sessions) < 2:
        raise HTTPException(status_code=404, detail="Not enough valid test sessions found")
    
    # Create PDF buffer
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=40, leftMargin=40, topMargin=50, bottomMargin=50)
    
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle('Title', parent=styles['Heading1'], fontSize=20, alignment=TA_CENTER, textColor=colors.HexColor('#1e293b'))
    section_style = ParagraphStyle('Section', parent=styles['Heading2'], fontSize=14, textColor=colors.HexColor('#0f172a'), spaceBefore=15)
    small_style = ParagraphStyle('Small', fontSize=9, textColor=colors.HexColor('#64748b'))
    
    story = []
    
    # Header with AxisIndia logo
    logo_data = get_logo_image()
    if logo_data:
        logo_img = RLImage(BytesIO(logo_data), width=80, height=30)
        header_data = [
            [logo_img,
             Paragraph("<b>VerifyPro</b> - Test Comparison Report", ParagraphStyle('Title', fontSize=14, textColor=colors.HexColor('#1e293b'), alignment=TA_CENTER))]
        ]
        header_table = Table(header_data, colWidths=[100, 415])
        header_table.setStyle(TableStyle([
            ('ALIGN', (0, 0), (0, 0), 'LEFT'),
            ('ALIGN', (1, 0), (1, 0), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ]))
        story.append(header_table)
        story.append(Spacer(1, 5))
        story.append(HRFlowable(width="100%", thickness=2, color=colors.HexColor('#f97316')))
        story.append(Spacer(1, 15))
    else:
        story.append(Paragraph("AxisIndia VerifyPro - Test Comparison Report", title_style))
    
    story.append(Paragraph(f"Comparing {len(sessions)} test sessions", ParagraphStyle('Subtitle', fontSize=11, alignment=TA_CENTER, textColor=colors.HexColor('#64748b'))))
    story.append(Spacer(1, 20))
    
    # Summary Table
    story.append(Paragraph("Summary Overview", section_style))
    
    passed = sum(1 for s in sessions if s["status"] == "passed")
    failed = len(sessions) - passed
    avg_pass_rate = sum(
        (sum(1 for sr in s["step_results"] if sr["status"] == "pass") / s["total_steps"]) * 100
        for s in sessions
    ) / len(sessions)
    
    summary_data = [
        ["Total Tests", str(len(sessions))],
        ["Passed", str(passed)],
        ["Failed", str(failed)],
        ["Avg Pass Rate", f"{avg_pass_rate:.1f}%"]
    ]
    
    summary_table = Table(summary_data, colWidths=[200, 315])
    summary_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#f1f5f9')),
        ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#e2e8f0')),
        ('TOPPADDING', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ('LEFTPADDING', (0, 0), (-1, -1), 10),
    ]))
    story.append(summary_table)
    story.append(Spacer(1, 15))
    
    # Test Details Table
    story.append(Paragraph("Test Sessions Compared", section_style))
    
    test_header = ["Serial #", "Product", "Status", "Pass Rate", "Date"]
    test_rows = [test_header]
    
    for s in sessions:
        passed_count = sum(1 for sr in s["step_results"] if sr["status"] == "pass")
        pass_rate = (passed_count / s["total_steps"]) * 100 if s["total_steps"] > 0 else 0
        test_rows.append([
            s.get("serial_number", "N/A")[:15],
            s["product_name"][:20],
            s["status"].upper(),
            f"{pass_rate:.1f}%",
            format_date_ist(s["started_at"])
        ])
    
    test_table = Table(test_rows, colWidths=[80, 140, 80, 80, 135])
    test_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1e293b')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#e2e8f0')),
        ('TOPPADDING', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ('ALIGN', (2, 0), (3, -1), 'CENTER'),
    ]))
    story.append(test_table)
    
    # Footer
    story.append(Spacer(1, 30))
    story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor('#e2e8f0')))
    story.append(Paragraph(f"Generated on {format_datetime_ist(datetime.now(timezone.utc).isoformat())}", small_style))
    
    doc.build(story)
    buffer.seek(0)
    
    return Response(
        content=buffer.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=comparison_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"}
    )

# Endpoint for sample tests creation
@router.post("/create-sample-tests")
async def create_sample_tests(user: dict = Depends(require_admin)):
    """Create two sample test reports - one without images, one with images"""
    import glob
    
    # Get product
    product = await db.products.find_one({}, {"_id": 0})
    if not product:
        raise HTTPException(status_code=404, detail="No product found. Please seed data first.")
    
    # Get steps
    steps = await db.verification_steps.find(
        {"product_id": product["id"]}, {"_id": 0}
    ).sort("step_number", 1).to_list(100)
    
    if not steps:
        raise HTTPException(status_code=404, detail="No verification steps found.")
    
    # Get images from Excel
    image_files = sorted(glob.glob("/tmp/excel_images/xl/media/image*.jpeg"))
    images_base64 = []
    for img_path in image_files[:15]:
        try:
            with open(img_path, "rb") as f:
                images_base64.append(base64.b64encode(f.read()).decode())
        except Exception:
            pass
    
    created_tests = []
    
    # Test 1: Without images - all passed
    test1_id = str(uuid.uuid4())
    test1_results = []
    for i, step in enumerate(steps):
        test1_results.append({
            "step_id": step["id"],
            "step_number": step["step_number"],
            "step_name": step["name"],
            "status": "pass",
            "captured_image_base64": None,
            "ai_analysis": {
                "status": "pass",
                "confidence": 95 + (i % 5),
                "summary": f"Step {step['step_number']} verification completed successfully.",
                "detected_values": {},
                "issues": []
            },
            "notes": "Verified by QC operator",
            "verified_at": datetime.now(timezone.utc).isoformat()
        })
    
    test1_doc = {
        "id": test1_id,
        "product_id": product["id"],
        "product_name": product["name"],
        "sensor_count": 2,
        "power_supply": "24W DC",
        "serial_number": "WQA-2024-001",
        "status": "passed",
        "current_step": 15,
        "total_steps": len(steps),
        "step_results": test1_results,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "tester_id": user["id"],
        "tester_name": user["name"]
    }
    await db.test_sessions.insert_one(test1_doc)
    test1_doc.pop("_id", None)
    created_tests.append({"id": test1_id, "serial": "WQA-2024-001", "type": "without_images"})
    
    # Test 2: With images - mixed results
    test2_id = str(uuid.uuid4())
    test2_results = []
    statuses = ["pass", "pass", "pass", "pass", "warning", "pass", "pass", "fail", "pass", "pass", "pass", "pass", "pass", "pass", "pass"]
    
    for i, step in enumerate(steps):
        status = statuses[i] if i < len(statuses) else "pass"
        img_base64 = images_base64[i] if i < len(images_base64) else None
        
        issues = []
        if status == "warning":
            issues = ["Minor deviation detected", "Manual verification recommended"]
        elif status == "fail":
            issues = ["Critical deviation detected", "Component needs replacement"]
        
        test2_results.append({
            "step_id": step["id"],
            "step_number": step["step_number"],
            "step_name": step["name"],
            "status": status,
            "captured_image_base64": img_base64,
            "ai_analysis": {
                "status": status,
                "confidence": 92 if status == "pass" else 75 if status == "warning" else 45,
                "summary": f"Step {step['step_number']}: {'Passed' if status == 'pass' else 'Warning detected' if status == 'warning' else 'Failed'}",
                "detected_values": {"value": 0.5 + (i * 0.1)},
                "issues": issues
            },
            "notes": f"Visual inspection {'passed' if status == 'pass' else 'needs attention'}",
            "verified_at": datetime.now(timezone.utc).isoformat()
        })
    
    test2_doc = {
        "id": test2_id,
        "product_id": product["id"],
        "product_name": product["name"],
        "sensor_count": 3,
        "power_supply": "230W AC",
        "serial_number": "WQA-2024-002",
        "status": "failed",
        "current_step": 15,
        "total_steps": len(steps),
        "step_results": test2_results,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "tester_id": user["id"],
        "tester_name": user["name"]
    }
    await db.test_sessions.insert_one(test2_doc)
    test2_doc.pop("_id", None)
    created_tests.append({"id": test2_id, "serial": "WQA-2024-002", "type": "with_images"})
    
    return {
        "message": "Created 2 sample tests",
        "tests": created_tests,
        "pdf_urls": {
            "without_images": f"/api/tests/{test1_id}/report/pdf?include_images=false",
            "with_images": f"/api/tests/{test2_id}/report/pdf?include_images=true"
        }
    }

# ==================== REFERENCE IMAGE UPLOAD ====================

@router.put("/steps/{step_id}/reference-image")
async def update_step_reference_image(step_id: str, data: ReferenceImageUpdate, user: dict = Depends(require_admin)):
    """Update the reference image for a verification step"""
    existing = await db.verification_steps.find_one({"id": step_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Step not found")
    
    update_fields = {"reference_image_base64": data.reference_image_base64}
    # Upload to S3 (CDN-backed) and store the URL; base64 kept as fallback
    if data.reference_image_base64:
        s3_url = await asyncio.to_thread(upload_base64_to_s3, data.reference_image_base64, f"step-references/{step_id}.jpg")
        if s3_url:
            update_fields["reference_image_url"] = s3_url

    await db.verification_steps.update_one(
        {"id": step_id},
        {"$set": update_fields}
    )

    updated = await db.verification_steps.find_one({"id": step_id}, {"_id": 0})
    return VerificationStepResponse(**updated)

@router.post("/steps/upload-reference-images")
async def upload_reference_images_from_excel(user: dict = Depends(require_admin)):
    """Load reference images from the uploaded Excel file and assign to steps"""
    import glob
    
    # Get all steps
    steps = await db.verification_steps.find({}, {"_id": 0}).sort("step_number", 1).to_list(100)
    
    # Get images from the extracted folder
    image_files = sorted(glob.glob("/tmp/excel_images/xl/media/image*.jpeg"))
    
    updated_count = 0
    for i, step in enumerate(steps[:min(len(image_files), len(steps))]):
        if i < len(image_files):
            try:
                with open(image_files[i], "rb") as f:
                    img_base64 = base64.b64encode(f.read()).decode()
                
                await db.verification_steps.update_one(
                    {"id": step["id"]},
                    {"$set": {"reference_image_base64": img_base64}}
                )
                updated_count += 1
            except Exception as e:
                logger.error(f"Failed to update image for step {step['step_number']}: {e}")
    
    return {"message": f"Updated {updated_count} steps with reference images", "total_images": len(image_files)}

# ==================== DOCUMENTATION ENDPOINT ====================

from fastapi.responses import FileResponse

@router.get("/documentation/technical-pdf")
async def get_technical_documentation():
    """Download technical documentation PDF (public access)"""
    pdf_path = "/app/backend/static/technical_documentation.pdf"
    
    if not os.path.exists(pdf_path):
        # Generate if not exists
        from generate_docs import create_documentation
        pdf_data = create_documentation()
        os.makedirs("/app/backend/static", exist_ok=True)
        with open(pdf_path, "wb") as f:
            f.write(pdf_data)
    
    return FileResponse(
        pdf_path,
        media_type="application/pdf",
        filename="AxisIndia_VerifyPro_Technical_Documentation.pdf"
    )

@router.get("/documentation/deployment-pdf")
async def get_deployment_guide():
    """Download deployment guide PDF (public access)"""
    pdf_path = "/app/frontend/public/AxisIndia_VerifyPro_Deployment_Guide.pdf"
    if not os.path.exists(pdf_path):
        raise HTTPException(status_code=404, detail="Deployment guide not found")
    return FileResponse(
        pdf_path,
        media_type="application/pdf",
        filename="AxisIndia_VerifyPro_Deployment_Guide.pdf"
    )

@router.get("/documentation/demo-deck")
async def get_demo_deck():
    """Download demo presentation"""
    import glob
    for path in ["/app/docs/VerifyPro_Axis_Demo.pptx", "docs/VerifyPro_Axis_Demo.pptx"]:
        if os.path.exists(path):
            return FileResponse(path, media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation", filename="VerifyPro_Axis_Demo.pptx")
    raise HTTPException(status_code=404, detail="Demo deck not found")


@router.get("/")
async def root():
    return {"message": "Product Verification System API"}

@router.get("/health")
async def health_check():
    """Diagnostic endpoint — checks MongoDB, env vars, and returns status"""
    checks = {}
    # MongoDB
    try:
        await db.command("ping")
        checks["mongodb"] = "connected"
    except Exception as e:
        checks["mongodb"] = f"FAILED: {str(e)}"
    # Env vars
    checks["MONGO_URL"] = "set" if os.environ.get("MONGO_URL") else "MISSING"
    checks["DB_NAME"] = db.name
    # Find authorized databases
    try:
        result = await client.admin.command("listDatabases", nameOnly=True)
        checks["available_databases"] = [d["name"] for d in result.get("databases", [])]
    except Exception:
        # Try connectionStatus to see auth info
        try:
            status = await db.command("connectionStatus")
            users = status.get("authInfo", {}).get("authenticatedUsers", [])
            checks["auth_user"] = [{"user": u.get("user"), "db": u.get("db")} for u in users]
        except Exception:
            checks["available_databases"] = "unable to list"
    checks["JWT_SECRET_KEY"] = "set" if os.environ.get("JWT_SECRET_KEY") else "MISSING"
    checks["GEMINI_API_KEY"] = "set" if os.environ.get("GEMINI_API_KEY") else "MISSING"
    checks["CORS_ORIGINS"] = os.environ.get("CORS_ORIGINS", "NOT SET (default: localhost:3000)")
    # User count
    try:
        user_count = await db.users.count_documents({})
        checks["users_in_db"] = user_count
    except Exception as e:
        checks["users_in_db"] = f"FAILED: {str(e)}"
    all_ok = checks["mongodb"] == "connected" and checks["MONGO_URL"] == "set" and checks["JWT_SECRET_KEY"] != "MISSING"
    return {"status": "healthy" if all_ok else "unhealthy", "checks": checks}

# ==================== CUSTOM QC REPORT ENDPOINTS ====================

# ---- New template-driven helpers ----

@router.post("/tests/{test_id}/custom-qc-report/prepare")
async def prepare_custom_qc_report(test_id: str, background_tasks: BackgroundTasks, user: dict = Depends(get_current_user)):
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")

    existing_report = session.get("custom_qc_report")

    # Load product type + template
    report_template = None
    report_title = None
    default_report_title = None
    session_field_mappings = {}
    report_header_config = None
    product = await db.products.find_one({"id": session.get("product_id")}, {"_id": 0, "product_type_id": 1, "qc_session_mappings": 1, "name": 1, "model_name": 1})
    if product and product.get("product_type_id"):
        session_field_mappings = product.get("qc_session_mappings") or {}
        product_type = await db.product_types.find_one({"id": product["product_type_id"]}, {"_id": 0})
        if product_type:
            report_template = product_type.get("report_template")
            report_header_config = product_type.get("report_header_config") or None
            if report_template:
                product_name = (product.get("name") or "").strip()
                model_name = (product.get("model_name") or "").strip()
                # Default title format: product_name - model_name - Inspection Report
                prefix_parts = [p for p in [product_name, model_name] if p]
                prefix = " - ".join(prefix_parts)
                default_report_title = f"{prefix} - Inspection Report" if prefix else "Inspection Report"
                # If user has already set a custom title, use that; otherwise use default
                report_title = default_report_title

    # Auto-fill known keys from session data
    _AUTO_FILL = {
        "qc_engineer":         session.get("tester_name", ""),
        "date_of_inspection":  (session.get("completed_at") or session.get("started_at", "")).split("T")[0],
        "enclosure_serial_no": session.get("serial_number", ""),
    }

    # If template defines general_detail_fields, build from those; otherwise use defaults
    gd_fields = (report_template or {}).get("general_detail_fields") if report_template else None
    if gd_fields:
        general_details = {f["key"]: _AUTO_FILL.get(f["key"], "") for f in gd_fields}
    else:
        general_details = {
            "qc_engineer":         _AUTO_FILL["qc_engineer"],
            "date_of_inspection":  _AUTO_FILL["date_of_inspection"],
            "enclosure_serial_no": _AUTO_FILL["enclosure_serial_no"],
            "customer_name":       "",
            "customer_po_wo":      "",
            "asl_so_no":           "",
        }

    step_results = session.get("step_results", [])

    # Upgrade old templates so the new qc_mapping code path always runs
    if report_template:
        report_template = _normalize_template(report_template)

    if _is_new_template_schema(report_template):
        # ---- New template-driven path ----
        step_ids = [sr.get("step_id") for sr in step_results if sr.get("step_id")]
        step_defs = {}
        if step_ids:
            step_docs = await db.verification_steps.find(
                {"id": {"$in": step_ids}},
                {"_id": 0, "id": 1, "cv_task": 1, "qc_mapping": 1, "qc_mappings": 1}
            ).to_list(500)
            step_defs = {s["id"]: s for s in step_docs}

        sections = _build_qc_sections_new(report_template, session, step_results, step_defs, session_field_mappings)

        # If a saved report exists, overlay it:
        # - keep saved general_details (engineer may have filled them in)
        # - keep saved remarks and manually-entered observations for non-step_result rows
        # - always use freshly computed observation for step_result rows
        # - keep saved report_title if user has customized it (different from default)
        if existing_report:
            saved_gd = existing_report.get("general_details") or {}
            merged_gd = {**general_details, **{k: v for k, v in saved_gd.items() if v}}
            general_details = merged_gd
            # Check if user has customized the report title
            saved_title = existing_report.get("report_title", "").strip()
            if saved_title and saved_title != default_report_title:
                report_title = saved_title
            saved_sections = existing_report.get("sections") or {}
            for sec_key, fresh_rows in sections.items():
                saved_rows = saved_sections.get(sec_key, [])
                for i, fresh_row in enumerate(fresh_rows):
                    saved_row = saved_rows[i] if i < len(saved_rows) else {}
                    # Always keep remarks from saved
                    if saved_row.get("remarks"):
                        fresh_row["remarks"] = saved_row["remarks"]

                    grid_cfg = fresh_row.get("grid_config")
                    is_configured_grid = (
                        fresh_row.get("observationType") == "grid" and grid_cfg and grid_cfg.get("configure_columns")
                        and isinstance(fresh_row.get("observation"), list) and isinstance(saved_row.get("observation"), list)
                    )
                    if is_configured_grid:
                        # Per-cell merge: ai/session_field cells are recomputed fresh every time,
                        # but whatever the engineer typed into static/manual cells is preserved.
                        # Only the last column can be individually configured per row; every other
                        # column is always static/manual (a plain pre-filled default).
                        grid_rows_cfg = grid_cfg.get("rows") or []
                        last_col_idx = len(grid_cfg.get("col_headers") or []) - 1
                        saved_obs = saved_row["observation"]
                        for gi, fresh_grid_row in enumerate(fresh_row["observation"]):
                            saved_grid_row = saved_obs[gi] if gi < len(saved_obs) else []
                            cell_cfg = grid_rows_cfg[gi] if gi < len(grid_rows_cfg) else {}
                            row_cell_source = cell_cfg.get("cell_source") or "manual"
                            for gj in range(len(fresh_grid_row)):
                                col_source = row_cell_source if gj == last_col_idx else "static"
                                if col_source in ("manual", "static"):
                                    saved_val = saved_grid_row[gj] if gj < len(saved_grid_row) else None
                                    if saved_val:
                                        fresh_grid_row[gj] = saved_val
                    # For non-step_result rows (and legacy/non-configured grids) keep saved observation if engineer filled it
                    elif fresh_row.get("source") != "step_result" and saved_row.get("observation"):
                        fresh_row["observation"] = saved_row["observation"]

        report_data = {
            "general_details": general_details,
            "report_title": report_title,
            "report_template": report_template,
            "sections": sections,
            "extraction_done": False,
            "previously_saved": bool(existing_report),
        }

        # Merge any previously completed extraction
        existing_extracted = session.get("custom_qc_extracted")
        if existing_extracted and existing_extracted.get("status") not in ("error", "skipped"):
            _merge_new_extraction(report_data, existing_extracted, report_template)
            report_data["extraction_done"] = True
        elif existing_extracted:
            report_data["extraction_done"] = True

    elif report_template and report_template.get("sections"):
        # ---- Old template format (rows have no 'id'/'source') — keyword fallback ----
        template_sections = {}
        for section_def in report_template["sections"]:
            key = section_def["key"]
            rows = []
            for idx, row_def in enumerate(section_def.get("rows", [])):
                rows.append({
                    "index": idx,
                    "check_point": row_def.get("particulars", row_def.get("label", "")),
                    "observation": "",
                    "remarks": "",
                    "observationType": row_def.get("observationType", "symbol"),
                })
            template_sections[key] = rows

        step_ids = [sr.get("step_id") for sr in step_results if sr.get("step_id")]
        step_defs_legacy = {}
        if step_ids:
            step_docs = await db.verification_steps.find(
                {"id": {"$in": step_ids}}, {"_id": 0, "id": 1, "report_mapping": 1}
            ).to_list(500)
            step_defs_legacy = {s["id"]: s for s in step_docs}

        _SYMBOLS = {"○", "×", "⊗", "/"}

        def _write_to_row(target, obs_str):
            existing = target["observation"]
            is_new_sym = obs_str in _SYMBOLS
            is_exist_sym = existing in _SYMBOLS or not existing
            if not existing:
                target["observation"] = obs_str
            elif not is_new_sym and is_exist_sym:
                target["observation"] = obs_str
            elif is_new_sym and not is_exist_sym:
                pass
            else:
                if obs_str not in existing:
                    target["observation"] += f", {obs_str}"

        for sr in step_results:
            sname = sr.get("step_name", "")
            status = sr.get("status", "pending")
            ai = sr.get("ai_analysis") or {}
            ocr = sr.get("ocr_text")
            step_def = step_defs_legacy.get(sr.get("step_id"), {})
            mapping = step_def.get("report_mapping")
            if mapping and mapping.get("section") in template_sections:
                sec = mapping["section"]
                idx = mapping.get("row_index", 0)
                rows = template_sections[sec]
                if idx < len(rows):
                    obs = _get_observation_value(status, ai, ocr, rows[idx].get("observationType", "symbol"))
                    _write_to_row(rows[idx], str(obs))
            else:
                for sec, idx, _cp, obs in _categorize_step_to_sections(sname, status, ai, ocr):
                    if sec in template_sections and idx < len(template_sections[sec]):
                        _write_to_row(template_sections[sec][idx], str(obs))

        report_data = {
            "general_details": general_details,
            "report_title": report_title,
            "report_template": report_template,
            "sections": template_sections,
            "extraction_done": False,
        }
        existing_extracted = session.get("custom_qc_extracted")
        if existing_extracted:
            if existing_extracted.get("status") not in ("error", "skipped"):
                _merge_extracted_into_report(report_data, existing_extracted)
            report_data["extraction_done"] = True

    else:
        # ---- Legacy hardcoded path (no template at all) ----
        mechanical, electrical, technical, packing = _build_empty_report_sections()
        sensor_count = session.get("sensor_count", 1)
        try:
            sc = int(sensor_count)
        except (ValueError, TypeError):
            sc = 1
        technical[0]["observation"] = "Dual" if sc >= 2 else "Single"

        _SYMBOLS = {"○", "×", "⊗", "/"}

        def _write_legacy(target, obs_str):
            existing = target["observation"]
            is_new_sym = obs_str in _SYMBOLS
            is_exist_sym = existing in _SYMBOLS or not existing
            if not existing:
                target["observation"] = obs_str
            elif not is_new_sym and is_exist_sym:
                target["observation"] = obs_str
            elif is_new_sym and not is_exist_sym:
                pass
            else:
                if obs_str not in existing:
                    target["observation"] += f", {obs_str}"

        for sr in step_results:
            sname = sr.get("step_name", "")
            status = sr.get("status", "pending")
            ai = sr.get("ai_analysis") or {}
            ocr = sr.get("ocr_text")
            for sec, idx, _cp, obs in _categorize_step_to_sections(sname, status, ai, ocr):
                tgt = None
                if sec == "mechanical" and idx < len(mechanical): tgt = mechanical[idx]
                elif sec == "electrical" and idx < len(electrical): tgt = electrical[idx]
                elif sec == "technical" and idx < len(technical): tgt = technical[idx]
                elif sec == "packing" and idx < len(packing): tgt = packing[idx]
                if tgt:
                    _write_legacy(tgt, str(obs))

        report_data = {
            "general_details": general_details,
            "mechanical": mechanical,
            "electrical": electrical,
            "technical": technical,
            "packing": packing,
            "extraction_done": False,
        }
        existing_extracted = session.get("custom_qc_extracted")
        if existing_extracted:
            if existing_extracted.get("status") not in ("error", "skipped"):
                _merge_extracted_into_report(report_data, existing_extracted)
            report_data["extraction_done"] = True

    return report_data


def _merge_new_extraction(report_data: dict, extracted: dict, template: dict):
    """Merge new-format extracted data ({ sec__row__step: {key: val} }) into report sections."""
    sections = report_data.get("sections", {})
    sep_map = {}  # (sec_key, row_id) -> separator
    for sec in template.get("sections", []):
        for row_def in sec.get("rows", []):
            sep_map[(sec["key"], row_def["id"])] = row_def.get("separator", ", ")

    # Group values by (section_key, row_id)
    grouped = {}
    for store_key, values in extracted.items():
        if not isinstance(values, dict) or values.get("error"):
            continue
        parts = store_key.split("__")
        if len(parts) < 2:
            continue
        sec_key, row_id = parts[0], parts[1]
        extraction_key = values.get("_extraction_key")
        val = values.get(extraction_key) if extraction_key else None
        if val is None:
            # Try any non-meta value
            val = next((str(v) for k, v in values.items() if k != "_extraction_key" and v), None)
        if val:
            grouped.setdefault((sec_key, row_id), []).append(str(val))

    for (sec_key, row_id), vals in grouped.items():
        rows = sections.get(sec_key, [])
        target = next((r for r in rows if r.get("id") == row_id), None)
        if target and not target.get("observation"):
            sep = sep_map.get((sec_key, row_id), ", ")
            target["observation"] = sep.join(v for v in vals if v not in (target.get("observation") or "").split(sep))


async def _extract_details_for_qc_report(test_id: str):
    """Background task: for each empty text row in the QC template, send a targeted
    Gemini prompt using the row's extractionKey to get a clean, focused value."""
    import json as _json
    try:
        from google import genai as google_genai

        api_key = os.environ.get('GEMINI_API_KEY', '').strip()
        if not api_key or len(api_key) < 30:
            logger.warning("[CustomQC] Gemini API key not configured, skipping extraction")
            await db.test_sessions.update_one(
                {"id": test_id},
                {"$set": {"custom_qc_extracted": {"status": "skipped", "reason": "Gemini API key not configured"}}}
            )
            return

        session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
        if not session:
            return

        # Load template
        report_template = None
        product = await db.products.find_one({"id": session.get("product_id")}, {"_id": 0, "product_type_id": 1})
        if product and product.get("product_type_id"):
            pt = await db.product_types.find_one({"id": product["product_type_id"]}, {"_id": 0, "report_template": 1})
            if pt:
                report_template = pt.get("report_template")

        step_results = session.get("step_results", [])
        step_ids = [sr.get("step_id") for sr in step_results if sr.get("step_id")]
        step_defs = {}
        if step_ids:
            step_docs = await db.verification_steps.find(
                {"id": {"$in": step_ids}}, {"_id": 0, "id": 1, "qc_mapping": 1, "qc_mappings": 1}
            ).to_list(500)
            step_defs = {s["id"]: s for s in step_docs}

        # Normalize template so old-schema rows get ids/source
        if report_template:
            report_template = _normalize_template(report_template)

        # Build lookup: (section_key, row_id) -> list of step_results with images
        row_to_steps = {}
        for sr in step_results:
            if not sr.get("captured_image_base64"):
                continue
            step_def = step_defs.get(sr.get("step_id"), {})
            all_mappings = []
            qm = step_def.get("qc_mapping")
            if isinstance(qm, dict):
                all_mappings.append(qm)
            for qm in (step_def.get("qc_mappings") or []):
                if isinstance(qm, dict):
                    all_mappings.append(qm)
            for qm in all_mappings:
                key = (qm.get("section_key"), qm.get("row_id"))
                if key[0] and key[1]:
                    row_to_steps.setdefault(key, []).append(sr)

        genai_client = google_genai.Client(api_key=api_key)
        extracted = {}

        if _is_new_template_schema(report_template):
            # Build row label lookup from template
            row_labels = {}
            for section_def in report_template.get("sections", []):
                for row_def in section_def.get("rows", []):
                    row_labels[(section_def["key"], row_def["id"])] = row_def.get("label", row_def["id"])

            # Drive extraction from steps: each step that has extraction_key in its qc_mapping(s)
            for step_id, step_def in step_defs.items():
                all_qm = list(step_def.get("qc_mappings") or [])
                if not all_qm and step_def.get("qc_mapping"):
                    all_qm = [step_def["qc_mapping"]]

                for qm in all_qm:
                    if not isinstance(qm, dict):
                        continue
                    extraction_key = qm.get("extraction_key")
                    if not extraction_key:
                        continue
                    sec_key = qm.get("section_key")
                    row_id = qm.get("row_id")
                    if not sec_key or not row_id:
                        continue
                    label = row_labels.get((sec_key, row_id), row_id)
                    sr_for_step = [sr for sr in row_to_steps.get((sec_key, row_id), []) if sr.get("step_id") == step_id]

                    for sr in sr_for_step:
                        store_key = f"{sec_key}__{row_id}__{sr.get('step_id', 'unknown')}"
                        prompt = (
                            f"Extract the '{label}' from this image.\n"
                            f"Return JSON with exactly one key: {{\"{extraction_key}\": \"<value>\"}}.\n"
                            f"Return only the value as a plain string (no booleans, no descriptions).\n"
                            f"If not visible or unreadable, return {{\"{extraction_key}\": null}}."
                        )
                        try:
                            img_b64 = sr["captured_image_base64"]
                            content_parts = [
                                {"text": prompt},
                                {"inline_data": {"mime_type": "image/jpeg", "data": img_b64}}
                            ]
                            response = await genai_client.aio.models.generate_content(
                                model=GEMINI_MODEL,
                                contents=[{"parts": content_parts}]
                            )
                            raw = response.text.strip()
                            if "```json" in raw:
                                raw = raw.split("```json")[1].split("```")[0]
                            elif "```" in raw:
                                raw = raw.split("```")[1].split("```")[0]
                            result = _json.loads(raw)
                            result["_extraction_key"] = extraction_key
                            extracted[store_key] = result
                            logger.info(f"[CustomQC] Extracted '{label}' for row {row_id}: {result.get(extraction_key)}")
                        except Exception as e:
                            logger.warning(f"[CustomQC] Extraction failed for step '{step_id}' row '{row_id}': {e}")
                            extracted[store_key] = {"error": str(e), "_extraction_key": extraction_key}
        else:
            # Legacy extraction for old-format templates
            for sr in step_results:
                image_b64 = sr.get("captured_image_base64")
                if not image_b64:
                    continue
                name_lower = sr.get("step_name", "").lower()
                prompt = extract_key = None
                if any(kw in name_lower for kw in ("controller", "sensor", "tag", "plate", "label", "serial")):
                    prompt = ("Extract controller model/serial number, sensor serial number, tag plate number. "
                              "Return JSON: {controller_number, sensor_number, tag_plate_number}. Null if not visible.")
                    extract_key = f"identifiers_{sr.get('step_id', name_lower)}"
                elif any(kw in name_lower for kw in ("pack", "finish", "clean", "kit")):
                    prompt = ("Assess: visual finish quality, cleanliness, touch-up needed, sensor kit presence, packing quality. "
                              "Return JSON: {finish_quality, cleanliness, touch_up_needed, sensor_kit_present, packing_quality}.")
                    extract_key = f"packing_{sr.get('step_id', name_lower)}"
                if not prompt:
                    continue
                try:
                    content_parts = [{"text": prompt}, {"inline_data": {"mime_type": "image/jpeg", "data": image_b64}}]
                    response = await genai_client.aio.models.generate_content(model=GEMINI_MODEL, contents=[{"parts": content_parts}])
                    raw = response.text.strip()
                    if "```json" in raw: raw = raw.split("```json")[1].split("```")[0]
                    elif "```" in raw: raw = raw.split("```")[1].split("```")[0]
                    extracted[extract_key] = _json.loads(raw)
                except Exception as e:
                    extracted[extract_key] = {"error": str(e)}

        await db.test_sessions.update_one(
            {"id": test_id},
            {"$set": {"custom_qc_extracted": extracted}}
        )
        logger.info(f"[CustomQC] Extraction complete for {test_id[:8]}, {len(extracted)} entries")

    except Exception as e:
        logger.error(f"[CustomQC] Background extraction failed for {test_id[:8]}: {e}")
        await db.test_sessions.update_one(
            {"id": test_id},
            {"$set": {"custom_qc_extracted": {"status": "error", "reason": str(e)}}}
        )


@router.post("/tests/{test_id}/custom-qc-report/extract")
async def trigger_ai_extraction(test_id: str, background_tasks: BackgroundTasks, user: dict = Depends(get_current_user)):
    """Manually trigger AI extraction for this test session's QC report."""
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0, "id": 1})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")
    # Clear any previous extraction so it re-runs fresh
    await db.test_sessions.update_one(
        {"id": test_id},
        {"$unset": {"custom_qc_extracted": ""}}
    )
    background_tasks.add_task(_extract_details_for_qc_report, test_id)
    return {"status": "started"}


@router.get("/tests/{test_id}/custom-qc-report/extraction-status")
async def get_extraction_status(test_id: str, user: dict = Depends(get_current_user)):
    session = await db.test_sessions.find_one(
        {"id": test_id}, {"_id": 0, "custom_qc_extracted": 1, "product_id": 1}
    )
    extracted = (session or {}).get("custom_qc_extracted")
    if not extracted:
        return {"status": "extracting", "extracted_data": None}
    if extracted.get("status") in ("skipped", "error"):
        return {"status": "complete", "extracted_data": None}

    # Detect format: new keys contain "__", legacy use "identifiers_" / "packing_" prefixes
    is_new_format = any("__" in k for k in extracted if not k.startswith("_"))

    if is_new_format:
        # Load template for separator info
        report_template = None
        product = await db.products.find_one({"id": session.get("product_id")}, {"_id": 0, "product_type_id": 1})
        if product and product.get("product_type_id"):
            pt = await db.product_types.find_one({"id": product["product_type_id"]}, {"_id": 0, "report_template": 1})
            if pt:
                report_template = pt.get("report_template")

        sep_map = {}
        if report_template:
            for sec in report_template.get("sections", []):
                for row_def in sec.get("rows", []):
                    sep_map[(sec["key"], row_def["id"])] = row_def.get("separator", ", ")

        grouped = {}
        for store_key, values in extracted.items():
            if store_key.startswith("_") or not isinstance(values, dict) or values.get("error"):
                continue
            parts = store_key.split("__")
            if len(parts) < 2:
                continue
            sec_key, row_id = parts[0], parts[1]
            extraction_key = values.get("_extraction_key")
            val = values.get(extraction_key) if extraction_key else None
            if val is None:
                val = next((str(v) for k, v in values.items() if k != "_extraction_key" and v and str(v).lower() not in ("true", "false", "null", "none")), None)
            if val:
                grouped.setdefault((sec_key, row_id), []).append(str(val))

        merged = {}
        for (sec_key, row_id), vals in grouped.items():
            sep = sep_map.get((sec_key, row_id), ", ")
            unique_vals = list(dict.fromkeys(vals))  # preserve order, deduplicate
            merged.setdefault(sec_key, {})[row_id] = sep.join(unique_vals)

        return {"status": "complete", "extracted_data": merged}

    else:
        # Legacy format
        merged = {"mechanical": {}, "packing": {}}
        for key, values in extracted.items():
            if not isinstance(values, dict) or values.get("error"):
                continue
            if key.startswith("identifiers_"):
                if values.get("controller_number"): merged["mechanical"][1] = values["controller_number"]
                if values.get("sensor_number"): merged["mechanical"][2] = values["sensor_number"]
                if values.get("tag_plate_number"): merged["mechanical"][3] = values["tag_plate_number"]
            elif key.startswith("packing_"):
                for field, idx in {"finish_quality": 0, "cleanliness": 1, "touch_up_needed": 2, "sensor_kit_present": 3, "packing_quality": 4}.items():
                    if values.get(field):
                        merged["packing"][idx] = str(values[field])
        return {"status": "complete", "extracted_data": merged}


@router.post("/tests/{test_id}/custom-qc-report/save")
async def save_custom_qc_report(test_id: str, report_data: CustomQCReportSave, user: dict = Depends(get_current_user)):
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0, "id": 1})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")
    await db.test_sessions.update_one(
        {"id": test_id},
        {"$set": {
            "custom_qc_report": report_data.dict(),
            "custom_qc_report_saved_at": datetime.now(timezone.utc).isoformat(),
            "custom_qc_report_saved_by": user["name"]
        }}
    )
    return {"status": "saved"}


@router.get("/tests/{test_id}/custom-qc-report/pdf")
async def generate_custom_qc_report_pdf(test_id: str, user: dict = Depends(get_current_user)):
    session = await db.test_sessions.find_one({"id": test_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")
    report_data = session.get("custom_qc_report")
    if not report_data:
        raise HTTPException(status_code=400, detail="Custom QC report not saved yet. Please prepare and save first.")

    # Fetch product → model_name and product_type → report_header_config + live report_template
    product = await db.products.find_one(
        {"id": session.get("product_id")},
        {"_id": 0, "name": 1, "model_name": 1, "product_type_id": 1}
    )
    model_name = (product or {}).get("model_name") or ""
    header_config = None
    if product and product.get("product_type_id"):
        pt = await db.product_types.find_one(
            {"id": product["product_type_id"]},
            {"_id": 0, "report_header_config": 1, "report_template": 1}
        )
        header_config = (pt or {}).get("report_header_config") or None
        live_template = (pt or {}).get("report_template") or {}
        saved_rt = report_data.get("report_template") or {}
        merged_rt = {**saved_rt}
        # Always apply live general_detail_fields
        if "general_detail_fields" in live_template:
            merged_rt["general_detail_fields"] = live_template["general_detail_fields"]
        # Always rebuild title from current product name + model name
        product_name = (product.get("name") or "").strip()
        product_model = (product.get("model_name") or "").strip()
# Don't regenerate the title
        report_data["report_template"]["_report_title_override"] = (
            report_data.get("report_title")
        )
    try:
        from custom_qc_pdf_builder import build_custom_qc_report
        pdf_bytes = build_custom_qc_report(
            report_data,
            model_name=model_name,
            header_config=header_config,
        )
    except Exception as e:
        logger.error(f"[CustomQC] PDF generation failed for test {test_id[:8]}: {e}")
        raise HTTPException(status_code=500, detail=f"PDF generation failed: {str(e)}")
    pdf_title = merged_rt.get("_report_title_override", "").strip() if product else ""
    if not pdf_title:
        pdf_title = report_data.get("report_title", "").strip()

    if pdf_title:
        filename = f"{pdf_title}.pdf".replace('/', '-').replace('\\', '-')
    else:
        serial = (session.get("serial_number") or test_id[:8]).replace('/', '-')
        filename = f"custom_qc_report_{serial}.pdf"

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )
