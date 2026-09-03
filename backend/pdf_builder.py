"""
PDF Report Builder helpers for generate_pdf_report.
Extracted from server.py to reduce function complexity.
"""
import base64
import logging
from io import BytesIO
from datetime import datetime, timezone

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import inch
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import (
    Paragraph, Table, TableStyle, Spacer, PageBreak,
    HRFlowable, Image as RLImage, KeepTogether
)

logger = logging.getLogger(__name__)


def get_pdf_styles():
    """Return all PDF styles used in the report."""
    styles = getSampleStyleSheet()

    title = ParagraphStyle(
        'CustomTitle', parent=styles['Heading1'], fontSize=22,
        alignment=TA_CENTER, spaceAfter=5,
        textColor=colors.HexColor('#1e293b'), fontName='Helvetica-Bold')

    subtitle = ParagraphStyle(
        'Subtitle', parent=styles['Normal'], fontSize=11,
        alignment=TA_CENTER, spaceAfter=20,
        textColor=colors.HexColor('#64748b'))

    section_header = ParagraphStyle(
        'SectionHeader', parent=styles['Heading2'], fontSize=14,
        spaceBefore=20, spaceAfter=10,
        textColor=colors.HexColor('#0f172a'),
        fontName='Helvetica-Bold', borderPadding=5)

    normal = ParagraphStyle(
        'CustomNormal', parent=styles['Normal'], fontSize=10,
        textColor=colors.HexColor('#334155'), leading=14)

    small = ParagraphStyle(
        'Small', parent=styles['Normal'], fontSize=9,
        textColor=colors.HexColor('#64748b'), leading=12)

    return {
        "title": title, "subtitle": subtitle,
        "section_header": section_header,
        "normal": normal, "small": small,
    }


# Status colour lookup
_STATUS_COLORS = {
    "passed": ("#10b981", "#d1fae5"),
    "failed": ("#ef4444", "#fee2e2"),
    "pass":   ("#10b981", "#d1fae5"),
    "fail":   ("#ef4444", "#fee2e2"),
    "warning": ("#f59e0b", "#fef3c7"),
}
_DEFAULT_STATUS = ("#94a3b8", "#f1f5f9")


def _status_colors(status: str):
    return _STATUS_COLORS.get(status, _DEFAULT_STATUS)


def build_header(story, test_id, small_style, logo_data):
    """Add logo header and orange rule."""
    if logo_data:
        from reportlab.lib.utils import ImageReader  # noqa: F401
        logo_img = RLImage(BytesIO(logo_data), width=80, height=30)
        header_data = [
            [logo_img,
             Paragraph("<b>VerifyPro</b><br/>Quality Control System",
                        ParagraphStyle('Logo', fontSize=11, textColor=colors.HexColor('#1e293b'), alignment=TA_CENTER)),
             Paragraph(f"Report ID: {test_id[:8].upper()}", small_style)]
        ]
    else:
        header_data = [
            [Paragraph("<b>AXISINDIA</b>", ParagraphStyle('Logo', fontSize=16, textColor=colors.HexColor('#f97316'))),
             Paragraph("<b>VerifyPro</b><br/>Quality Control System",
                        ParagraphStyle('SubLogo', fontSize=11, textColor=colors.HexColor('#1e293b'), alignment=TA_CENTER)),
             Paragraph(f"Report ID: {test_id[:8].upper()}", small_style)]
        ]

    tbl = Table(header_data, colWidths=[150, 200, 150])
    tbl.setStyle(TableStyle([
        ('ALIGN', (0, 0), (0, 0), 'LEFT'),
        ('ALIGN', (1, 0), (1, 0), 'CENTER'),
        ('ALIGN', (2, 0), (2, 0), 'RIGHT'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 10))
    story.append(HRFlowable(width="100%", thickness=2, color=colors.HexColor('#f97316')))
    story.append(Spacer(1, 20))


def build_title_and_status(story, session, title_style, subtitle_style, format_datetime_ist):
    """Add report title and status badge."""
    story.append(Paragraph("Product Verification Report", title_style))
    story.append(Paragraph(
        f"Generated on {format_datetime_ist(datetime.now(timezone.utc).isoformat())}",
        subtitle_style))

    fg, bg = _status_colors(session["status"])
    status_para = Paragraph(
        f"<b>{session['status'].upper()}</b>",
        ParagraphStyle('Status', fontSize=14, textColor=colors.HexColor(fg), alignment=TA_CENTER))
    inner = Table([[status_para]], colWidths=[120])
    inner.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor(bg)),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ('LEFTPADDING', (0, 0), (-1, -1), 15),
        ('RIGHTPADDING', (0, 0), (-1, -1), 15),
        ('ROUNDEDCORNERS', [5, 5, 5, 5]),
    ]))
    wrapper = Table([[inner]], colWidths=[515])
    wrapper.setStyle(TableStyle([('ALIGN', (0, 0), (-1, -1), 'CENTER')]))
    story.append(wrapper)
    story.append(Spacer(1, 25))


_INFO_TABLE_STYLE = TableStyle([
    ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#f1f5f9')),
    ('TEXTCOLOR', (0, 0), (-1, -1), colors.HexColor('#1e293b')),
    ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
    ('FONTSIZE', (0, 0), (-1, -1), 10),
    ('BOTTOMPADDING', (0, 0), (-1, -1), 10),
    ('TOPPADDING', (0, 0), (-1, -1), 10),
    ('LEFTPADDING', (0, 0), (-1, -1), 10),
    ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#e2e8f0')),
])


def build_product_info(story, session, section_header_style, format_datetime_ist):
    """Add product info and session details sections."""
    story.append(Paragraph("Product Information", section_header_style))
    product_rows = [
        ["Product Name", session["product_name"]],
        ["Serial Number", session.get("serial_number") or "N/A"],
        ["Sensor Configuration", f"{session['sensor_count']} Sensor{'s' if (session['sensor_count'] or 0) > 1 else ''}" if session.get('sensor_count') is not None else "N/A"],
        ["Power Supply", session.get("power_supply") or "N/A"],
    ]
    tbl = Table(product_rows, colWidths=[150, 365])
    tbl.setStyle(_INFO_TABLE_STYLE)
    story.append(tbl)
    story.append(Spacer(1, 15))

    story.append(Paragraph("Test Session Details", section_header_style))
    session_rows = [
        ["Tester Name", session["tester_name"]],
        ["Test Started", format_datetime_ist(session["started_at"])],
        ["Test Completed", format_datetime_ist(session.get("completed_at")) if session.get("completed_at") else "In Progress"],
    ]
    tbl2 = Table(session_rows, colWidths=[150, 365])
    tbl2.setStyle(_INFO_TABLE_STYLE)
    story.append(tbl2)
    story.append(Spacer(1, 15))


def build_summary_table(story, session, section_header_style):
    """Add summary statistics section."""
    step_results = session["step_results"]
    total = session["total_steps"]
    passed = sum(1 for sr in step_results if sr["status"] == "pass")
    failed = sum(1 for sr in step_results if sr["status"] == "fail")
    warnings = sum(1 for sr in step_results if sr["status"] == "warning")
    pending = sum(1 for sr in step_results if sr["status"] == "pending")
    rate = round((passed / total) * 100, 1) if total > 0 else 0

    story.append(Paragraph("Test Summary", section_header_style))
    data = [
        ["Total Steps", "Passed", "Failed", "Warnings", "Pending", "Pass Rate"],
        [str(total), str(passed), str(failed), str(warnings), str(pending), f"{rate}%"]
    ]
    tbl = Table(data, colWidths=[85] * 6)
    tbl.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1e293b')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('BACKGROUND', (1, 1), (1, 1), colors.HexColor('#d1fae5')),
        ('BACKGROUND', (2, 1), (2, 1), colors.HexColor('#fee2e2')),
        ('BACKGROUND', (3, 1), (3, 1), colors.HexColor('#fef3c7')),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 10),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 10),
        ('TOPPADDING', (0, 0), (-1, -1), 10),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#e2e8f0')),
    ]))
    story.append(tbl)


def build_step_details(story, session, include_images, section_header_style, normal_style, small_style, format_datetime_ist):
    """Add per-step verification results with optional images."""
    story.append(PageBreak())
    story.append(Paragraph("Verification Steps Detail", section_header_style))
    story.append(Spacer(1, 10))

    for sr in session["step_results"]:
        fg, bg = _status_colors(sr["status"])

        # Collect all flowables for this step so KeepTogether prevents
        # the image splitting onto a separate page from the step header.
        step_elems = []

        hdr_data = [[
            Paragraph(f"<b>Step {sr['step_number']}: {sr['step_name']}</b>",
                      ParagraphStyle('StepTitle', fontSize=11, textColor=colors.HexColor('#0f172a'))),
            Paragraph(f"<b>{sr['status'].upper()}</b>",
                      ParagraphStyle('StepStatus', fontSize=10, textColor=colors.HexColor(fg), alignment=TA_CENTER))
        ]]
        hdr_tbl = Table(hdr_data, colWidths=[415, 80])
        hdr_tbl.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (0, 0), colors.HexColor('#f8fafc')),
            ('BACKGROUND', (1, 0), (1, 0), colors.HexColor(bg)),
            ('ALIGN', (0, 0), (0, 0), 'LEFT'),
            ('ALIGN', (1, 0), (1, 0), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
            ('LEFTPADDING', (0, 0), (-1, -1), 10),
            ('RIGHTPADDING', (0, 0), (-1, -1), 10),
            ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#e2e8f0')),
        ]))
        step_elems.append(hdr_tbl)

        if sr.get("verified_at"):
            step_elems.append(Paragraph(f"Verified: {format_datetime_ist(sr['verified_at'])}", small_style))

        analysis = sr.get("ai_analysis")
        if analysis:
            if analysis.get("summary"):
                step_elems.append(Spacer(1, 5))
                step_elems.append(Paragraph(f"<i>Analysis: {analysis['summary']}</i>", normal_style))
            if analysis.get("confidence"):
                step_elems.append(Paragraph(f"Confidence: {analysis['confidence']}%", small_style))
            issues = analysis.get("issues") or []
            if issues:
                step_elems.append(Paragraph(f"<font color='#ef4444'>Issues: {', '.join(issues[:3])}</font>", small_style))

        if sr.get("notes"):
            step_elems.append(Paragraph(f"Notes: {sr['notes']}", small_style))

        if include_images and sr.get("captured_image_base64"):
            try:
                img_data = base64.b64decode(sr["captured_image_base64"])
                img = RLImage(BytesIO(img_data), width=3.5 * inch, height=2.5 * inch)
                step_elems.append(Spacer(1, 8))
                img_tbl = Table([[img]], colWidths=[515])
                img_tbl.setStyle(TableStyle([
                    ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                    ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#e2e8f0')),
                    ('TOPPADDING', (0, 0), (-1, -1), 5),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
                ]))
                step_elems.append(img_tbl)
            except Exception as e:
                logger.error(f"Failed to add image for step {sr['step_number']}: {e}")

        step_elems.append(Spacer(1, 15))
        story.append(KeepTogether(step_elems))


def build_signature_section(story, session, qr_bytes, digital_signature, certificate_id,
                            section_header_style, small_style, format_datetime_ist):
    """Add QR code, digital signature, and footer."""
    story.append(PageBreak())
    story.append(Paragraph("Report Verification", section_header_style))
    story.append(Spacer(1, 10))

    try:
        qr_image = RLImage(BytesIO(qr_bytes), width=1.5 * inch, height=1.5 * inch)
        qr_text_style = ParagraphStyle('QRText', fontSize=9, textColor=colors.HexColor('#475569'), alignment=TA_LEFT, leading=14)
        qr_info = [[
            qr_image,
            Paragraph(f"""<b>Quick Access QR Code</b><br/>
             Scan this code to access the digital version of this report.<br/><br/>
             <b>Digital Certificate ID:</b> {certificate_id}<br/>
             <b>Digital Signature:</b> {digital_signature}<br/>
             <b>Report Generated:</b> {format_datetime_ist(datetime.now(timezone.utc).isoformat())}<br/>
             <b>Tester:</b> {session['tester_name']}""", qr_text_style)
        ]]
        qr_tbl = Table(qr_info, colWidths=[130, 385])
        qr_tbl.setStyle(TableStyle([
            ('ALIGN', (0, 0), (0, 0), 'CENTER'),
            ('ALIGN', (1, 0), (1, 0), 'LEFT'),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#f8fafc')),
            ('BOX', (0, 0), (-1, -1), 1, colors.HexColor('#e2e8f0')),
            ('TOPPADDING', (0, 0), (-1, -1), 15),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 15),
            ('LEFTPADDING', (0, 0), (-1, -1), 15),
            ('RIGHTPADDING', (0, 0), (-1, -1), 15),
        ]))
        story.append(qr_tbl)
    except Exception as e:
        logger.error(f"Failed to add QR code: {e}")

    story.append(Spacer(1, 20))

    sig_style = ParagraphStyle('Signature', fontSize=10, textColor=colors.HexColor('#1e293b'), alignment=TA_CENTER)
    sig_rows = [
        [Paragraph("<b>DIGITAL SIGNATURE VERIFICATION</b>", sig_style)],
        [Paragraph("This document has been digitally signed and verified.", small_style)],
        [Paragraph(f"<b>Signature Hash:</b> {digital_signature}",
                   ParagraphStyle('SigHash', fontSize=12, fontName='Courier', textColor=colors.HexColor('#2563eb'), alignment=TA_CENTER))],
        [Paragraph(f"Certificate: {certificate_id}", small_style)],
    ]
    sig_tbl = Table(sig_rows, colWidths=[515])
    sig_tbl.setStyle(TableStyle([
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#eff6ff')),
        ('BOX', (0, 0), (-1, -1), 2, colors.HexColor('#2563eb')),
        ('TOPPADDING', (0, 0), (-1, -1), 10),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 10),
    ]))
    story.append(sig_tbl)

    story.append(Spacer(1, 20))
    story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor('#e2e8f0')))
    story.append(Spacer(1, 10))

    footer_style = ParagraphStyle('Footer', fontSize=8, textColor=colors.HexColor('#94a3b8'), alignment=TA_CENTER)
    story.append(Paragraph("This report was automatically generated by VerifyPro Quality Control System", footer_style))
    story.append(Paragraph(f"Report generated on {format_datetime_ist(datetime.now(timezone.utc).isoformat())}", footer_style))
    story.append(Paragraph(f"Digital Certificate: {certificate_id} | Signature: {digital_signature}", footer_style))
