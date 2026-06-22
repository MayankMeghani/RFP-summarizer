"""
Custom QC PDF Report Builder for Axis Solutions Water Analyser System Inspection Report.
Generates a structured inspection report PDF matching the formal Axis template.
"""
import logging
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import inch, mm
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, HRFlowable,
)

logger = logging.getLogger(__name__)


def _fmt_date(raw: str) -> str:
    """Convert YYYY-MM-DD (HTML date input) or any ISO date to DD MM YYYY."""
    if not raw:
        return ""
    try:
        from datetime import datetime
        for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
            try:
                return datetime.strptime(raw.strip(), fmt).strftime("%d-%m-%Y")
            except ValueError:
                continue
    except Exception:
        pass
    return raw


# Page dimensions
PAGE_WIDTH, PAGE_HEIGHT = A4
MARGIN = 40

# Color palette
DARK_BLUE = colors.HexColor('#1a237e')
HEADER_BG = colors.HexColor('#1a237e')
SECTION_BG = colors.HexColor('#e8eaf6')
SECTION_TEXT = colors.HexColor('#1a237e')
BORDER_COLOR = colors.HexColor('#333333')
LIGHT_BORDER = colors.HexColor('#999999')
LIGHT_GRAY_BG = colors.HexColor('#f5f5f5')
WHITE = colors.white

# Observation symbol colors
OBS_COLORS = {
    '○': colors.HexColor('#2e7d32'),   # ○ No Defect -> green
    '×': colors.HexColor('#c62828'),   # × Defect found -> red
    '⊗': colors.HexColor('#e65100'),   # ⊗ Rectified -> orange
    '/': colors.HexColor('#757575'),         # Not Applicable -> gray
}


def _get_styles():
    """Return custom styles for the inspection report."""
    styles = getSampleStyleSheet()

    company_name = ParagraphStyle(
        'CompanyName', parent=styles['Normal'],
        fontSize=16, fontName='Helvetica-Bold',
        alignment=TA_CENTER, textColor=WHITE,
        spaceAfter=2,
    )

    report_title = ParagraphStyle(
        'ReportTitle', parent=styles['Normal'],
        fontSize=12, fontName='Helvetica-Bold',
        alignment=TA_CENTER, textColor=WHITE,
        spaceAfter=0,
    )

    section_header = ParagraphStyle(
        'SectionHeader', parent=styles['Normal'],
        fontSize=11, fontName='Helvetica-Bold',
        textColor=SECTION_TEXT,
        spaceBefore=0, spaceAfter=0,
    )

    cell_normal = ParagraphStyle(
        'CellNormal', parent=styles['Normal'],
        fontSize=9, fontName='Helvetica',
        textColor=colors.HexColor('#212121'),
        leading=12,
    )

    cell_bold = ParagraphStyle(
        'CellBold', parent=styles['Normal'],
        fontSize=9, fontName='Helvetica-Bold',
        textColor=colors.HexColor('#212121'),
        leading=12,
    )

    cell_center = ParagraphStyle(
        'CellCenter', parent=styles['Normal'],
        fontSize=9, fontName='Helvetica',
        textColor=colors.HexColor('#212121'),
        alignment=TA_CENTER, leading=12,
    )

    legend_style = ParagraphStyle(
        'Legend', parent=styles['Normal'],
        fontSize=8, fontName='Helvetica',
        textColor=colors.HexColor('#424242'),
        leading=11,
    )

    footer_style = ParagraphStyle(
        'Footer', parent=styles['Normal'],
        fontSize=9, fontName='Helvetica',
        textColor=colors.HexColor('#212121'),
        leading=12,
    )

    return {
        'company_name': company_name,
        'report_title': report_title,
        'section_header': section_header,
        'cell_normal': cell_normal,
        'cell_bold': cell_bold,
        'cell_center': cell_center,
        'legend': legend_style,
        'footer': footer_style,
    }


def _observation_paragraph(text, styles):
    """Create a paragraph for observation with appropriate color coding."""
    text = str(text).strip()
    color = OBS_COLORS.get(text)
    if color:
        style = ParagraphStyle(
            'ObsColored', parent=styles['cell_center'],
            fontSize=12, textColor=color,
        )
    else:
        # Free-text observation (serial numbers, versions, etc.)
        style = styles['cell_center']
    return Paragraph(text, style)


def _build_header(story, styles, report_data=None):
    """Build the company name and report title header block with Doc No. top-right."""
    rd = report_data or {}
    tmpl = rd.get("report_template") or {}
    company = (rd.get("company") or tmpl.get("company") or "AXIS SOLUTIONS LIMITED").upper()
    title = (rd.get("report_title") or tmpl.get("title") or "SYSTEM INSPECTION REPORT").upper()
    doc_no = rd.get("doc_no") or tmpl.get("doc_no") or ""

    doc_no_style = ParagraphStyle(
        'DocNo', parent=styles['footer'],
        fontSize=8, fontName='Helvetica',
        textColor=WHITE, alignment=TA_RIGHT,
    )

    content_width = PAGE_WIDTH - 2 * MARGIN
    side_w = content_width * 0.25

    # Row 0: empty left | company centre | doc no right
    # Row 1: empty left | title centre   | empty right
    header_data = [
        [
            Paragraph("", styles['company_name']),
            Paragraph(company, styles['company_name']),
            Paragraph(f"Doc No. {doc_no}" if doc_no else "", doc_no_style),
        ],
        [
            Paragraph("", styles['report_title']),
            Paragraph(title, styles['report_title']),
            Paragraph("", doc_no_style),
        ],
    ]
    header_table = Table(header_data, colWidths=[side_w, content_width - 2 * side_w, side_w])
    header_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), HEADER_BG),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('ALIGN', (2, 0), (2, -1), 'RIGHT'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, 0), 14),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 4),
        ('TOPPADDING', (0, 1), (-1, 1), 2),
        ('BOTTOMPADDING', (0, 1), (-1, 1), 12),
        ('RIGHTPADDING', (2, 0), (2, -1), 8),
        ('BOX', (0, 0), (-1, -1), 1.5, BORDER_COLOR),
    ]))
    story.append(header_table)
    story.append(Spacer(1, 12))


def _build_general_details(story, general_details, styles):
    """Build the General Details table."""
    content_width = PAGE_WIDTH - 2 * MARGIN
    label_width = content_width * 0.45
    value_width = content_width * 0.55

    # Section title row
    title_data = [[Paragraph("<b>GENERAL DETAILS</b>", styles['section_header'])]]
    title_table = Table(title_data, colWidths=[content_width])
    title_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), SECTION_BG),
        ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('BOX', (0, 0), (-1, -1), 1, BORDER_COLOR),
    ]))
    story.append(title_table)

    rows = [
        ("Quality Control Engineer", general_details.get("qc_engineer", "")),
        ("Date of Inspection", _fmt_date(general_details.get("date_of_inspection", ""))),
        ("Customer Name", general_details.get("customer_name", "")),
        ("Customer PO / WO No & Date", general_details.get("customer_po_wo", "")),
        ("ASL SO No. & Date", general_details.get("asl_so_no", "")),
        ("Enclosure Serial No.", general_details.get("enclosure_serial_no", "")),
    ]

    table_data = []
    for i, (label, value) in enumerate(rows, start=1):
        table_data.append([
            Paragraph(f"{i}.", styles['cell_bold']),
            Paragraph(label, styles['cell_bold']),
            Paragraph(str(value), styles['cell_normal']),
        ])

    sr_width = 30
    detail_table = Table(table_data, colWidths=[sr_width, label_width - sr_width, value_width])
    detail_table.setStyle(TableStyle([
        ('GRID', (0, 0), (-1, -1), 0.75, BORDER_COLOR),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('BACKGROUND', (0, 0), (1, -1), LIGHT_GRAY_BG),
    ]))
    story.append(detail_table)
    story.append(Spacer(1, 12))


def _build_grid_subsection(story, item, styles):
    """Render a grid row as a standalone full-width subsection table."""
    content_width = PAGE_WIDTH - 2 * MARGIN
    particular = str(item.get("particular", item.get("check_point", "")))
    observation = item.get("observation", [])
    grid_config = item.get("grid_config") or {}
    col_headers = grid_config.get("col_headers") or []
    grid_rows = grid_config.get("rows") or []

    # Subsection title
    sub_title_data = [[Paragraph(f"<b>{particular}</b>", styles['section_header'])]]
    sub_title_table = Table(sub_title_data, colWidths=[content_width])
    sub_title_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), SECTION_BG),
        ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('BOX', (0, 0), (-1, -1), 0.75, BORDER_COLOR),
    ]))
    story.append(sub_title_table)

    # Grid table
    has_row_labels = any((r.get("label") or "").strip() for r in grid_rows)
    header_style = ParagraphStyle('GH', parent=styles['cell_bold'], fontSize=8, alignment=TA_CENTER, textColor=WHITE)
    header_row = ([] if not has_row_labels else [Paragraph("Particulars", header_style)]) + \
                 [Paragraph(h, header_style) for h in col_headers]
    grid_data = [header_row]
    for rIdx, grid_row in enumerate(grid_rows):
        row_vals = observation[rIdx] if rIdx < len(observation) else []
        row_data = [] if not has_row_labels else [Paragraph(grid_row.get("label", ""), styles['cell_normal'])]
        for cIdx in range(len(col_headers)):
            val = row_vals[cIdx] if cIdx < len(row_vals) else ""
            row_data.append(Paragraph(str(val) if val is not None else "", styles['cell_center']))
        grid_data.append(row_data)

    if has_row_labels:
        label_w = content_width * 0.35
        val_w = (content_width - label_w) / max(len(col_headers), 1) if col_headers else (content_width - label_w)
        grid_col_widths = [label_w] + [val_w] * len(col_headers)
    else:
        val_w = content_width / max(len(col_headers), 1) if col_headers else content_width
        grid_col_widths = [val_w] * len(col_headers)

    grid_style = [
        ('BACKGROUND', (0, 0), (-1, 0), HEADER_BG),
        ('TEXTCOLOR', (0, 0), (-1, 0), WHITE),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('GRID', (0, 0), (-1, -1), 0.75, BORDER_COLOR),
        ('ALIGN', (1, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
    ]
    for i in range(1, len(grid_data)):
        if i % 2 == 0:
            grid_style.append(('BACKGROUND', (0, i), (-1, i), LIGHT_GRAY_BG))

    grid_table = Table(grid_data, colWidths=grid_col_widths)
    grid_table.setStyle(TableStyle(grid_style))
    story.append(grid_table)
    story.append(Spacer(1, 8))


def _build_section_table(story, section_label, section_title, items, styles):
    """Build a section (A, B, C, D) with its header and data rows."""
    content_width = PAGE_WIDTH - 2 * MARGIN

    # Column widths: SR.NO | PARTICULARS | OBSERVATION | REMARKS
    sr_col = 40
    remarks_col = 100
    obs_col = 100
    particulars_col = content_width - sr_col - obs_col - remarks_col

    # Section header
    title_text = f"<b>Section {section_label} : {section_title}</b>"
    title_data = [[Paragraph(title_text, styles['section_header'])]]
    title_table = Table(title_data, colWidths=[content_width])
    title_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), SECTION_BG),
        ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('BOX', (0, 0), (-1, -1), 1, BORDER_COLOR),
    ]))
    story.append(title_table)

    # Separate grid rows from regular rows
    regular_items = [it for it in items if it.get("observationType") != "grid"]
    grid_items = [it for it in items if it.get("observationType") == "grid"]

    if regular_items:
        # Column header row
        col_header_style = ParagraphStyle(
            'ColHeader', parent=styles['cell_bold'],
            alignment=TA_CENTER, textColor=WHITE, fontSize=9,
        )
        table_data = [[
            Paragraph("SR. NO.", col_header_style),
            Paragraph("PARTICULARS", col_header_style),
            Paragraph("OBSERVATION", col_header_style),
            Paragraph("REMARKS", col_header_style),
        ]]

        for item in regular_items:
            sr_no = str(item.get("sr_no", item.get("index", "")))
            if sr_no and sr_no.isdigit() and not item.get("sr_no"):
                sr_no = str(int(sr_no) + 1)
            particular = str(item.get("particular", item.get("check_point", "")))
            observation = item.get("observation", "")
            remarks = str(item.get("remarks", ""))
            columns = item.get("columns")
            obs_type = item.get("observationType", "")

            if obs_type == "multi_column" and columns and isinstance(observation, dict):
                parts = []
                for col in columns:
                    val = observation.get(col["key"], col.get("static_value", ""))
                    parts.append(f"{col['label']}: {val}")
                obs_cell = Paragraph("  |  ".join(parts), styles['cell_normal'])
                table_data.append([
                    Paragraph(sr_no, styles['cell_center']),
                    Paragraph(particular, styles['cell_normal']),
                    obs_cell,
                    Paragraph(remarks, styles['cell_normal']),
                ])
            else:
                obs_cell = _observation_paragraph(observation, styles)
                table_data.append([
                    Paragraph(sr_no, styles['cell_center']),
                    Paragraph(particular, styles['cell_normal']),
                    obs_cell,
                    Paragraph(remarks, styles['cell_normal']),
                ])

        data_table = Table(table_data, colWidths=[sr_col, particulars_col, obs_col, remarks_col])

        style_cmds = [
            ('BACKGROUND', (0, 0), (-1, 0), HEADER_BG),
            ('TEXTCOLOR', (0, 0), (-1, 0), WHITE),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('GRID', (0, 0), (-1, -1), 0.75, BORDER_COLOR),
            ('ALIGN', (0, 0), (0, -1), 'CENTER'),
            ('ALIGN', (2, 0), (2, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ('LEFTPADDING', (0, 0), (-1, -1), 6),
            ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ]
        for i in range(1, len(table_data)):
            if i % 2 == 0:
                style_cmds.append(('BACKGROUND', (0, i), (-1, i), LIGHT_GRAY_BG))

        data_table.setStyle(TableStyle(style_cmds))
        story.append(data_table)
        story.append(Spacer(1, 8))

    # Render each grid row as its own standalone subsection table
    for item in grid_items:
        _build_grid_subsection(story, item, styles)

    story.append(Spacer(1, 4))


def _build_legend(story, styles):
    """Build the observation legend line."""
    content_width = PAGE_WIDTH - 2 * MARGIN

    legend_parts = [
        '<b>Legend:</b>  ',
        '<font color="#2e7d32">○</font> : No Defect    ',
        '<font color="#c62828">×</font> : Defect found    ',
        '<font color="#e65100">⊗</font> : The defect is rectified    ',
        '<font color="#757575">/</font> : Not Applicable',
    ]
    legend_text = ''.join(legend_parts)

    legend_data = [[Paragraph(legend_text, styles['legend'])]]
    legend_table = Table(legend_data, colWidths=[content_width])
    legend_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#fafafa')),
        ('BOX', (0, 0), (-1, -1), 0.5, LIGHT_BORDER),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
    ]))
    story.append(legend_table)
    story.append(Spacer(1, 20))


def _build_signature(story, qc_engineer_name, styles):
    """Build the QC Engineer signature block at the bottom."""
    content_width = PAGE_WIDTH - 2 * MARGIN

    sig_line = "_" * 40

    sig_data = [
        [
            Paragraph("", styles['cell_normal']),
            Paragraph("", styles['cell_normal']),
        ],
        [
            Paragraph("", styles['cell_normal']),
            Paragraph(sig_line, ParagraphStyle(
                'SigLine', parent=styles['footer'],
                alignment=TA_CENTER,
            )),
        ],
        [
            Paragraph("", styles['cell_normal']),
            Paragraph("<b>QC Engineer</b>", ParagraphStyle(
                'SigLabel', parent=styles['footer'],
                alignment=TA_CENTER, fontName='Helvetica-Bold',
            )),
        ],
        [
            Paragraph("", styles['cell_normal']),
            Paragraph(qc_engineer_name, ParagraphStyle(
                'SigName', parent=styles['footer'],
                alignment=TA_CENTER,
            )),
        ],
    ]

    half_width = content_width / 2
    sig_table = Table(sig_data, colWidths=[half_width, half_width])
    sig_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'BOTTOM'),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
    ]))
    story.append(Spacer(1, 30))
    story.append(sig_table)


def _build_footer_line(story, styles):
    """Build the bottom footer line."""
    story.append(Spacer(1, 10))
    story.append(HRFlowable(width="100%", thickness=1, color=LIGHT_BORDER))
    story.append(Spacer(1, 4))
    footer_text = ParagraphStyle(
        'FooterText', parent=styles['legend'],
        alignment=TA_CENTER, fontSize=7,
        textColor=colors.HexColor('#9e9e9e'),
    )
    story.append(Paragraph(
        "Axis Solutions Limited — Quality Control Department — "
        "This is a system-generated inspection report.",
        footer_text,
    ))


def build_custom_qc_report(report_data: dict) -> bytes:
    """Generate a Custom QC Report PDF matching the Axis inspection report template.

    Args:
        report_data: Dictionary containing general_details and either:
            - mechanical/electrical/technical/packing section data (legacy), or
            - sections dict + report_template (template-driven).

    Returns:
        The PDF as bytes.
    """
    pdf_title = report_data.get("report_title", "Water Analyser System Inspection Report")
    company = report_data.get("company", "Axis Solutions Limited")

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN,
        bottomMargin=MARGIN,
        title=pdf_title,
        author=company,
    )

    styles = _get_styles()
    story = []

    # Header
    _build_header(story, styles, report_data)

    # General Details
    general_details = report_data.get("general_details", {})
    _build_general_details(story, general_details, styles)

    # Check for template-driven sections
    template = report_data.get("report_template")
    sections = report_data.get("sections")

    if template and sections:
        # Template-driven: iterate over template section definitions
        section_labels = [chr(ord('A') + i) for i in range(26)]
        for s_idx, section_def in enumerate(template.get("sections", [])):
            section_key = section_def["key"]
            section_title = (section_def.get("title") or section_key).upper()
            section_items = sections.get(section_key, [])
            label = section_labels[s_idx] if s_idx < 26 else str(s_idx + 1)
            _build_section_table(story, label, section_title, section_items, styles)
    else:
        # Legacy: hardcoded four sections
        mechanical = report_data.get("mechanical", [])
        _build_section_table(story, "A", "MECHANICAL DETAILS & TEST", mechanical, styles)

        electrical = report_data.get("electrical", [])
        _build_section_table(story, "B", "ELECTRICAL DETAILS & TEST", electrical, styles)

        technical = report_data.get("technical", [])
        _build_section_table(story, "C", "TECHNICAL REQUIREMENTS", technical, styles)

        packing = report_data.get("packing", [])
        _build_section_table(story, "D", "PACKING STAGE CHECKPOINTS", packing, styles)

    # Legend
    _build_legend(story, styles)

    # QC Engineer signature
    qc_name = general_details.get("qc_engineer", "")
    _build_signature(story, qc_name, styles)

    # Footer line
    _build_footer_line(story, styles)

    # Build PDF
    doc.build(story)
    pdf_bytes = buffer.getvalue()
    buffer.close()
    return pdf_bytes
