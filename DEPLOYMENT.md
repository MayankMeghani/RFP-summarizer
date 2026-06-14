# AxisIndia VerifyPro - Deployment Guide

## Overview

AxisIndia VerifyPro is a full-stack application with the following components:

| Component | Technology | Default Port |
|-----------|------------|--------------|
| Frontend | React 18 | 3000 |
| Backend | FastAPI (Python) | 8001 |
| Database | MongoDB | 27017 |
| AI Engine | Google Gemini Vision | External API |

---

## Directory Structure

```
verifypro/
├── backend/
│   ├── server.py          # Main FastAPI application
│   ├── generate_docs.py   # Technical docs generator
│   ├── requirements.txt   # Python dependencies
│   ├── .env              # Environment variables (TEMPLATE)
│   └── static/           # Generated files (PDFs)
│
├── frontend/
│   ├── src/
│   │   ├── pages/        # React page components
│   │   ├── components/   # Reusable UI components
│   │   └── App.js        # Main app router
│   ├── public/
│   │   └── index.html    # HTML template
│   ├── package.json      # Node dependencies
│   └── .env              # Frontend environment
│
└── DEPLOYMENT.md         # This file
```

---

## Server Deployment Options

### Option A: Single Server (Small Scale)
**Best for:** < 100 users, testing/staging

```
┌─────────────────────────────────────────┐
│           SINGLE SERVER (EC2/VM)        │
│                                         │
│  ┌─────────┐  ┌─────────┐  ┌─────────┐ │
│  │ Nginx   │  │ Backend │  │ MongoDB │ │
│  │  :80    │→ │  :8001  │→ │ :27017  │ │
│  │ :443    │  │         │  │         │ │
│  └─────────┘  └─────────┘  └─────────┘ │
│       ↓                                 │
│  ┌─────────┐                           │
│  │Frontend │                           │
│  │ (built) │                           │
│  └─────────┘                           │
└─────────────────────────────────────────┘
```

**Recommended:** AWS EC2 t3.medium or higher

---

### Option B: Distributed (Production Scale)
**Best for:** 100+ users, high availability

```
                    ┌─────────────────┐
                    │   CloudFront    │
                    │   (CDN/SSL)     │
                    └────────┬────────┘
                             │
         ┌───────────────────┼───────────────────┐
         │                   │                   │
         ▼                   ▼                   ▼
┌─────────────────┐ ┌─────────────────┐ ┌─────────────────┐
│   S3 Bucket     │ │ Load Balancer   │ │  MongoDB Atlas  │
│   (Frontend)    │ │   (ALB)         │ │  (Database)     │
│                 │ │                 │ │                 │
│ - React build   │ │ /api/* routing  │ │ - Managed       │
│ - Static files  │ └────────┬────────┘ │ - Auto-backup   │
└─────────────────┘          │          │ - Scalable      │
                             ▼          └─────────────────┘
                    ┌─────────────────┐          │
                    │   ECS Fargate   │          │
                    │   (Backend)     │◄─────────┘
                    │                 │
                    │ - FastAPI       │
                    │ - Auto-scaling  │
                    └─────────────────┘
                             │
                             ▼
                    ┌─────────────────┐
                    │  Gemini API     │
                    │  (External)     │
                    └─────────────────┘
```

---

## Deployment Instructions

### Step 1: Prerequisites

```bash
# Server requirements
- Ubuntu 22.04 LTS (recommended)
- 2+ CPU cores
- 4GB+ RAM
- 20GB+ storage

# Required software
- Node.js 18+
- Python 3.11+
- MongoDB 6.0+
- Nginx (for reverse proxy)
```

### Step 2: Get Gemini API Key

1. Go to https://makersuite.google.com/app/apikey
2. Create a new API key
3. Copy the key for later use

### Step 3: Backend Deployment

```bash
# Clone repository
cd /opt
git clone <your-repo-url> verifypro
cd verifypro/backend

# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Configure environment
cp .env.example .env
nano .env
```

**Backend .env configuration:**
```env
MONGO_URL=mongodb://localhost:27017
DB_NAME=verifypro_production
GEMINI_API_KEY=your-actual-gemini-api-key
JWT_SECRET_KEY=generate-a-secure-random-string-here
FRONTEND_URL=https://verifypro.yourdomain.com
```

```bash
# Start with Gunicorn (production)
pip install gunicorn
gunicorn server:app -w 4 -k uvicorn.workers.UvicornWorker -b 0.0.0.0:8001

# Or use systemd service (recommended)
sudo nano /etc/systemd/system/verifypro-backend.service
```

**Systemd service file:**
```ini
[Unit]
Description=VerifyPro Backend
After=network.target mongodb.service

[Service]
User=www-data
WorkingDirectory=/opt/verifypro/backend
Environment="PATH=/opt/verifypro/backend/venv/bin"
ExecStart=/opt/verifypro/backend/venv/bin/gunicorn server:app -w 4 -k uvicorn.workers.UvicornWorker -b 0.0.0.0:8001
Restart=always

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable verifypro-backend
sudo systemctl start verifypro-backend
```

### Step 4: Frontend Deployment

```bash
cd /opt/verifypro/frontend

# Install dependencies
npm install

# Configure environment
echo "REACT_APP_BACKEND_URL=https://verifypro.yourdomain.com" > .env

# Build production bundle
npm run build

# Copy to web server
sudo cp -r build/* /var/www/verifypro/
```

### Step 5: Nginx Configuration

```nginx
# /etc/nginx/sites-available/verifypro

server {
    listen 80;
    server_name verifypro.yourdomain.com;
    return 301 https://$server_name$request_uri;
}

server {
    listen 443 ssl;
    server_name verifypro.yourdomain.com;

    ssl_certificate /etc/ssl/certs/your-cert.pem;
    ssl_certificate_key /etc/ssl/private/your-key.pem;

    # Frontend (React)
    location / {
        root /var/www/verifypro;
        try_files $uri $uri/ /index.html;
    }

    # Backend API
    location /api/ {
        proxy_pass http://127.0.0.1:8001/api/;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection 'upgrade';
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_cache_bypass $http_upgrade;
        
        # Increase timeout for AI analysis
        proxy_read_timeout 120s;
        proxy_connect_timeout 120s;
    }
}
```

```bash
sudo ln -s /etc/nginx/sites-available/verifypro /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl reload nginx
```

### Step 6: MongoDB Setup

```bash
# Install MongoDB
wget -qO - https://www.mongodb.org/static/pgp/server-6.0.asc | sudo apt-key add -
echo "deb [ arch=amd64,arm64 ] https://repo.mongodb.org/apt/ubuntu jammy/mongodb-org/6.0 multiverse" | sudo tee /etc/apt/sources.list.d/mongodb-org-6.0.list
sudo apt update
sudo apt install -y mongodb-org

# Start MongoDB
sudo systemctl enable mongod
sudo systemctl start mongod

# Create database user (optional but recommended)
mongosh
> use verifypro_production
> db.createUser({user: "verifypro", pwd: "secure-password", roles: ["readWrite"]})
```

### Step 7: Initialize Default Users

```bash
# Create admin accounts
curl -X POST https://verifypro.yourdomain.com/api/auth/register \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Super Admin",
    "email": "superadmin@axisindia.in",
    "password": "change-this-password",
    "role": "superadmin"
  }'
```

---

## AWS Specific Deployment

### Using AWS Services

| Component | AWS Service | Configuration |
|-----------|-------------|---------------|
| Frontend | S3 + CloudFront | Static website hosting |
| Backend | ECS Fargate | Container service |
| Database | MongoDB Atlas | Or DocumentDB |
| SSL | ACM | Free certificates |
| DNS | Route 53 | Domain management |

### Estimated AWS Costs

| Scale | Monthly Cost | Configuration |
|-------|--------------|---------------|
| Small | $50-100 | t3.medium, 20GB EBS |
| Medium | $150-300 | t3.large, ECS, Atlas M10 |
| Large | $500+ | ECS cluster, Atlas M30+ |

---

## Environment Variables Reference

### Backend (.env)

| Variable | Required | Description |
|----------|----------|-------------|
| MONGO_URL | Yes | MongoDB connection string |
| DB_NAME | Yes | Database name |
| GEMINI_API_KEY | Yes | Google Gemini API key |
| JWT_SECRET_KEY | Yes | Secret for JWT tokens |
| FRONTEND_URL | No | Frontend URL for QR codes |
| CORS_ORIGINS | No | Allowed CORS origins |

### Frontend (.env)

| Variable | Required | Description |
|----------|----------|-------------|
| REACT_APP_BACKEND_URL | Yes | Backend API URL |

---

## Security Checklist

- [ ] Change default JWT_SECRET_KEY
- [ ] Use HTTPS in production
- [ ] Set up MongoDB authentication
- [ ] Configure firewall (UFW)
- [ ] Enable rate limiting in Nginx
- [ ] Set up log rotation
- [ ] Configure backup for MongoDB

---

## Support

For deployment assistance, contact: support@axisindia.in
