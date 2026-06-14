"""
AxisIndia VerifyPro - Deployment Guide PDF Generator
Generates a professional PDF with step-by-step deployment instructions.
"""

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch, mm
from reportlab.lib.colors import HexColor, black, white
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
    PageBreak, ListFlowable, ListItem, Preformatted, KeepTogether
)
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_JUSTIFY
from io import BytesIO
import os

# Colors
PRIMARY = HexColor("#1a1a2e")
ACCENT = HexColor("#e77c2a")
LIGHT_BG = HexColor("#f8f9fa")
BORDER = HexColor("#dee2e6")
CODE_BG = HexColor("#1e1e2e")
SUCCESS = HexColor("#28a745")
WARNING = HexColor("#ffc107")
INFO = HexColor("#17a2b8")

OUTPUT_PATH = "/app/frontend/public/AxisIndia_VerifyPro_Deployment_Guide.pdf"


def get_styles():
    base = getSampleStyleSheet()
    styles = {}

    styles["cover_title"] = ParagraphStyle(
        "cover_title", parent=base["Title"],
        fontSize=32, leading=38, textColor=PRIMARY,
        alignment=TA_CENTER, spaceAfter=8
    )
    styles["cover_sub"] = ParagraphStyle(
        "cover_sub", parent=base["Normal"],
        fontSize=14, leading=18, textColor=HexColor("#555555"),
        alignment=TA_CENTER, spaceAfter=6
    )
    styles["h1"] = ParagraphStyle(
        "h1", parent=base["Heading1"],
        fontSize=22, leading=28, textColor=PRIMARY,
        spaceBefore=24, spaceAfter=12,
        borderWidth=0, borderPadding=0, borderColor=ACCENT
    )
    styles["h2"] = ParagraphStyle(
        "h2", parent=base["Heading2"],
        fontSize=16, leading=22, textColor=ACCENT,
        spaceBefore=18, spaceAfter=8
    )
    styles["h3"] = ParagraphStyle(
        "h3", parent=base["Heading3"],
        fontSize=13, leading=18, textColor=PRIMARY,
        spaceBefore=12, spaceAfter=6
    )
    styles["body"] = ParagraphStyle(
        "body", parent=base["Normal"],
        fontSize=10, leading=15, textColor=HexColor("#333333"),
        alignment=TA_JUSTIFY, spaceAfter=6
    )
    styles["code"] = ParagraphStyle(
        "code", parent=base["Code"],
        fontSize=8.5, leading=12, textColor=HexColor("#d4d4d4"),
        backColor=HexColor("#1e1e2e"),
        borderWidth=0.5, borderColor=HexColor("#333355"),
        borderPadding=8, spaceAfter=8, leftIndent=8
    )
    styles["note"] = ParagraphStyle(
        "note", parent=base["Normal"],
        fontSize=9.5, leading=14, textColor=HexColor("#004085"),
        backColor=HexColor("#cce5ff"), borderWidth=0.5,
        borderColor=HexColor("#b8daff"), borderPadding=8,
        spaceBefore=6, spaceAfter=10, leftIndent=8
    )
    styles["warning"] = ParagraphStyle(
        "warning", parent=base["Normal"],
        fontSize=9.5, leading=14, textColor=HexColor("#856404"),
        backColor=HexColor("#fff3cd"), borderWidth=0.5,
        borderColor=HexColor("#ffeeba"), borderPadding=8,
        spaceBefore=6, spaceAfter=10, leftIndent=8
    )
    styles["table_header"] = ParagraphStyle(
        "table_header", parent=base["Normal"],
        fontSize=9, leading=12, textColor=white, alignment=TA_CENTER
    )
    styles["table_cell"] = ParagraphStyle(
        "table_cell", parent=base["Normal"],
        fontSize=9, leading=12, textColor=HexColor("#333333")
    )
    styles["bullet"] = ParagraphStyle(
        "bullet", parent=base["Normal"],
        fontSize=10, leading=15, textColor=HexColor("#333333"),
        leftIndent=20, bulletIndent=8, spaceAfter=3
    )
    return styles


def code_block(text, styles):
    clean = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return Preformatted(clean, styles["code"])


def make_table(headers, rows, col_widths=None):
    header_style = ParagraphStyle("th", fontSize=9, leading=12, textColor=white, alignment=TA_CENTER)
    cell_style = ParagraphStyle("td", fontSize=9, leading=12, textColor=HexColor("#333"))

    data = [[Paragraph(h, header_style) for h in headers]]
    for row in rows:
        data.append([Paragraph(str(c), cell_style) for c in row])

    t = Table(data, colWidths=col_widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY),
        ("TEXTCOLOR", (0, 0), (-1, 0), white),
        ("ALIGN", (0, 0), (-1, 0), "CENTER"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 8),
        ("TOPPADDING", (0, 0), (-1, 0), 8),
        ("BACKGROUND", (0, 1), (-1, -1), white),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [white, LIGHT_BG]),
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    return t


def build_pdf():
    s = get_styles()
    story = []

    # ─── COVER PAGE ───
    story.append(Spacer(1, 2 * inch))
    story.append(Paragraph("AxisIndia VerifyPro", s["cover_title"]))
    story.append(Paragraph("Production Deployment Guide", s["cover_sub"]))
    story.append(Spacer(1, 0.3 * inch))
    story.append(Paragraph("Computer Vision Product Verification System", s["cover_sub"]))
    story.append(Spacer(1, 1.5 * inch))

    cover_info = [
        ["Document", "Deployment &amp; Operations Guide"],
        ["Version", "2.0"],
        ["Stack", "React 18 + FastAPI + MongoDB + Gemini Vision"],
        ["Auth", "httpOnly Secure Cookies + JWT"],
        ["Contact", "support@axisindia.in"],
    ]
    ct = Table(cover_info, colWidths=[1.8 * inch, 3.5 * inch])
    ct.setStyle(TableStyle([
        ("TEXTCOLOR", (0, 0), (0, -1), ACCENT),
        ("TEXTCOLOR", (1, 0), (1, -1), HexColor("#333")),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
    ]))
    story.append(ct)
    story.append(PageBreak())

    # ─── TABLE OF CONTENTS ───
    story.append(Paragraph("Table of Contents", s["h1"]))
    toc_items = [
        "1. System Overview &amp; Architecture",
        "2. Server Requirements",
        "3. Environment Variables Reference",
        "4. Step-by-Step: Single Server Deployment",
        "5. Step-by-Step: AWS Distributed Deployment",
        "6. Nginx Reverse Proxy Configuration",
        "7. SSL / HTTPS Setup",
        "8. Initialize Application Data",
        "9. Monitoring &amp; Logs",
        "10. Backup &amp; Recovery",
        "11. Security Hardening Checklist",
        "12. Troubleshooting",
    ]
    for item in toc_items:
        story.append(Paragraph(item, s["body"]))
    story.append(PageBreak())

    # ─── 1. SYSTEM OVERVIEW ───
    story.append(Paragraph("1. System Overview &amp; Architecture", s["h1"]))
    story.append(Paragraph(
        "AxisIndia VerifyPro is a full-stack industrial product verification platform. "
        "Quality engineers capture product images which are analyzed in real-time by "
        "Google Gemini Vision AI against pre-trained reference images. Results are stored "
        "in MongoDB and presented as professional PDF test reports.",
        s["body"]
    ))
    story.append(Spacer(1, 6))
    story.append(make_table(
        ["Component", "Technology", "Default Port", "Role"],
        [
            ["Frontend", "React 18 + Tailwind CSS", "3000 (dev) / 80 (prod)", "User interface"],
            ["Backend", "FastAPI (Python 3.11+)", "8001", "REST API, AI orchestration"],
            ["Database", "MongoDB 6.0+", "27017", "Data persistence"],
            ["AI Engine", "Google Gemini Vision", "External API", "Image analysis"],
        ],
        col_widths=[1.2 * inch, 1.8 * inch, 1.5 * inch, 1.8 * inch]
    ))

    story.append(Paragraph("Architecture Diagram (Single Server)", s["h2"]))
    story.append(code_block(
        "Internet\n"
        "   |\n"
        "   v\n"
        "+--[ Nginx :443 (SSL Termination) ]--+\n"
        "|                                     |\n"
        "|   /           --> React Build        |\n"
        "|   /api/*      --> FastAPI :8001      |\n"
        "|                       |              |\n"
        "|                  MongoDB :27017      |\n"
        "|                       |              |\n"
        "|                  Gemini API (ext)    |\n"
        "+-------------------------------------+", s
    ))
    story.append(Paragraph(
        "<b>Key Design:</b> Frontend and backend share the same domain. The React app auto-detects "
        "the current browser origin at runtime, so a single build works across any domain "
        "without CORS issues.",
        s["note"]
    ))
    story.append(PageBreak())

    # ─── 2. SERVER REQUIREMENTS ───
    story.append(Paragraph("2. Server Requirements", s["h1"]))
    story.append(Paragraph("Minimum Hardware", s["h2"]))
    story.append(make_table(
        ["Scale", "CPU", "RAM", "Storage", "Recommended Instance"],
        [
            ["Small (&lt;50 users)", "2 cores", "4 GB", "20 GB SSD", "AWS t3.medium / equivalent"],
            ["Medium (50-200)", "4 cores", "8 GB", "50 GB SSD", "AWS t3.large"],
            ["Large (200+)", "8+ cores", "16+ GB", "100+ GB SSD", "AWS m5.xlarge + managed DB"],
        ],
        col_widths=[1.1*inch, 0.8*inch, 0.8*inch, 1*inch, 2.5*inch]
    ))

    story.append(Paragraph("Required Software", s["h2"]))
    sw_items = [
        "Ubuntu 22.04 LTS (recommended) or any modern Linux",
        "Python 3.11+ with pip",
        "Node.js 18+ with npm/yarn",
        "MongoDB 6.0+ (local) or MongoDB Atlas (managed)",
        "Nginx (reverse proxy)",
        "Certbot (free SSL via Let's Encrypt)",
    ]
    for item in sw_items:
        story.append(Paragraph(f"&bull; {item}", s["bullet"]))
    story.append(PageBreak())

    # ─── 3. ENVIRONMENT VARIABLES ───
    story.append(Paragraph("3. Environment Variables Reference", s["h1"]))

    story.append(Paragraph("Backend (.env)", s["h2"]))
    story.append(make_table(
        ["Variable", "Required", "Description", "Example"],
        [
            ["MONGO_URL", "Yes", "MongoDB connection URI", "mongodb://localhost:27017"],
            ["DB_NAME", "Yes", "Database name", "verifypro_production"],
            ["GEMINI_API_KEY", "Yes", "Google Gemini API key", "AIzaSy..."],
            ["JWT_SECRET_KEY", "Yes", "Secret for signing tokens (32+ chars)", "openssl rand -hex 32"],
            ["CORS_ORIGINS", "No", "Allowed origins (* for any)", "*"],
            ["FRONTEND_URL", "No", "Base URL for QR codes in reports", "https://verify.yourdomain.com"],
        ],
        col_widths=[1.3*inch, 0.6*inch, 2*inch, 2.3*inch]
    ))

    story.append(Spacer(1, 8))
    story.append(Paragraph("Frontend (.env)", s["h2"]))
    story.append(make_table(
        ["Variable", "Required", "Description", "Example"],
        [
            ["REACT_APP_BACKEND_URL", "No*", "Backend API base URL", "https://verify.yourdomain.com"],
        ],
        col_widths=[2*inch, 0.7*inch, 1.8*inch, 2.2*inch]
    ))
    story.append(Paragraph(
        "<b>* Smart URL Detection:</b> The frontend automatically uses <font face='Courier'>window.location.origin</font> "
        "if the configured URL doesn't match the browser's current domain. This means you can leave "
        "REACT_APP_BACKEND_URL empty or set it to your production domain — the app will work either way.",
        s["note"]
    ))

    story.append(Paragraph("Sample Backend .env (Production)", s["h3"]))
    story.append(code_block(
        "MONGO_URL=mongodb://verifypro_user:YOUR_DB_PASSWORD@localhost:27017/verifypro_production?authSource=verifypro_production\n"
        "DB_NAME=verifypro_production\n"
        "GEMINI_API_KEY=AIzaSy_YOUR_ACTUAL_GEMINI_KEY\n"
        "JWT_SECRET_KEY=YOUR_64_CHAR_RANDOM_STRING\n"
        "CORS_ORIGINS=*\n"
        "FRONTEND_URL=https://verify.yourdomain.com", s
    ))

    story.append(Paragraph("Sample Frontend .env (Production)", s["h3"]))
    story.append(code_block(
        "REACT_APP_BACKEND_URL=https://verify.yourdomain.com", s
    ))
    story.append(PageBreak())

    # ─── 4. SINGLE SERVER DEPLOYMENT ───
    story.append(Paragraph("4. Step-by-Step: Single Server Deployment", s["h1"]))

    story.append(Paragraph("Step 4.1 — Install System Dependencies", s["h2"]))
    story.append(code_block(
        "sudo apt update && sudo apt upgrade -y\n"
        "sudo apt install -y python3.11 python3.11-venv python3-pip \\\n"
        "    nodejs npm nginx certbot python3-certbot-nginx \\\n"
        "    git curl wget", s
    ))

    story.append(Paragraph("Step 4.2 — Install MongoDB", s["h2"]))
    story.append(code_block(
        "# Import MongoDB GPG key\n"
        "curl -fsSL https://www.mongodb.org/static/pgp/server-7.0.asc | \\\n"
        "  sudo gpg -o /usr/share/keyrings/mongodb-server-7.0.gpg --dearmor\n\n"
        "# Add repository\n"
        "echo \"deb [ signed-by=/usr/share/keyrings/mongodb-server-7.0.gpg ] \\\n"
        "  https://repo.mongodb.org/apt/ubuntu jammy/mongodb-org/7.0 multiverse\" | \\\n"
        "  sudo tee /etc/apt/sources.list.d/mongodb-org-7.0.list\n\n"
        "sudo apt update && sudo apt install -y mongodb-org\n"
        "sudo systemctl enable mongod && sudo systemctl start mongod", s
    ))

    story.append(Paragraph("Step 4.3 — Clone &amp; Configure Backend", s["h2"]))
    story.append(code_block(
        "cd /opt\n"
        "git clone <your-repo-url> verifypro\n"
        "cd verifypro/backend\n\n"
        "# Create virtual environment\n"
        "python3.11 -m venv venv\n"
        "source venv/bin/activate\n\n"
        "# Install Python dependencies\n"
        "pip install -r requirements.txt\n\n"
        "# Copy and edit environment file\n"
        "cp .env.example .env\n"
        "nano .env  # Fill in GEMINI_API_KEY, JWT_SECRET_KEY, MONGO_URL", s
    ))

    story.append(Paragraph("Step 4.4 — Create Backend Systemd Service", s["h2"]))
    story.append(code_block(
        "sudo tee /etc/systemd/system/verifypro-backend.service << 'EOF'\n"
        "[Unit]\n"
        "Description=AxisIndia VerifyPro Backend\n"
        "After=network.target mongod.service\n"
        "Requires=mongod.service\n\n"
        "[Service]\n"
        "Type=simple\n"
        "User=www-data\n"
        "Group=www-data\n"
        "WorkingDirectory=/opt/verifypro/backend\n"
        "Environment=\"PATH=/opt/verifypro/backend/venv/bin:/usr/bin\"\n"
        "ExecStart=/opt/verifypro/backend/venv/bin/gunicorn server:app \\\n"
        "  -w 4 -k uvicorn.workers.UvicornWorker \\\n"
        "  -b 127.0.0.1:8001 --timeout 120\n"
        "Restart=always\n"
        "RestartSec=5\n\n"
        "[Install]\n"
        "WantedBy=multi-user.target\n"
        "EOF\n\n"
        "sudo systemctl daemon-reload\n"
        "sudo systemctl enable verifypro-backend\n"
        "sudo systemctl start verifypro-backend", s
    ))

    story.append(Paragraph("Step 4.5 — Build &amp; Deploy Frontend", s["h2"]))
    story.append(code_block(
        "cd /opt/verifypro/frontend\n"
        "npm install   # or: yarn install\n\n"
        "# Set production environment\n"
        "echo 'REACT_APP_BACKEND_URL=https://verify.yourdomain.com' > .env\n\n"
        "# Build optimized production bundle\n"
        "npm run build   # or: yarn build\n\n"
        "# Deploy static files\n"
        "sudo mkdir -p /var/www/verifypro\n"
        "sudo cp -r build/* /var/www/verifypro/\n"
        "sudo chown -R www-data:www-data /var/www/verifypro", s
    ))
    story.append(Paragraph(
        "<b>Note:</b> Even if REACT_APP_BACKEND_URL is wrong or missing, the app will auto-detect "
        "the correct backend URL from the browser's current domain at runtime.",
        s["note"]
    ))
    story.append(PageBreak())

    # ─── 5. AWS DISTRIBUTED ───
    story.append(Paragraph("5. AWS Distributed Deployment (Production Scale)", s["h1"]))
    story.append(Paragraph(
        "For high availability and auto-scaling, deploy components separately on AWS managed services.",
        s["body"]
    ))
    story.append(make_table(
        ["Component", "AWS Service", "Configuration"],
        [
            ["Frontend", "S3 + CloudFront", "Static hosting with CDN, ACM cert for SSL"],
            ["Backend", "ECS Fargate / EC2", "Container or VM, ALB for load balancing"],
            ["Database", "MongoDB Atlas / DocumentDB", "Managed, auto-backups, scaling"],
            ["SSL", "AWS ACM", "Free managed certificates"],
            ["DNS", "Route 53", "Domain management, health checks"],
        ],
        col_widths=[1.2*inch, 1.8*inch, 3.2*inch]
    ))
    story.append(Spacer(1, 8))
    story.append(Paragraph("Estimated Monthly Costs", s["h2"]))
    story.append(make_table(
        ["Scale", "Monthly Cost (USD)", "Configuration"],
        [
            ["Small", "$50 – $100", "t3.medium EC2, local MongoDB, S3"],
            ["Medium", "$150 – $300", "t3.large, ECS, Atlas M10"],
            ["Large", "$500+", "ECS cluster, Atlas M30+, CloudFront"],
        ],
        col_widths=[1*inch, 1.5*inch, 3.7*inch]
    ))
    story.append(PageBreak())

    # ─── 6. NGINX CONFIG ───
    story.append(Paragraph("6. Nginx Reverse Proxy Configuration", s["h1"]))
    story.append(code_block(
        "# /etc/nginx/sites-available/verifypro\n\n"
        "server {\n"
        "    listen 80;\n"
        "    server_name verify.yourdomain.com;\n"
        "    return 301 https://$server_name$request_uri;\n"
        "}\n\n"
        "server {\n"
        "    listen 443 ssl http2;\n"
        "    server_name verify.yourdomain.com;\n\n"
        "    ssl_certificate     /etc/letsencrypt/live/verify.yourdomain.com/fullchain.pem;\n"
        "    ssl_certificate_key /etc/letsencrypt/live/verify.yourdomain.com/privkey.pem;\n\n"
        "    # Security headers\n"
        "    add_header X-Frame-Options DENY;\n"
        "    add_header X-Content-Type-Options nosniff;\n"
        "    add_header Referrer-Policy strict-origin-when-cross-origin;\n\n"
        "    # Frontend (React static build)\n"
        "    location / {\n"
        "        root /var/www/verifypro;\n"
        "        try_files $uri $uri/ /index.html;\n"
        "        expires 1d;\n"
        "    }\n\n"
        "    # Backend API proxy\n"
        "    location /api/ {\n"
        "        proxy_pass http://127.0.0.1:8001/api/;\n"
        "        proxy_http_version 1.1;\n"
        "        proxy_set_header Host $host;\n"
        "        proxy_set_header X-Real-IP $remote_addr;\n"
        "        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;\n"
        "        proxy_set_header X-Forwarded-Proto $scheme;\n\n"
        "        # Timeout for AI image analysis (can take 30-60s)\n"
        "        proxy_read_timeout 120s;\n"
        "        proxy_connect_timeout 30s;\n"
        "        proxy_send_timeout 120s;\n\n"
        "        # File upload size (for product images)\n"
        "        client_max_body_size 50M;\n"
        "    }\n"
        "}", s
    ))
    story.append(code_block(
        "# Enable site and test\n"
        "sudo ln -sf /etc/nginx/sites-available/verifypro /etc/nginx/sites-enabled/\n"
        "sudo rm -f /etc/nginx/sites-enabled/default\n"
        "sudo nginx -t && sudo systemctl reload nginx", s
    ))
    story.append(PageBreak())

    # ─── 7. SSL ───
    story.append(Paragraph("7. SSL / HTTPS Setup (Let's Encrypt)", s["h1"]))
    story.append(code_block(
        "# Install certbot\n"
        "sudo apt install -y certbot python3-certbot-nginx\n\n"
        "# Obtain certificate (auto-configures Nginx)\n"
        "sudo certbot --nginx -d verify.yourdomain.com\n\n"
        "# Auto-renewal (runs every 12 hours automatically)\n"
        "sudo systemctl enable certbot.timer\n"
        "sudo systemctl start certbot.timer\n\n"
        "# Test renewal\n"
        "sudo certbot renew --dry-run", s
    ))
    story.append(Paragraph(
        "<b>Important:</b> httpOnly cookies require HTTPS. The app sets "
        "<font face='Courier'>Secure; SameSite=None</font> on auth cookies. "
        "Without HTTPS, authentication will NOT work in production.",
        s["warning"]
    ))

    # ─── 8. INITIALIZE DATA ───
    story.append(Paragraph("8. Initialize Application Data", s["h1"]))
    story.append(Paragraph(
        "After deployment, call the init endpoint to create default admin accounts:",
        s["body"]
    ))
    story.append(code_block(
        "# Create default admin users\n"
        "curl -X POST https://verify.yourdomain.com/api/init\n\n"
        "# Response:\n"
        "# {\"message\": \"Created 2 admin user(s)\", \"users\": [\n"
        "#   {\"email\": \"superadmin@axisindia.in\", \"role\": \"superadmin\"},\n"
        "#   {\"email\": \"admin@axisindia.in\", \"role\": \"admin\"}\n"
        "# ]}", s
    ))
    story.append(Paragraph("Default Credentials (Change After First Login)", s["h3"]))
    story.append(make_table(
        ["Role", "Email", "Default Password"],
        [
            ["Super Admin", "superadmin@axisindia.in", "admin123"],
            ["Admin", "admin@axisindia.in", "admin123"],
        ],
        col_widths=[1.5*inch, 2.5*inch, 2*inch]
    ))
    story.append(Paragraph(
        "<b>SECURITY:</b> Change these default passwords immediately after first login! "
        "The Super Admin can create additional users with custom credentials from the User Management page.",
        s["warning"]
    ))
    story.append(Spacer(1, 6))
    story.append(Paragraph("Optional: Seed Demo Data", s["h3"]))
    story.append(code_block(
        "# Load sample products, phases, steps for demo/testing\n"
        "curl -X POST https://verify.yourdomain.com/api/seed", s
    ))
    story.append(PageBreak())

    # ─── 9. MONITORING ───
    story.append(Paragraph("9. Monitoring &amp; Logs", s["h1"]))

    story.append(Paragraph("Backend Logs", s["h2"]))
    story.append(code_block(
        "# View live backend logs\n"
        "sudo journalctl -u verifypro-backend -f\n\n"
        "# View last 100 lines\n"
        "sudo journalctl -u verifypro-backend -n 100\n\n"
        "# Check service status\n"
        "sudo systemctl status verifypro-backend", s
    ))

    story.append(Paragraph("Built-in NOC Dashboard", s["h2"]))
    story.append(Paragraph(
        "The application includes a real-time NOC Dashboard accessible to Super Admins at "
        "<font face='Courier'>/admin/noc</font>. It shows AI analysis times, operation logs, "
        "and system health metrics. Use this for monitoring without SSH access.",
        s["body"]
    ))

    story.append(Paragraph("Performance Logging", s["h2"]))
    story.append(Paragraph(
        "The backend automatically logs AI analysis duration for each verification step. "
        "Any analysis exceeding 30 seconds is flagged in the operation logs with a "
        "SLOW_ANALYSIS warning. These logs are visible in the NOC Dashboard.",
        s["body"]
    ))

    # ─── 10. BACKUP ───
    story.append(Paragraph("10. Backup &amp; Recovery", s["h1"]))
    story.append(code_block(
        "# Daily MongoDB backup (add to crontab)\n"
        "mongodump --db verifypro_production --out /backups/mongodb/$(date +%Y%m%d)\n\n"
        "# Crontab entry (daily at 2 AM)\n"
        "0 2 * * * mongodump --db verifypro_production --out /backups/mongodb/$(date +\\%Y\\%m\\%d)\n\n"
        "# Restore from backup\n"
        "mongorestore --db verifypro_production /backups/mongodb/20260101/verifypro_production/", s
    ))
    story.append(PageBreak())

    # ─── 11. SECURITY ───
    story.append(Paragraph("11. Security Hardening Checklist", s["h1"]))

    checklist = [
        ("Change default passwords", "Change superadmin and admin passwords after first login"),
        ("Generate strong JWT secret", "Run: openssl rand -hex 32"),
        ("Enable HTTPS", "Required for httpOnly cookies to work"),
        ("Configure UFW firewall", "Only allow ports 22, 80, 443"),
        ("Enable MongoDB auth", "Create DB user, update MONGO_URL with credentials"),
        ("Set up fail2ban", "Protect SSH and Nginx from brute force"),
        ("Rate limiting in Nginx", "Add limit_req_zone for /api/auth/* endpoints"),
        ("Log rotation", "Configure logrotate for application logs"),
        ("Regular updates", "Keep OS, Node.js, Python, MongoDB updated"),
        ("Restrict Gemini API key", "In Google Cloud Console, restrict to your server IP"),
    ]
    for title, desc in checklist:
        story.append(Paragraph(f"<b>[ ] {title}</b> — {desc}", s["bullet"]))

    story.append(Paragraph("Firewall Setup", s["h2"]))
    story.append(code_block(
        "sudo ufw default deny incoming\n"
        "sudo ufw default allow outgoing\n"
        "sudo ufw allow 22/tcp    # SSH\n"
        "sudo ufw allow 80/tcp    # HTTP\n"
        "sudo ufw allow 443/tcp   # HTTPS\n"
        "sudo ufw enable", s
    ))

    # ─── 12. TROUBLESHOOTING ───
    story.append(Paragraph("12. Troubleshooting", s["h1"]))
    story.append(make_table(
        ["Symptom", "Cause", "Solution"],
        [
            [
                "Login returns CORS error",
                "Frontend calling a different domain than the backend",
                "Ensure Nginx proxies /api/* to backend. Frontend auto-detects origin."
            ],
            [
                "Cookies not being set",
                "Not using HTTPS",
                "httpOnly Secure cookies require HTTPS. Set up SSL first."
            ],
            [
                "AI analysis times out",
                "Large images or slow network",
                "Client-side compression is built-in. Check Nginx proxy_read_timeout (120s)."
            ],
            [
                "502 Bad Gateway",
                "Backend not running",
                "Check: sudo systemctl status verifypro-backend"
            ],
            [
                "MongoDB connection failed",
                "Wrong MONGO_URL or service down",
                "Verify: sudo systemctl status mongod and check .env"
            ],
            [
                "Gemini API errors",
                "Invalid or expired API key",
                "Verify GEMINI_API_KEY in .env. Test: curl the /api/health endpoint."
            ],
        ],
        col_widths=[1.5*inch, 1.5*inch, 3.2*inch]
    ))

    story.append(Spacer(1, 0.5 * inch))
    story.append(Paragraph(
        "For additional support: <b>support@axisindia.in</b>",
        ParagraphStyle("footer", fontSize=10, alignment=TA_CENTER, textColor=ACCENT)
    ))

    # ─── BUILD PDF ───
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    doc = SimpleDocTemplate(
        OUTPUT_PATH, pagesize=A4,
        rightMargin=40, leftMargin=40,
        topMargin=50, bottomMargin=50,
        title="AxisIndia VerifyPro - Deployment Guide",
        author="AxisIndia Engineering"
    )
    doc.build(story)
    print(f"PDF generated: {OUTPUT_PATH}")
    print(f"Size: {os.path.getsize(OUTPUT_PATH) / 1024:.1f} KB")


if __name__ == "__main__":
    build_pdf()
