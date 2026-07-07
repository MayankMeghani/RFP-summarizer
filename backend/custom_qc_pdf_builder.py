"""
Custom QC PDF Report Builder for Axis Solutions Water Analyser System Inspection Report.
Generates a structured inspection report PDF matching the formal Axis template.
Theme updated to match Sample_Test_Report_-_NGC1.pdf visual style:
  - White background header with Axis logo (top-left) and Doc No (top-right)
  - Report title in large bold black text below the logo bar
  - Section headers in teal/blue color (#1565C0 style), left-aligned, no background box
  - Clean table borders, alternating light-gray rows
  - Footer: website left | report ref center | page right
"""
import logging
import os
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import inch, mm
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, HRFlowable,
    Image,
)

logger = logging.getLogger(__name__)

# ── Logo path (alongside this file, or override via env) ──────────────────────
_STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
LOGO_PATH = os.environ.get(
    "AXIS_LOGO_PATH",
    os.path.join(_STATIC_DIR, "Axis_Logo.png"),
)

# ── Watermark path — same logo, drawn faintly centred on every page ───────────
# Set AXIS_WATERMARK_PATH env var or pass watermark_path= to build_custom_qc_report()
WATERMARK_PATH = os.environ.get(
    "AXIS_WATERMARK_PATH",
    os.path.join(_STATIC_DIR, "Axis_Logo.png"),
)

# Watermark opacity (0.0 = invisible, 1.0 = fully opaque). 0.08 gives a subtle ghost.
WATERMARK_OPACITY = float(os.environ.get("AXIS_WATERMARK_OPACITY", "0.08"))

def _fmt_date(raw: str) -> str:
    """Convert YYYY-MM-DD (HTML date input) or any ISO date to DD-MM-YYYY."""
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


# ── Page dimensions ────────────────────────────────────────────────────────────
PAGE_WIDTH, PAGE_HEIGHT = A4
MARGIN = 40
# SimpleDocTemplate wraps content in a Frame with leftPadding=rightPadding=6 (default).
# Content (Paragraphs and Tables) must use this inner width so everything aligns.
_FRAME_PAD   = 6
CONTENT_WIDTH = PAGE_WIDTH - 2 * MARGIN - 2 * _FRAME_PAD

# ── Color palette  (matches sample report) ────────────────────────────────────
# Header bar: white background, thin bottom rule
HEADER_RULE_COLOR  = colors.HexColor('#cccccc')

# Section headers: teal-blue text, no filled background
SECTION_HEADER_COLOR = colors.HexColor('#1565C0')   # same blue used in sample headings

# Table header row (SR.NO / PARTICULARS / OBSERVATION / REMARKS)
TABLE_HEADER_BG    = colors.HexColor('#37474F')     # dark slate — matches sample col-headers
TABLE_HEADER_TEXT  = colors.white

# Alternating row bg
# ALT_ROW_BG         = colors.HexColor('#F5F5F5')

# Grid / border
BORDER_COLOR       = colors.HexColor('#BDBDBD')
LIGHT_BORDER       = colors.HexColor('#E0E0E0')

# Misc
WHITE              = colors.white
BLACK              = colors.HexColor('#212121')

# Observation symbol colors
OBS_COLORS = {
    '○': colors.HexColor('#2e7d32'),   # No Defect  → green
    '×': colors.HexColor('#c62828'),   # Defect     → red
    '⊗': colors.HexColor('#e65100'),   # Rectified  → orange
    '/': colors.HexColor('#757575'),   # N/A        → gray
}


def _get_styles():
    styles = getSampleStyleSheet()

    doc_no_style = ParagraphStyle(
        'DocNo', parent=styles['Normal'],
        fontSize=8, fontName='Helvetica',
        textColor=colors.HexColor('#555555'),
        alignment=TA_RIGHT,
    )

    report_title = ParagraphStyle(
        'ReportTitle', parent=styles['Normal'],
        fontSize=14, fontName='Helvetica-Bold',
        textColor=BLACK,
        alignment=TA_LEFT,
        spaceBefore=4, spaceAfter=0,
        leftIndent=0,
    )

    section_header = ParagraphStyle(
        'SectionHeader', parent=styles['Normal'],
        fontSize=11, fontName='Helvetica-Bold',
        textColor=SECTION_HEADER_COLOR,
        spaceBefore=0, spaceAfter=0,
    )

    cell_normal = ParagraphStyle(
        'CellNormal', parent=styles['Normal'],
        fontSize=9, fontName='Helvetica',
        textColor=BLACK, leading=12,
    )

    cell_bold = ParagraphStyle(
        'CellBold', parent=styles['Normal'],
        fontSize=9, fontName='Helvetica-Bold',
        textColor=BLACK, leading=12,
    )

    cell_center = ParagraphStyle(
        'CellCenter', parent=styles['Normal'],
        fontSize=9, fontName='Helvetica',
        textColor=BLACK, alignment=TA_CENTER, leading=12,
    )

    legend_style = ParagraphStyle(
        'Legend', parent=styles['Normal'],
        fontSize=8, fontName='Helvetica',
        textColor=colors.HexColor('#424242'), leading=11,
    )

    footer_style = ParagraphStyle(
        'Footer', parent=styles['Normal'],
        fontSize=8, fontName='Helvetica',
        textColor=colors.HexColor('#555555'), leading=11,
    )

    return {
        'doc_no': doc_no_style,
        'report_title': report_title,
        'section_header': section_header,
        'cell_normal': cell_normal,
        'cell_bold': cell_bold,
        'cell_center': cell_center,
        'legend': legend_style,
        'footer': footer_style,
    }


def _observation_paragraph(text, styles):
    text = str(text).strip()
    color = OBS_COLORS.get(text)
    if color:
        style = ParagraphStyle(
            'ObsColored', parent=styles['cell_center'],
            fontSize=12, textColor=color,
        )
    else:
        style = styles['cell_center']
    return Paragraph(text, style)


def _build_header(story, styles, report_data=None):
    """
    White header block:
      Row 0: [Logo image]  |  [empty]  |  [Doc No. top-right]
      Row 1: [Report title spanning full width, below rule]
    """
    rd = report_data or {}
    tmpl = rd.get("report_template") or {}
    title = (rd.get("report_title") or tmpl.get("title") or
             "Water Analyser System Inspection Report")
    doc_no = rd.get("doc_no") or tmpl.get("doc_no") or ""

    content_width = CONTENT_WIDTH

    # ── Logo ──────────────────────────────────────────────────────────────────
    logo_cell: object
    _LOGO_H = 42  # desired rendered height (pt)
    _rendered_logo_w = 110  # default column reservation (overridden when image loads)
    if os.path.exists(LOGO_PATH):
        from reportlab.lib.utils import ImageReader as _IR
        _ir = _IR(LOGO_PATH)
        _iw, _ih = _ir.getSize()
        _rendered_logo_w = int(_LOGO_H * _iw / _ih)  # preserve aspect ratio
        logo = Image(LOGO_PATH, width=_rendered_logo_w, height=_LOGO_H)
        logo_cell = logo
    else:
        # Fallback plain text if logo file missing
        logo_cell = Paragraph(
            "<b>AXIS</b>",
            ParagraphStyle('LogoFallback', parent=styles['report_title'],
                           fontSize=18, textColor=colors.HexColor('#E65100')),
        )

    doc_no_para = Paragraph(
        f"Doc No. {doc_no}" if doc_no else "",
        styles['doc_no'],
    )

    # Top bar: logo | spacer | doc no
    logo_col_w  = _rendered_logo_w + 18  # logo + small breathing room
    doc_no_col_w = 160
    mid_col_w = content_width - logo_col_w - doc_no_col_w

    top_bar = Table(
        [[logo_cell, Paragraph("", styles['cell_normal']), doc_no_para]],
        colWidths=[logo_col_w, mid_col_w, doc_no_col_w],
    )
    top_bar.setStyle(TableStyle([
        ('VALIGN',  (0, 0), (-1, -1), 'MIDDLE'),
        ('ALIGN',   (2, 0), (2, 0),   'RIGHT'),
        ('TOPPADDING',    (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ('LEFTPADDING',   (0, 0), (-1, -1), 4),
        ('LEFTPADDING',   (0, 0), (0,  -1), 0),   # logo cell: flush with table borders below
        ('RIGHTPADDING',  (0, 0), (-1, -1), 4),
    ]))
    story.append(top_bar)

    # Thin horizontal rule under logo bar
    story.append(HRFlowable(
        width="100%", thickness=1,
        color=HEADER_RULE_COLOR, spaceAfter=6,
    ))

    # Report title (large, bold, left-aligned, black)
    story.append(Paragraph(title, styles['report_title']))
    story.append(Spacer(1, 10))

    # Second rule under title
    story.append(HRFlowable(
        width="100%", thickness=0.5,
        color=HEADER_RULE_COLOR, spaceAfter=10,
    ))


def _build_general_details(story, general_details, styles):
    content_width = CONTENT_WIDTH

    # Section label — teal text, no box fill
    story.append(Paragraph("<b>General Detail</b>", styles['section_header']))
    story.append(Spacer(1, 4))

    rows = [
        ("Quality Control Engineer", general_details.get("qc_engineer", "")),
        ("Date of Inspection",       _fmt_date(general_details.get("date_of_inspection", ""))),
        ("Customer Name",            general_details.get("customer_name", "")),
        ("Customer PO / WO No & Date", general_details.get("customer_po_wo", "")),
        ("ASL SO No. & Date",        general_details.get("asl_so_no", "")),
        ("Enclosure Serial No.",     general_details.get("enclosure_serial_no", "")),
    ]

    label_w = content_width * 0.42
    value_w = content_width - label_w

    table_data = []
    for label, value in rows:
        table_data.append([
            Paragraph(label, styles['cell_bold']),
            Paragraph(str(value), styles['cell_normal']),
        ])

    t = Table(table_data, colWidths=[label_w, value_w])
    style_cmds = [
        ('GRID',         (0, 0), (-1, -1), 0.5,  BORDER_COLOR),
        ('VALIGN',       (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING',   (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING',(0, 0), (-1, -1), 6),
        ('LEFTPADDING',  (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
    ]
    # for i in range(0, len(table_data), 2):
    #     style_cmds.append(('BACKGROUND', (0, i), (-1, i), ALT_ROW_BG))
    t.setStyle(TableStyle(style_cmds))
    story.append(t)
    story.append(Spacer(1, 14))


def _build_grid_subsection(story, item, styles):
    content_width = CONTENT_WIDTH
    particular  = str(item.get("particular", item.get("check_point", "")))
    observation = item.get("observation", [])
    grid_config = item.get("grid_config") or {}
    col_headers = grid_config.get("col_headers") or []
    grid_rows   = grid_config.get("rows") or []

    is_empty_grid = True

    for row in observation:
        for cell in row:
            if str(cell).strip():
                is_empty_grid = False
                break
        if not is_empty_grid:
            break

    # Sub-title in teal
    story.append(Paragraph(f"<b>{particular}</b>", styles['section_header']))
    story.append(Spacer(1, 4))

    has_row_labels = any((r.get("label") or "").strip() for r in grid_rows)
    hdr_style = ParagraphStyle(
        'GH', parent=styles['cell_bold'],
        fontSize=8, alignment=TA_CENTER, textColor=WHITE,
    )
    header_row = ([] if not has_row_labels else [Paragraph("Particulars", hdr_style)]) + \
                 [Paragraph(h, hdr_style) for h in col_headers]
    grid_data = [header_row]
    for rIdx, grid_row in enumerate(grid_rows):
        row_vals = observation[rIdx] if rIdx < len(observation) else []
        row_data = [] if not has_row_labels else [Paragraph(grid_row.get("label", ""), styles['cell_normal'])]
        for cIdx in range(len(col_headers)):
            val = row_vals[cIdx] if cIdx < len(row_vals) else ""
            row_data.append(Paragraph(str(val) if val is not None else "", styles['cell_center']))
        grid_data.append(row_data)

    if has_row_labels:
        total_cols = len(col_headers) + 1
        col_widths = [content_width / total_cols] * total_cols
    else:
        val_w  = content_width / max(len(col_headers), 1)
        col_widths = [val_w] * len(col_headers)

    grid_style = [
        ('BACKGROUND', (0, 0), (-1, 0), TABLE_HEADER_BG),
        ('TEXTCOLOR',  (0, 0), (-1, 0), WHITE),
        ('GRID',       (0, 0), (-1, -1), 0.5,  BORDER_COLOR),
        ('ALIGN',      (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN',     (0, 0), (-1, -1), 'MIDDLE'),
        ('FONTSIZE',   (0, 0), (-1, -1), 8),
        ('TOPPADDING',    (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING',   (0, 0), (-1, -1), 5),
        ('RIGHTPADDING',  (0, 0), (-1, -1), 5),
    ]
    # for i in range(2, len(grid_data), 2):
    #     grid_style.append(('BACKGROUND', (0, i), (-1, i), ALT_ROW_BG))

    if is_empty_grid:
        row_heights = [24] + [22] * (len(grid_data) - 1)
    else:
        row_heights = None

    gt = Table(
        grid_data,
        colWidths=col_widths,
        rowHeights=row_heights  
    )
    gt.setStyle(TableStyle(grid_style))
    story.append(gt)
    story.append(Spacer(1, 10))


def _build_section_table(story, section_label, section_title, items, styles, show_required_value_column=False):
    content_width = CONTENT_WIDTH

    sr_col       = 40
    remarks_col  = 100
    obs_col      = 100
    parts_col    = content_width - sr_col - obs_col - remarks_col

    # Section header — teal text, no box fill (matching sample)
    story.append(Paragraph(
        f"<b>{section_title}</b>",
        styles['section_header'],
    ))
    story.append(Spacer(1, 4))

    regular_items = [it for it in items if it.get("observationType") != "grid"]
    grid_items    = [it for it in items if it.get("observationType") == "grid"]

    if regular_items:
        col_hdr_style = ParagraphStyle(
            'ColHdr', parent=styles['cell_bold'],
            alignment=TA_CENTER, textColor=WHITE, fontSize=9,
        )
        if show_required_value_column:
            req_val_col   = 90
            eff_parts_col = parts_col - req_val_col
        else:
            req_val_col   = 0
            eff_parts_col = parts_col

        hdr_row = [Paragraph("SR. NO.", col_hdr_style), Paragraph("PARTICULARS", col_hdr_style)]
        if show_required_value_column:
            hdr_row.append(Paragraph("REQUIRED VALUE", col_hdr_style))
        hdr_row += [Paragraph("OBSERVATION", col_hdr_style), Paragraph("REMARKS", col_hdr_style)]
        table_data = [hdr_row]

        for item in regular_items:
            sr_no       = str(item.get("sr_no", item.get("index", "")))
            particular  = str(item.get("particular", item.get("check_point", "")))
            observation = item.get("observation", "")
            remarks     = str(item.get("remarks", ""))
            req_val     = str(item.get("required_value", "") or "")
            columns     = item.get("columns")
            obs_type    = item.get("observationType", "")

            if obs_type == "multi_column" and columns and isinstance(observation, dict):
                parts = []
                for col in columns:
                    val = observation.get(col["key"], col.get("static_value", ""))
                    parts.append(f"{col['label']}: {val}")
                obs_cell = Paragraph("  |  ".join(parts), styles['cell_normal'])
                row = [Paragraph(sr_no, styles['cell_center']), Paragraph(particular, styles['cell_normal'])]
                if show_required_value_column:
                    row.append(Paragraph(req_val, styles['cell_center']))
                row += [obs_cell, Paragraph(remarks, styles['cell_normal'])]
                table_data.append(row)
            else:
                row = [Paragraph(sr_no, styles['cell_center']), Paragraph(particular, styles['cell_normal'])]
                if show_required_value_column:
                    row.append(Paragraph(req_val, styles['cell_center']))
                row += [_observation_paragraph(observation, styles), Paragraph(remarks, styles['cell_normal'])]
                table_data.append(row)

        col_widths = [sr_col, eff_parts_col] + ([req_val_col] if show_required_value_column else []) + [obs_col, remarks_col]
        dt = Table(table_data, colWidths=col_widths)
        obs_col_idx = 3 if show_required_value_column else 2
        style_cmds = [
            ('BACKGROUND', (0, 0), (-1, 0), TABLE_HEADER_BG),
            ('TEXTCOLOR',  (0, 0), (-1, 0), WHITE),
            ('GRID',       (0, 0), (-1, -1), 0.5,  BORDER_COLOR),
            ('ALIGN',      (0, 0), (0, -1), 'CENTER'),
            ('ALIGN',      (obs_col_idx, 0), (obs_col_idx, -1), 'CENTER'),
            ('VALIGN',     (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING',    (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ('LEFTPADDING',   (0, 0), (-1, -1), 6),
            ('RIGHTPADDING',  (0, 0), (-1, -1), 6),
        ]
        if show_required_value_column:
            style_cmds.append(('ALIGN', (2, 0), (2, -1), 'CENTER'))
        # for i in range(2, len(table_data), 2):
        #     style_cmds.append(('BACKGROUND', (0, i), (-1, i), ALT_ROW_BG))
        dt.setStyle(TableStyle(style_cmds))
        story.append(dt)
        story.append(Spacer(1, 10))

    for item in grid_items:
        _build_grid_subsection(story, item, styles)

    story.append(Spacer(1, 4))


def _build_legend(story, styles):
    content_width = CONTENT_WIDTH
    legend_text = (
        '<b>Legend:</b>  '
        '<font color="#2e7d32">○</font> : No Defect    '
        '<font color="#c62828">×</font> : Defect found    '
        '<font color="#e65100">⊗</font> : The defect is rectified    '
        '<font color="#757575">/</font> : Not Applicable'
    )
    legend_data = [[Paragraph(legend_text, styles['legend'])]]
    lt = Table(legend_data, colWidths=[content_width])
    lt.setStyle(TableStyle([
        ('BACKGROUND',    (0, 0), (-1, -1), colors.HexColor('#FAFAFA')),
        ('BOX',           (0, 0), (-1, -1), 0.5, LIGHT_BORDER),
        ('TOPPADDING',    (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('LEFTPADDING',   (0, 0), (-1, -1), 8),
        ('RIGHTPADDING',  (0, 0), (-1, -1), 8),
    ]))
    story.append(lt)
    story.append(Spacer(1, 20))


def _build_signature(story, qc_engineer_name, styles):
    content_width = CONTENT_WIDTH
    sig_line = "_" * 38
    center_sig = ParagraphStyle(
        'SigCenter', parent=styles['footer'], alignment=TA_CENTER,
    )
    bold_center = ParagraphStyle(
        'SigBold', parent=styles['footer'],
        alignment=TA_CENTER, fontName='Helvetica-Bold',
    )

    sig_data = [
        ["", ""],
        ["", Paragraph(sig_line, center_sig)],
        ["", Paragraph("<b>QC Engineer</b>", bold_center)],
        ["", Paragraph(qc_engineer_name, center_sig)],
    ]
    half = content_width / 2
    st = Table(sig_data, colWidths=[half, half])
    st.setStyle(TableStyle([
        ('VALIGN',        (0, 0), (-1, -1), 'BOTTOM'),
        ('TOPPADDING',    (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
    ]))
    story.append(Spacer(1, 30))
    story.append(st)


def _build_footer(story, report_data, styles, doc):
    """
    Page footer matching sample:  www.axisindia.in  |  ref  |  Page N of M
    Implemented via SimpleDocTemplate onFirstPage / onLaterPages callbacks.
    (This function adds the in-story footer separator only; page numbers are
    handled by the canvas callback registered in build_custom_qc_report.)
    """
    story.append(Spacer(1, 10))
    story.append(HRFlowable(width="100%", thickness=0.5, color=LIGHT_BORDER, spaceAfter=4))
    footer_center = ParagraphStyle(
        'FooterCenter', parent=styles['footer'],
        alignment=TA_CENTER, fontSize=7,
        textColor=colors.HexColor('#9e9e9e'),
    )
    story.append(Paragraph(
        "Axis Solutions Limited — Quality Control Department — "
        "This is a system-generated inspection report.",
        footer_center,
    ))


# ── Canvas callback: watermark + running footer on every page ─────────────────

def _make_page_footer(website, ref_text, watermark_path=None, watermark_opacity=0.08,
                      serial_number=None, model_name=None):
    """
    Return an onPage callback that:
      1. Draws the Axis logo as a large faint centred background watermark.
      2. Draws the 3-column footer: website | {serial}/{model}/{page} | Page N.
    """
    from reportlab.lib.utils import ImageReader

    _wm_img = None
    _wm_w = 1
    _wm_h = 1
    wm_path = watermark_path or WATERMARK_PATH
    if wm_path and os.path.exists(wm_path):
        try:
            _wm_img = ImageReader(wm_path)
            _wm_w, _wm_h = _wm_img.getSize()
        except Exception:
            _wm_img = None

    def _draw(canvas, doc):
        canvas.saveState()
        w, h = A4

        # ── 1. Background watermark (centred, very faint) ────────────────────
        if _wm_img is not None:
            wm_draw_w = w * 0.55
            wm_draw_h = wm_draw_w * (_wm_h / _wm_w)
            wm_x = (w - wm_draw_w) / 2
            wm_y = (h - wm_draw_h) / 2
            canvas.setFillAlpha(watermark_opacity)
            canvas.drawImage(
                _wm_img,
                wm_x, wm_y,
                width=wm_draw_w, height=wm_draw_h,
                mask='auto',
                preserveAspectRatio=True,
            )
            canvas.setFillAlpha(1.0)

        # ── 2. Footer bar ─────────────────────────────────────────────────────
        y = MARGIN * 0.55
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor('#555555'))
        canvas.drawString(MARGIN, y, website)
        if serial_number or model_name:
            center = f"{serial_number or ''}/{model_name or ''}/{doc.page}"
        else:
            center = ref_text
        canvas.drawCentredString(w / 2, y, center)
        canvas.drawRightString(w - MARGIN, y, f"Page {doc.page}")
        canvas.setStrokeColor(colors.HexColor('#cccccc'))
        canvas.setLineWidth(0.4)
        canvas.line(MARGIN, y + 10, w - MARGIN, y + 10)

        canvas.restoreState()

    return _draw


# ── Public API ─────────────────────────────────────────────────────────────────

def build_custom_qc_report(
    report_data: dict,
    logo_path: str | None = None,
    watermark_path: str | None = None,
    watermark_opacity: float | None = None,
    serial_number: str | None = None,
    model_name: str | None = None,
) -> bytes:
    """Generate a QC Report PDF matching the Axis NGC1 sample report theme.

    Args:
        report_data:       dict with general_details, sections / legacy section keys.
        logo_path:         override path for the Axis logo PNG shown in the header.
        watermark_path:    override path for the PNG used as a background watermark.
                           Defaults to WATERMARK_PATH (same logo). Set to "" to disable.
        watermark_opacity: float 0.0-1.0 for watermark transparency (default 0.08).

    Returns:
        PDF bytes.
    """
    global LOGO_PATH, WATERMARK_PATH, WATERMARK_OPACITY
    if logo_path:
        LOGO_PATH = logo_path
    if watermark_path is not None:
        WATERMARK_PATH = watermark_path
    if watermark_opacity is not None:
        WATERMARK_OPACITY = watermark_opacity

    pdf_title = report_data.get("report_title", "Water Analyser System Inspection Report")
    company   = report_data.get("company", "Axis Solutions Limited")

    # Footer reference text (mirrors sample: [SO NO]/NGC1/[REPORT INDEX])
    tmpl    = report_data.get("report_template") or {}
    doc_no  = report_data.get("doc_no") or tmpl.get("doc_no") or ""
    so_ref  = report_data.get("general_details", {}).get("asl_so_no", "")
    ref_text = so_ref if so_ref else doc_no

    website = report_data.get("website", "www.axisindia.in")

    buffer = BytesIO()
    on_page = _make_page_footer(website, ref_text, WATERMARK_PATH, WATERMARK_OPACITY,
                                serial_number=serial_number, model_name=model_name)

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGIN, rightMargin=MARGIN,
        topMargin=MARGIN,  bottomMargin=int(MARGIN * 1.6),
        title=pdf_title,
        author=company,
    )

    styles = _get_styles()
    story  = []

    _build_header(story, styles, report_data)

    general_details = report_data.get("general_details", {})
    _build_general_details(story, general_details, styles)

    template = report_data.get("report_template")
    sections = report_data.get("sections")

    if template and sections:
        section_labels = [chr(ord('A') + i) for i in range(26)]
        for s_idx, section_def in enumerate(template.get("sections", [])):
            section_key   = section_def["key"]
            section_title = (section_def.get("title") or section_key).upper()
            section_items = sections.get(section_key, [])
            label = section_labels[s_idx] if s_idx < 26 else str(s_idx + 1)
            show_req_val = bool(section_def.get("show_required_value_column", False))
            _build_section_table(story, label, section_title, section_items, styles, show_req_val)
    else:
        _build_section_table(story, "A", "MECHANICAL DETAILS & TEST",  report_data.get("mechanical", []),  styles)
        _build_section_table(story, "B", "ELECTRICAL DETAILS & TEST",  report_data.get("electrical", []),  styles)
        _build_section_table(story, "C", "TECHNICAL REQUIREMENTS",     report_data.get("technical",  []),  styles)
        _build_section_table(story, "D", "PACKING STAGE CHECKPOINTS",  report_data.get("packing",    []),  styles)

    _build_legend(story, styles)

    qc_name = general_details.get("qc_engineer", "")
    _build_signature(story, qc_name, styles)
    _build_footer(story, report_data, styles, doc)

    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    pdf_bytes = buffer.getvalue()
    buffer.close()
    return pdf_bytes