"""
AxisIndia VerifyPro - Technical Documentation Generator
Creates PDF with proper visual diagrams using ReportLab Drawing
"""

from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch, cm, mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, HRFlowable, KeepTogether
from reportlab.platypus import Image as RLImage
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_JUSTIFY
from reportlab.graphics.shapes import Drawing, Rect, String, Line, Polygon, Circle, Ellipse
from reportlab.graphics.charts.legends import Legend
from reportlab.graphics import renderPDF
from io import BytesIO
import requests
from datetime import datetime

# Colors
ORANGE = colors.HexColor('#f97316')
BLUE = colors.HexColor('#3b82f6')
GREEN = colors.HexColor('#22c55e')
PURPLE = colors.HexColor('#8b5cf6')
SLATE = colors.HexColor('#1e293b')
LIGHT_SLATE = colors.HexColor('#64748b')
LIGHT_BG = colors.HexColor('#f8fafc')
BORDER = colors.HexColor('#e2e8f0')

def draw_box(d, x, y, w, h, text, fill_color=LIGHT_BG, text_color=SLATE, stroke_color=BORDER, font_size=8):
    """Draw a rounded box with text"""
    d.add(Rect(x, y, w, h, fillColor=fill_color, strokeColor=stroke_color, strokeWidth=1, rx=5, ry=5))
    # Center text
    lines = text.split('\n')
    line_height = font_size + 2
    total_height = len(lines) * line_height
    start_y = y + h/2 + total_height/2 - line_height/2
    for i, line in enumerate(lines):
        d.add(String(x + w/2, start_y - i*line_height, line, fontSize=font_size, fillColor=text_color, textAnchor='middle'))

def draw_arrow(d, x1, y1, x2, y2, color=LIGHT_SLATE):
    """Draw an arrow from (x1,y1) to (x2,y2)"""
    d.add(Line(x1, y1, x2, y2, strokeColor=color, strokeWidth=1.5))
    # Arrow head
    import math
    angle = math.atan2(y2-y1, x2-x1)
    arrow_size = 6
    d.add(Polygon([
        x2, y2,
        x2 - arrow_size * math.cos(angle - math.pi/6), y2 - arrow_size * math.sin(angle - math.pi/6),
        x2 - arrow_size * math.cos(angle + math.pi/6), y2 - arrow_size * math.sin(angle + math.pi/6)
    ], fillColor=color, strokeColor=color))

def create_system_architecture_diagram():
    """Create the high-level system architecture diagram"""
    d = Drawing(500, 380)
    
    # Title
    d.add(String(250, 365, "System Architecture", fontSize=14, fillColor=SLATE, textAnchor='middle', fontName='Helvetica-Bold'))
    
    # Client Layer
    d.add(Rect(20, 290, 460, 60, fillColor=colors.HexColor('#dbeafe'), strokeColor=BLUE, strokeWidth=2, rx=8))
    d.add(String(250, 335, "CLIENT LAYER", fontSize=10, fillColor=BLUE, textAnchor='middle', fontName='Helvetica-Bold'))
    
    draw_box(d, 40, 300, 80, 35, "Browser\n(React)", colors.white, SLATE, BLUE, 8)
    draw_box(d, 140, 300, 80, 35, "Mobile\nBrowser", colors.white, SLATE, BLUE, 8)
    draw_box(d, 240, 300, 80, 35, "Tablet\nBrowser", colors.white, SLATE, BLUE, 8)
    
    # Arrow down
    draw_arrow(d, 250, 290, 250, 265, LIGHT_SLATE)
    d.add(String(270, 275, "HTTPS", fontSize=7, fillColor=LIGHT_SLATE))
    
    # API Gateway
    d.add(Rect(20, 230, 460, 30, fillColor=colors.HexColor('#fef3c7'), strokeColor=ORANGE, strokeWidth=2, rx=5))
    d.add(String(250, 242, "API GATEWAY / INGRESS (Kubernetes)", fontSize=9, fillColor=ORANGE, textAnchor='middle', fontName='Helvetica-Bold'))
    
    # Arrow down
    draw_arrow(d, 250, 230, 250, 205, LIGHT_SLATE)
    
    # Application Layer
    d.add(Rect(20, 100, 460, 100, fillColor=colors.HexColor('#dcfce7'), strokeColor=GREEN, strokeWidth=2, rx=8))
    d.add(String(250, 185, "APPLICATION LAYER - FastAPI Backend", fontSize=10, fillColor=GREEN, textAnchor='middle', fontName='Helvetica-Bold'))
    
    # Modules row 1
    draw_box(d, 35, 145, 65, 30, "Auth\nModule", colors.white, SLATE, GREEN, 7)
    draw_box(d, 110, 145, 65, 30, "Products\nModule", colors.white, SLATE, GREEN, 7)
    draw_box(d, 185, 145, 65, 30, "Steps\nModule", colors.white, SLATE, GREEN, 7)
    draw_box(d, 260, 145, 65, 30, "Tests\nModule", colors.white, SLATE, GREEN, 7)
    draw_box(d, 335, 145, 65, 30, "Reports\nModule", colors.white, SLATE, GREEN, 7)
    draw_box(d, 410, 145, 55, 30, "AI\nModule", colors.white, SLATE, GREEN, 7)
    
    # Modules row 2
    draw_box(d, 80, 108, 70, 28, "NOC\nModule", colors.white, SLATE, GREEN, 7)
    draw_box(d, 170, 108, 70, 28, "Users\nModule", colors.white, SLATE, GREEN, 7)
    draw_box(d, 260, 108, 90, 28, "Finetuning\nModule", colors.white, SLATE, GREEN, 7)
    draw_box(d, 370, 108, 70, 28, "Phases\nModule", colors.white, SLATE, GREEN, 7)
    
    # Arrows to data layer
    draw_arrow(d, 120, 100, 120, 75, LIGHT_SLATE)
    draw_arrow(d, 250, 100, 250, 75, LIGHT_SLATE)
    draw_arrow(d, 380, 100, 380, 75, LIGHT_SLATE)
    
    # Data Layer
    d.add(Rect(20, 15, 140, 55, fillColor=colors.HexColor('#e0e7ff'), strokeColor=PURPLE, strokeWidth=2, rx=8))
    d.add(String(90, 55, "MongoDB", fontSize=10, fillColor=PURPLE, textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(String(90, 40, "Database", fontSize=8, fillColor=LIGHT_SLATE, textAnchor='middle'))
    d.add(String(90, 25, ":27017", fontSize=7, fillColor=LIGHT_SLATE, textAnchor='middle'))
    
    d.add(Rect(180, 15, 140, 55, fillColor=colors.HexColor('#fce7f3'), strokeColor=colors.HexColor('#ec4899'), strokeWidth=2, rx=8))
    d.add(String(250, 55, "Gemini Vision", fontSize=10, fillColor=colors.HexColor('#ec4899'), textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(String(250, 40, "AI/CV API", fontSize=8, fillColor=LIGHT_SLATE, textAnchor='middle'))
    d.add(String(250, 25, "2.5 Flash", fontSize=7, fillColor=LIGHT_SLATE, textAnchor='middle'))
    
    d.add(Rect(340, 15, 140, 55, fillColor=colors.HexColor('#f0fdf4'), strokeColor=GREEN, strokeWidth=2, rx=8))
    d.add(String(410, 55, "File Storage", fontSize=10, fillColor=GREEN, textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(String(410, 40, "Images/PDFs", fontSize=8, fillColor=LIGHT_SLATE, textAnchor='middle'))
    d.add(String(410, 25, "Base64/Static", fontSize=7, fillColor=LIGHT_SLATE, textAnchor='middle'))
    
    return d

def create_data_flow_diagram():
    """Create verification test data flow diagram"""
    d = Drawing(500, 300)
    
    d.add(String(250, 285, "Verification Test Data Flow", fontSize=14, fillColor=SLATE, textAnchor='middle', fontName='Helvetica-Bold'))
    
    # Flow boxes
    steps = [
        (30, 220, "1. Start\nTest", BLUE),
        (120, 220, "2. Select\nProduct", BLUE),
        (210, 220, "3. Capture\nImage", GREEN),
        (300, 220, "4. AI\nAnalysis", PURPLE),
        (390, 220, "5. Record\nResult", ORANGE),
    ]
    
    for i, (x, y, text, color) in enumerate(steps):
        d.add(Rect(x, y, 70, 45, fillColor=colors.white, strokeColor=color, strokeWidth=2, rx=8))
        lines = text.split('\n')
        d.add(String(x+35, y+30, lines[0], fontSize=8, fillColor=color, textAnchor='middle', fontName='Helvetica-Bold'))
        d.add(String(x+35, y+18, lines[1], fontSize=8, fillColor=SLATE, textAnchor='middle'))
        
        if i < len(steps) - 1:
            draw_arrow(d, x+70, y+22, x+90, y+22, LIGHT_SLATE)
    
    # AI Processing section
    d.add(Rect(180, 100, 140, 90, fillColor=colors.HexColor('#faf5ff'), strokeColor=PURPLE, strokeWidth=1, rx=5))
    d.add(String(250, 175, "AI PROCESSING", fontSize=8, fillColor=PURPLE, textAnchor='middle', fontName='Helvetica-Bold'))
    
    draw_box(d, 195, 140, 90, 25, "Gemini Vision\nAPI Call", colors.white, SLATE, PURPLE, 7)
    draw_box(d, 195, 108, 90, 25, "Reference Image\nComparison", colors.white, SLATE, PURPLE, 7)
    
    # Arrow from Capture to AI
    draw_arrow(d, 245, 220, 245, 195, PURPLE)
    
    # Arrow from AI to Record
    draw_arrow(d, 320, 150, 390, 150, PURPLE)
    draw_arrow(d, 390, 150, 420, 220, PURPLE)
    
    # Database
    d.add(Rect(350, 30, 120, 50, fillColor=colors.HexColor('#e0e7ff'), strokeColor=PURPLE, strokeWidth=2, rx=8))
    d.add(String(410, 60, "MongoDB", fontSize=10, fillColor=PURPLE, textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(String(410, 45, "Store Results", fontSize=8, fillColor=LIGHT_SLATE, textAnchor='middle'))
    
    draw_arrow(d, 425, 220, 425, 85, ORANGE)
    
    # Report Generation
    d.add(Rect(30, 30, 100, 50, fillColor=colors.HexColor('#fef3c7'), strokeColor=ORANGE, strokeWidth=2, rx=8))
    d.add(String(80, 60, "PDF Report", fontSize=10, fillColor=ORANGE, textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(String(80, 45, "QR + Signature", fontSize=8, fillColor=LIGHT_SLATE, textAnchor='middle'))
    
    draw_arrow(d, 350, 55, 135, 55, ORANGE)
    
    return d

def create_erd_diagram():
    """Create Entity Relationship Diagram"""
    d = Drawing(500, 400)
    
    d.add(String(250, 385, "Entity Relationship Diagram", fontSize=14, fillColor=SLATE, textAnchor='middle', fontName='Helvetica-Bold'))
    
    # Users table
    d.add(Rect(20, 280, 110, 90, fillColor=colors.HexColor('#dbeafe'), strokeColor=BLUE, strokeWidth=2, rx=5))
    d.add(String(75, 355, "USERS", fontSize=9, fillColor=BLUE, textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(Line(20, 350, 130, 350, strokeColor=BLUE, strokeWidth=1))
    fields = ["id (PK)", "name", "email", "password", "role"]
    for i, f in enumerate(fields):
        d.add(String(30, 335 - i*12, f, fontSize=7, fillColor=SLATE))
    
    # Product Types
    d.add(Rect(195, 310, 110, 60, fillColor=colors.HexColor('#dcfce7'), strokeColor=GREEN, strokeWidth=2, rx=5))
    d.add(String(250, 355, "PRODUCT_TYPES", fontSize=8, fillColor=GREEN, textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(Line(195, 350, 305, 350, strokeColor=GREEN, strokeWidth=1))
    fields = ["id (PK)", "name", "icon"]
    for i, f in enumerate(fields):
        d.add(String(205, 335 - i*12, f, fontSize=7, fillColor=SLATE))
    
    # Products
    d.add(Rect(370, 280, 110, 90, fillColor=colors.HexColor('#dcfce7'), strokeColor=GREEN, strokeWidth=2, rx=5))
    d.add(String(425, 355, "PRODUCTS", fontSize=9, fillColor=GREEN, textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(Line(370, 350, 480, 350, strokeColor=GREEN, strokeWidth=1))
    fields = ["id (PK)", "name", "product_type_id", "model_number", "description"]
    for i, f in enumerate(fields):
        d.add(String(380, 335 - i*12, f, fontSize=7, fillColor=SLATE))
    
    # Arrow from Products to Product Types
    draw_arrow(d, 370, 330, 310, 330, GREEN)
    d.add(String(340, 338, "FK", fontSize=6, fillColor=GREEN))
    
    # Phases
    d.add(Rect(20, 150, 110, 80, fillColor=colors.HexColor('#fef3c7'), strokeColor=ORANGE, strokeWidth=2, rx=5))
    d.add(String(75, 215, "PHASES", fontSize=9, fillColor=ORANGE, textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(Line(20, 210, 130, 210, strokeColor=ORANGE, strokeWidth=1))
    fields = ["id (PK)", "name", "code", "color", "description"]
    for i, f in enumerate(fields):
        d.add(String(30, 195 - i*12, f, fontSize=7, fillColor=SLATE))
    
    # Verification Steps
    d.add(Rect(195, 130, 110, 100, fillColor=colors.HexColor('#faf5ff'), strokeColor=PURPLE, strokeWidth=2, rx=5))
    d.add(String(250, 215, "VERIFICATION_STEPS", fontSize=7, fillColor=PURPLE, textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(Line(195, 210, 305, 210, strokeColor=PURPLE, strokeWidth=1))
    fields = ["id (PK)", "product_id (FK)", "phase_id (FK)", "step_number", "name", "cv_task", "pass_criteria"]
    for i, f in enumerate(fields):
        d.add(String(205, 195 - i*12, f, fontSize=6, fillColor=SLATE))
    
    # Arrows
    draw_arrow(d, 250, 230, 250, 310, GREEN)  # Steps to Products
    draw_arrow(d, 195, 180, 135, 180, ORANGE)  # Steps to Phases
    
    # Test Sessions
    d.add(Rect(370, 130, 110, 100, fillColor=colors.HexColor('#fee2e2'), strokeColor=colors.HexColor('#ef4444'), strokeWidth=2, rx=5))
    d.add(String(425, 215, "TEST_SESSIONS", fontSize=8, fillColor=colors.HexColor('#ef4444'), textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(Line(370, 210, 480, 210, strokeColor=colors.HexColor('#ef4444'), strokeWidth=1))
    fields = ["id (PK)", "product_id (FK)", "tester_id (FK)", "serial_number", "status", "step_results[]"]
    for i, f in enumerate(fields):
        d.add(String(380, 195 - i*12, f, fontSize=6, fillColor=SLATE))
    
    # Arrow from Test Sessions to Products
    draw_arrow(d, 425, 230, 425, 275, GREEN)
    
    # Reference Images
    d.add(Rect(195, 20, 110, 80, fillColor=colors.HexColor('#fdf4ff'), strokeColor=colors.HexColor('#d946ef'), strokeWidth=2, rx=5))
    d.add(String(250, 85, "STEP_REF_IMAGES", fontSize=7, fillColor=colors.HexColor('#d946ef'), textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(Line(195, 80, 305, 80, strokeColor=colors.HexColor('#d946ef'), strokeWidth=1))
    fields = ["id (PK)", "step_id (FK)", "image_base64", "label", "is_positive"]
    for i, f in enumerate(fields):
        d.add(String(205, 65 - i*12, f, fontSize=6, fillColor=SLATE))
    
    # Arrow from Ref Images to Steps
    draw_arrow(d, 250, 100, 250, 125, PURPLE)
    
    return d

def create_auth_flow_diagram():
    """Create authentication flow diagram"""
    d = Drawing(500, 250)
    
    d.add(String(250, 235, "JWT Authentication Flow", fontSize=14, fillColor=SLATE, textAnchor='middle', fontName='Helvetica-Bold'))
    
    # Client
    d.add(Rect(30, 80, 100, 120, fillColor=colors.HexColor('#dbeafe'), strokeColor=BLUE, strokeWidth=2, rx=8))
    d.add(String(80, 185, "CLIENT", fontSize=10, fillColor=BLUE, textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(String(80, 130, "Browser/", fontSize=8, fillColor=SLATE, textAnchor='middle'))
    d.add(String(80, 118, "Mobile App", fontSize=8, fillColor=SLATE, textAnchor='middle'))
    
    # Server
    d.add(Rect(370, 80, 100, 120, fillColor=colors.HexColor('#dcfce7'), strokeColor=GREEN, strokeWidth=2, rx=8))
    d.add(String(420, 185, "SERVER", fontSize=10, fillColor=GREEN, textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(String(420, 130, "FastAPI", fontSize=8, fillColor=SLATE, textAnchor='middle'))
    d.add(String(420, 118, "Backend", fontSize=8, fillColor=SLATE, textAnchor='middle'))
    
    # Flow arrows
    # 1. Login request
    d.add(Line(130, 175, 370, 175, strokeColor=BLUE, strokeWidth=1.5))
    d.add(Polygon([370, 175, 362, 179, 362, 171], fillColor=BLUE, strokeColor=BLUE))
    d.add(String(250, 182, "1. POST /login (email, password)", fontSize=7, fillColor=BLUE, textAnchor='middle'))
    
    # 2. Validate
    d.add(String(420, 160, "2. Validate", fontSize=7, fillColor=GREEN, textAnchor='middle'))
    
    # 3. Return JWT
    d.add(Line(370, 140, 130, 140, strokeColor=GREEN, strokeWidth=1.5))
    d.add(Polygon([130, 140, 138, 144, 138, 136], fillColor=GREEN, strokeColor=GREEN))
    d.add(String(250, 147, "3. Return JWT Token", fontSize=7, fillColor=GREEN, textAnchor='middle'))
    
    # 4. API Request with token
    d.add(Line(130, 110, 370, 110, strokeColor=ORANGE, strokeWidth=1.5))
    d.add(Polygon([370, 110, 362, 114, 362, 106], fillColor=ORANGE, strokeColor=ORANGE))
    d.add(String(250, 117, "4. API Request + Bearer Token", fontSize=7, fillColor=ORANGE, textAnchor='middle'))
    
    # 5. Response
    d.add(Line(370, 90, 130, 90, strokeColor=PURPLE, strokeWidth=1.5))
    d.add(Polygon([130, 90, 138, 94, 138, 86], fillColor=PURPLE, strokeColor=PURPLE))
    d.add(String(250, 97, "5. Verify Token & Return Data", fontSize=7, fillColor=PURPLE, textAnchor='middle'))
    
    # JWT Token box
    d.add(Rect(180, 20, 140, 45, fillColor=colors.HexColor('#fef3c7'), strokeColor=ORANGE, strokeWidth=1, rx=5))
    d.add(String(250, 50, "JWT Token", fontSize=9, fillColor=ORANGE, textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(String(250, 35, "HS256 | 24h Expiry", fontSize=7, fillColor=LIGHT_SLATE, textAnchor='middle'))
    
    return d

def create_ai_pipeline_diagram():
    """Create AI/CV pipeline diagram"""
    d = Drawing(500, 320)
    
    d.add(String(250, 305, "AI/CV Analysis Pipeline", fontSize=14, fillColor=SLATE, textAnchor='middle', fontName='Helvetica-Bold'))
    
    # Input section
    d.add(Rect(20, 200, 100, 90, fillColor=colors.HexColor('#dbeafe'), strokeColor=BLUE, strokeWidth=2, rx=8))
    d.add(String(70, 275, "INPUT", fontSize=9, fillColor=BLUE, textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(String(70, 250, "Captured", fontSize=8, fillColor=SLATE, textAnchor='middle'))
    d.add(String(70, 238, "Image", fontSize=8, fillColor=SLATE, textAnchor='middle'))
    d.add(String(70, 220, "(JPEG/PNG)", fontSize=7, fillColor=LIGHT_SLATE, textAnchor='middle'))
    
    # Reference Images
    d.add(Rect(20, 100, 100, 70, fillColor=colors.HexColor('#fef3c7'), strokeColor=ORANGE, strokeWidth=2, rx=8))
    d.add(String(70, 155, "REFERENCE", fontSize=8, fillColor=ORANGE, textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(String(70, 135, "Positive &", fontSize=7, fillColor=SLATE, textAnchor='middle'))
    d.add(String(70, 123, "Negative", fontSize=7, fillColor=SLATE, textAnchor='middle'))
    d.add(String(70, 111, "Examples", fontSize=7, fillColor=SLATE, textAnchor='middle'))
    
    # Processing
    d.add(Rect(160, 130, 180, 130, fillColor=colors.HexColor('#faf5ff'), strokeColor=PURPLE, strokeWidth=2, rx=8))
    d.add(String(250, 245, "PROCESSING", fontSize=9, fillColor=PURPLE, textAnchor='middle', fontName='Helvetica-Bold'))
    
    draw_box(d, 175, 200, 150, 30, "Base64 Encode", colors.white, SLATE, PURPLE, 8)
    draw_box(d, 175, 160, 150, 30, "Build AI Prompt", colors.white, SLATE, PURPLE, 8)
    
    # Gemini API
    d.add(Rect(200, 50, 100, 55, fillColor=colors.HexColor('#fce7f3'), strokeColor=colors.HexColor('#ec4899'), strokeWidth=2, rx=8))
    d.add(String(250, 90, "Gemini Vision", fontSize=9, fillColor=colors.HexColor('#ec4899'), textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(String(250, 75, "2.5 Flash API", fontSize=8, fillColor=LIGHT_SLATE, textAnchor='middle'))
    d.add(String(250, 60, "Analysis", fontSize=7, fillColor=LIGHT_SLATE, textAnchor='middle'))
    
    # Output
    d.add(Rect(380, 130, 100, 130, fillColor=colors.HexColor('#dcfce7'), strokeColor=GREEN, strokeWidth=2, rx=8))
    d.add(String(430, 245, "OUTPUT", fontSize=9, fillColor=GREEN, textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(String(430, 215, "status:", fontSize=7, fillColor=SLATE, textAnchor='middle'))
    d.add(String(430, 203, "pass/fail", fontSize=7, fillColor=GREEN, textAnchor='middle'))
    d.add(String(430, 185, "confidence:", fontSize=7, fillColor=SLATE, textAnchor='middle'))
    d.add(String(430, 173, "0-100%", fontSize=7, fillColor=GREEN, textAnchor='middle'))
    d.add(String(430, 155, "issues: []", fontSize=7, fillColor=SLATE, textAnchor='middle'))
    d.add(String(430, 143, "summary", fontSize=7, fillColor=SLATE, textAnchor='middle'))
    
    # Arrows
    draw_arrow(d, 120, 240, 160, 215, BLUE)
    draw_arrow(d, 120, 135, 160, 175, ORANGE)
    draw_arrow(d, 250, 160, 250, 110, PURPLE)
    draw_arrow(d, 300, 77, 380, 195, GREEN)
    
    return d

def create_deployment_diagram():
    """Create Kubernetes deployment diagram"""
    d = Drawing(500, 320)
    
    d.add(String(250, 305, "Kubernetes Deployment Architecture", fontSize=14, fillColor=SLATE, textAnchor='middle', fontName='Helvetica-Bold'))
    
    # Cluster border
    d.add(Rect(20, 20, 460, 270, fillColor=colors.HexColor('#f8fafc'), strokeColor=SLATE, strokeWidth=2, rx=10))
    d.add(String(250, 275, "KUBERNETES CLUSTER", fontSize=10, fillColor=SLATE, textAnchor='middle', fontName='Helvetica-Bold'))
    
    # Ingress
    d.add(Rect(100, 230, 300, 40, fillColor=colors.HexColor('#fef3c7'), strokeColor=ORANGE, strokeWidth=2, rx=5))
    d.add(String(250, 255, "INGRESS (NGINX Controller)", fontSize=9, fillColor=ORANGE, textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(String(180, 238, "/api/* → Backend", fontSize=7, fillColor=SLATE, textAnchor='middle'))
    d.add(String(320, 238, "/* → Frontend", fontSize=7, fillColor=SLATE, textAnchor='middle'))
    
    # Backend Pod
    d.add(Rect(40, 100, 140, 100, fillColor=colors.HexColor('#dcfce7'), strokeColor=GREEN, strokeWidth=2, rx=8))
    d.add(String(110, 185, "BACKEND POD", fontSize=8, fillColor=GREEN, textAnchor='middle', fontName='Helvetica-Bold'))
    draw_box(d, 55, 145, 110, 25, "FastAPI :8001", colors.white, SLATE, GREEN, 8)
    draw_box(d, 55, 112, 110, 25, "Supervisor", colors.white, SLATE, GREEN, 8)
    
    # Frontend Pod
    d.add(Rect(320, 100, 140, 100, fillColor=colors.HexColor('#dbeafe'), strokeColor=BLUE, strokeWidth=2, rx=8))
    d.add(String(390, 185, "FRONTEND POD", fontSize=8, fillColor=BLUE, textAnchor='middle', fontName='Helvetica-Bold'))
    draw_box(d, 335, 145, 110, 25, "React :3000", colors.white, SLATE, BLUE, 8)
    draw_box(d, 335, 112, 110, 25, "Supervisor", colors.white, SLATE, BLUE, 8)
    
    # MongoDB Pod
    d.add(Rect(180, 30, 140, 55, fillColor=colors.HexColor('#e0e7ff'), strokeColor=PURPLE, strokeWidth=2, rx=8))
    d.add(String(250, 70, "MONGODB POD", fontSize=8, fillColor=PURPLE, textAnchor='middle', fontName='Helvetica-Bold'))
    d.add(String(250, 50, "MongoDB :27017", fontSize=7, fillColor=SLATE, textAnchor='middle'))
    d.add(String(250, 38, "Persistent Volume", fontSize=6, fillColor=LIGHT_SLATE, textAnchor='middle'))
    
    # Arrows
    draw_arrow(d, 180, 230, 110, 205, GREEN)
    draw_arrow(d, 320, 230, 390, 205, BLUE)
    draw_arrow(d, 110, 100, 180, 70, PURPLE)
    
    return d

def get_logo():
    try:
        response = requests.get("https://axisindia.in/wp-content/uploads/2024/03/logo-scaled.webp", timeout=10)
        if response.status_code == 200:
            from PIL import Image as PILImage
            img = PILImage.open(BytesIO(response.content))
            png_buffer = BytesIO()
            img.save(png_buffer, format='PNG')
            png_buffer.seek(0)
            return png_buffer
    except Exception as e:
        print(f"Failed to fetch logo: {e}")
    return None

def _get_doc_styles():
    """Build and return all paragraph styles used in the documentation."""
    styles = getSampleStyleSheet()
    return {
        'title': ParagraphStyle('Title', parent=styles['Title'], fontSize=24, textColor=SLATE, spaceAfter=20),
        'h1': ParagraphStyle('H1', parent=styles['Heading1'], fontSize=18, textColor=ORANGE, spaceBefore=20, spaceAfter=10),
        'h2': ParagraphStyle('H2', parent=styles['Heading2'], fontSize=14, textColor=SLATE, spaceBefore=15, spaceAfter=8),
        'h3': ParagraphStyle('H3', parent=styles['Heading3'], fontSize=12, textColor=LIGHT_SLATE, spaceBefore=10, spaceAfter=6),
        'body': ParagraphStyle('Body', parent=styles['Normal'], fontSize=10, textColor=colors.HexColor('#334155'), alignment=TA_JUSTIFY, spaceAfter=8),
        'caption': ParagraphStyle('Caption', parent=styles['Normal'], fontSize=9, textColor=LIGHT_SLATE, alignment=TA_CENTER, spaceAfter=15),
    }


def _build_cover_page(story, s):
    """Append cover page elements to story."""
    story.append(Spacer(1, 1.5*inch))
    logo_data = get_logo()
    if logo_data:
        story.append(RLImage(logo_data, width=150, height=50))
    story.append(Spacer(1, 0.3*inch))
    story.append(Paragraph("VerifyPro", s['title']))
    story.append(Paragraph("Technical Documentation", ParagraphStyle('Subtitle', fontSize=16, textColor=LIGHT_SLATE, alignment=TA_CENTER)))
    story.append(Spacer(1, 0.5*inch))
    story.append(HRFlowable(width="60%", thickness=2, color=ORANGE))
    story.append(Spacer(1, 0.5*inch))
    info_table = Table(
        [["Document Type:", "System Architecture & Design"], ["Version:", "2.0"], ["Date:", datetime.now().strftime("%d %B %Y")]],
        colWidths=[120, 250]
    )
    info_table.setStyle(TableStyle([
        ('FONTSIZE', (0, 0), (-1, -1), 10), ('TEXTCOLOR', (0, 0), (0, -1), LIGHT_SLATE),
        ('TEXTCOLOR', (1, 0), (1, -1), SLATE), ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
    ]))
    story.append(info_table)
    story.append(PageBreak())


def _build_system_architecture_section(story, s):
    """Append system architecture section to story."""
    story.append(Paragraph("1. System Architecture", s['h1']))
    story.append(HRFlowable(width="100%", thickness=1, color=BORDER))
    story.append(Spacer(1, 0.2*inch))
    story.append(create_system_architecture_diagram())
    story.append(Paragraph("Figure 1: High-Level System Architecture", s['caption']))
    story.append(Paragraph("Component Description:", s['h3']))
    data = [
        ["Component", "Technology", "Purpose"],
        ["Frontend", "React 18 + Tailwind", "Single Page Application"],
        ["Backend", "FastAPI (Python)", "RESTful API Server"],
        ["Database", "MongoDB 6.0", "Document Store"],
        ["AI Engine", "Gemini 2.5 Flash", "Computer Vision Analysis"],
        ["Auth", "JWT + bcrypt", "Authentication"],
    ]
    t = Table(data, colWidths=[80, 120, 220])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), ORANGE), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTSIZE', (0, 0), (-1, -1), 9), ('GRID', (0, 0), (-1, -1), 0.5, BORDER),
        ('BACKGROUND', (0, 1), (-1, -1), LIGHT_BG), ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))
    story.append(t)
    story.append(PageBreak())


def _build_data_flow_section(story, s):
    """Append data flow diagrams section to story."""
    story.append(Paragraph("2. Data Flow Diagrams", s['h1']))
    story.append(HRFlowable(width="100%", thickness=1, color=BORDER))
    story.append(Paragraph("2.1 Verification Test Flow", s['h2']))
    story.append(create_data_flow_diagram())
    story.append(Paragraph("Figure 2: Product Verification Data Flow", s['caption']))
    story.append(Paragraph("2.2 Authentication Flow", s['h2']))
    story.append(create_auth_flow_diagram())
    story.append(Paragraph("Figure 3: JWT Authentication Flow", s['caption']))
    story.append(PageBreak())


def _build_database_schema_section(story, s):
    """Append database schema section to story."""
    story.append(Paragraph("3. Database Schema Design", s['h1']))
    story.append(HRFlowable(width="100%", thickness=1, color=BORDER))
    story.append(Spacer(1, 0.2*inch))
    story.append(create_erd_diagram())
    story.append(Paragraph("Figure 4: Entity Relationship Diagram", s['caption']))
    story.append(Paragraph("3.1 Collection Schemas", s['h2']))
    data = [
        ["Collection", "Key Fields", "Purpose"],
        ["users", "id, email, password, role", "User accounts & auth"],
        ["product_types", "id, name, icon", "Product categories"],
        ["products", "id, name, product_type_id", "Products to verify"],
        ["phases", "id, name, code, color", "Verification phases"],
        ["verification_steps", "id, product_id, cv_task", "Test steps config"],
        ["test_sessions", "id, product_id, step_results[]", "Test records"],
        ["step_reference_images", "id, step_id, image_base64", "AI training images"],
        ["operation_logs", "id, user_id, endpoint", "System audit logs"],
    ]
    t = Table(data, colWidths=[110, 160, 150])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), PURPLE), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTSIZE', (0, 0), (-1, -1), 8), ('GRID', (0, 0), (-1, -1), 0.5, BORDER),
        ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#faf5ff')),
        ('TOPPADDING', (0, 0), (-1, -1), 5), ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
    ]))
    story.append(t)
    story.append(PageBreak())


def _build_ai_pipeline_section(story, s):
    """Append AI/CV pipeline section to story."""
    story.append(Paragraph("4. AI/CV Analysis Pipeline", s['h1']))
    story.append(HRFlowable(width="100%", thickness=1, color=BORDER))
    story.append(Spacer(1, 0.2*inch))
    story.append(create_ai_pipeline_diagram())
    story.append(Paragraph("Figure 5: AI Analysis Pipeline Architecture", s['caption']))
    story.append(Paragraph("4.1 Supported CV Task Types", s['h2']))
    data = [
        ["Task Type", "Description", "Example Use"],
        ["Classification", "Categorize into classes", "Sensor count check"],
        ["Object Detection", "Locate specific objects", "Component presence"],
        ["Anomaly Detection", "Find defects", "Surface inspection"],
        ["Pattern Matching", "Compare to reference", "Label orientation"],
        ["Instance Counting", "Count objects", "Wire count"],
        ["Color Segmentation", "Segment by color", "Wire colors"],
        ["Keypoint Detection", "Detect specific points", "Terminal check"],
        ["Geometric Analysis", "Measure dimensions", "Gland compression"],
        ["Luminance Analysis", "Detect light", "LCD backlight"],
        ["OCR", "Extract text", "Serial number"],
        ["Temporal Analysis", "Analyze sequences", "Boot sequence"],
        ["API Verification", "Data validation", "Firmware version"],
    ]
    t = Table(data, colWidths=[100, 140, 180])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#ec4899')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white), ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('GRID', (0, 0), (-1, -1), 0.5, BORDER),
        ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#fdf4ff')),
        ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    story.append(t)
    story.append(PageBreak())


def _build_deployment_section(story, s):
    """Append deployment architecture section to story."""
    story.append(Paragraph("5. Deployment Architecture", s['h1']))
    story.append(HRFlowable(width="100%", thickness=1, color=BORDER))
    story.append(Spacer(1, 0.2*inch))
    story.append(create_deployment_diagram())
    story.append(Paragraph("Figure 6: Kubernetes Deployment Architecture", s['caption']))
    story.append(Paragraph("5.1 Environment Variables", s['h2']))
    data = [
        ["Variable", "Service", "Purpose"],
        ["MONGO_URL", "Backend", "MongoDB connection string"],
        ["DB_NAME", "Backend", "Database name"],
        ["JWT_SECRET_KEY", "Backend", "JWT signing secret"],
        ["GEMINI_API_KEY", "Backend", "Gemini API key"],
        ["REACT_APP_BACKEND_URL", "Frontend", "Backend API URL"],
    ]
    t = Table(data, colWidths=[140, 80, 200])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0891b2')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white), ('FONTSIZE', (0, 0), (-1, -1), 9),
        ('GRID', (0, 0), (-1, -1), 0.5, BORDER),
        ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#ecfeff')),
        ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))
    story.append(t)
    story.append(PageBreak())


def _build_api_architecture_section(story, s):
    """Append API architecture and security roles section to story."""
    story.append(Paragraph("6. API Architecture", s['h1']))
    story.append(HRFlowable(width="100%", thickness=1, color=BORDER))
    story.append(Paragraph("6.1 API Endpoints", s['h2']))
    api_data = [
        ["Endpoint", "Method", "Description", "Auth"],
        ["/api/auth/login", "POST", "User authentication", "Public"],
        ["/api/auth/me", "GET", "Get current user", "JWT"],
        ["/api/users", "GET/POST", "User management", "Admin"],
        ["/api/product-types", "CRUD", "Product types", "Admin"],
        ["/api/products", "CRUD", "Products", "Admin"],
        ["/api/phases", "CRUD", "Phases", "Admin"],
        ["/api/steps", "CRUD", "Verification steps", "Admin"],
        ["/api/steps/{id}/reference-images", "GET/POST", "Reference images", "Admin"],
        ["/api/tests", "GET/POST", "Test sessions", "Auth"],
        ["/api/tests/{id}/verify-step", "POST", "Submit result", "Auth"],
        ["/api/tests/{id}/report/pdf", "GET", "PDF report", "Auth"],
        ["/api/operation-logs", "GET", "System logs", "SuperAdmin"],
    ]
    t = Table(api_data, colWidths=[130, 55, 140, 60])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#6366f1')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white), ('FONTSIZE', (0, 0), (-1, -1), 7),
        ('GRID', (0, 0), (-1, -1), 0.5, BORDER), ('BACKGROUND', (0, 1), (-1, -1), LIGHT_BG),
        ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    story.append(t)
    story.append(Paragraph("6.2 Security & Roles", s['h2']))
    perm_data = [
        ["Permission", "SuperAdmin", "Admin", "QC Engineer"],
        ["View Dashboard", "✓", "✓", "✓"],
        ["Run Tests", "✓", "✓", "✓"],
        ["Manage Products", "✓", "✓", "✗"],
        ["AI Finetuning", "✓", "✓", "✗"],
        ["User Management", "✓", "✓", "✗"],
        ["NOC Dashboard", "✓", "✗", "✗"],
        ["System Logs", "✓", "✗", "✗"],
    ]
    t2 = Table(perm_data, colWidths=[130, 75, 75, 75])
    t2.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), SLATE), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTSIZE', (0, 0), (-1, -1), 9), ('GRID', (0, 0), (-1, -1), 0.5, BORDER),
        ('BACKGROUND', (0, 1), (-1, -1), LIGHT_BG), ('ALIGN', (1, 0), (-1, -1), 'CENTER'),
        ('TOPPADDING', (0, 0), (-1, -1), 5), ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
    ]))
    story.append(t2)


def _build_footer(story):
    """Append footer elements to story."""
    story.append(Spacer(1, 0.5*inch))
    story.append(HRFlowable(width="100%", thickness=2, color=ORANGE))
    story.append(Spacer(1, 0.2*inch))
    story.append(Paragraph(
        "© 2024 AxisIndia. All rights reserved.",
        ParagraphStyle('Footer', fontSize=9, textColor=LIGHT_SLATE, alignment=TA_CENTER)
    ))


def create_documentation():
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, topMargin=0.5*inch, bottomMargin=0.5*inch)
    s = _get_doc_styles()
    story = []

    _build_cover_page(story, s)
    _build_system_architecture_section(story, s)
    _build_data_flow_section(story, s)
    _build_database_schema_section(story, s)
    _build_ai_pipeline_section(story, s)
    _build_deployment_section(story, s)
    _build_api_architecture_section(story, s)
    _build_footer(story)

    doc.build(story)
    return buffer.getvalue()

if __name__ == "__main__":
    pdf_data = create_documentation()
    with open("/app/backend/static/technical_documentation.pdf", "wb") as f:
        f.write(pdf_data)
    print("PDF generated successfully!")
