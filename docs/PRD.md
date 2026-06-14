# VerifyPro Axis — Product Requirements Document (PRD)

**Product:** VerifyPro Axis — AI-Powered Industrial Quality Control Platform
**Company:** AxisIndia
**Version:** 1.0
**Date:** April 30, 2026
**URL:** https://verify.fluvina.com

---

## 1. Executive Summary

VerifyPro Axis is a web-based quality control platform that uses AI-powered visual verification to inspect assembled industrial products (water analyzers, gas analyzers, pressure analyzers). QC engineers photograph each assembly step on their phone, and Google Gemini Vision AI analyzes the image against reference standards to pass or fail each step — replacing manual visual inspection with documented, consistent, AI-assisted verification.

**Key Value Proposition:**
- Replaces subjective human judgment with AI-consistent verification
- Creates a complete audit trail with photos, AI analysis, and timestamps
- Reduces QC time from 60+ minutes to ~15-20 minutes per unit
- Identifies systemic assembly issues through failure trend analytics

---

## 2. Target Users

| Role | User | What They Do |
|------|------|-------------|
| **QC Engineer** | Factory floor technician | Photographs each assembly step, reviews AI results, manually overrides when needed |
| **Admin** | QC Manager / Production Lead | Configures products, verification steps, reference images, tolerance settings, manages users |
| **Super Admin** | Plant Manager / IT | Full access including operation logs, NOC dashboard, system configuration |

---

## 3. Product Architecture

```
┌──────────────────────────────────────────────────────────────┐
│                      QC Engineer (Phone)                      │
│  Capture Photo → Image Quality Check → Submit → AI Analysis  │
└────────────────────────┬─────────────────────────────────────┘
                         │
                    HTTPS/REST API
                         │
┌────────────────────────┼─────────────────────────────────────┐
│                   FastAPI Backend                             │
│                                                               │
│  Auth (JWT) → Image Processing → Gemini AI → MongoDB         │
│                                                               │
│  Features:                                                    │
│  • Background AI analysis (non-blocking)                      │
│  • Auto-retry on AI failure                                   │
│  • Image preprocessing (rotate, brightness, sharpen)          │
│  • GridFS binary image storage                                │
│  • Per-product tolerance configuration                        │
└──────────────────────────────────────────────────────────────┘
                         │
              ┌──────────┼──────────┐
              │          │          │
         MongoDB    Google      GridFS
         (data)    Gemini AI   (images)
```

**Tech Stack:**
- Frontend: React 19, TailwindCSS, shadcn/ui, Recharts
- Backend: Python FastAPI, Motor (async MongoDB)
- AI: Google Gemini 2.0 Flash Vision API
- Database: MongoDB with GridFS for image storage
- Auth: JWT (HS256) + httpOnly cookies

---

## 4. Core Features

### 4.1 Product & Step Configuration (Admin)

**Product Types** — Categories like Water Analyzer, Gas Analyzer
- Each product type has default sensor options and power options

**Products** — Specific product models (e.g., Water Quality Analyzer WQA-3000)
- Linked to a product type
- **Tolerance Configuration** per product:
  - Defect Sensitivity: lenient / normal / strict
  - OCR Match Mode: presence / format_only / exact
  - Assembly Check: visual / strict
  - Flow Threshold (LPH)
  - 4-20mA Tolerance (mA)
  - Calibration Tolerance (%)
  - Custom Rules (free text)

**Phases** — Verification phases that organize steps
- Configuration & Physical Setup
- Precision Wiring
- Functional, Display & Data Sync

**Verification Steps** — 15 steps per product (configurable)
- Each step has: name, description, CV task type, pass criteria, expected values
- CV task types: Classification, OCR, Object Detection, Color Segmentation, Anomaly Detection, Luminance Analysis, Temporal Analysis, API Call

**Current 15 Steps (Water Analyzer WQA-3000):**

| # | Step | CV Task | What It Checks |
|---|------|---------|----------------|
| 1 | Arrangement of Components | Classification | Component layout matches diagram |
| 2 | Check Controller Number | OCR | Controller serial matches BOM |
| 3 | Chlorine Sensor | Object Detection | Sensor installed in flow cell (not held in hand) |
| 4 | Check Sensor Number | OCR | Sensor serial matches order |
| 5 | Check Tag Plate & Model | OCR | Tag plate fields match records |
| 6 | Check Wiring Connection | Color Segmentation | Wire colors, routing, termination |
| 7 | Display - Version, Date & Time | OCR | Firmware version, date within 7 days |
| 8 | Check 4-20mA Output | OCR | mA output for configured channels only |
| 9 | Power Supply Check | Luminance Analysis | Input/output voltage, power LEDs |
| 10 | Check RS485 | Object Detection | Cable connected + laptop shows no errors |
| 11 | Check Calibration Reading | OCR | Low/high readings for configured channels |
| 12 | Rotameter Functions | OCR | Flow reading must be above 20 LPH |
| 13 | Enclosure Front Body | Anomaly Detection | Permanent defects only (ignore dust) |
| 14 | Enclosure Outer Body | Anomaly Detection | Permanent defects only |
| 15 | Enclosure Right Body | Anomaly Detection | Permanent defects only |

### 4.2 AI Finetuning (Admin)

**Reference Image Management:**
- Upload positive examples (correct assembly) and negative examples (defects)
- Single upload with label, description, positive/negative toggle
- Bulk upload with label prefix, type, and description
- Images auto-preprocessed: EXIF rotation, brightness correction, contrast boost, sharpening
- Lazy-loading gallery with GridFS backend
- Reference image version history (who added/removed, when)

**AI Prompt System:**
- 8 critical rules in system prompt (orientation tolerance, dust vs defect, single-channel, assembly context, date handling, OCR behavior, negative example enforcement, numeric thresholds)
- Per-product tolerance configuration injected into prompt
- Sensor count context (single vs multi-channel)
- Structured comparison instructions for positive/negative examples

### 4.3 Verification Flow (QC Engineer)

**Test Session Creation:**
- Select product, enter serial number, sensor count, power supply type
- System initializes 15 pending steps

**Step-by-Step Verification:**
1. Capture photo via camera or upload from gallery
2. **Image quality check** (instant, client-side): blur, brightness, contrast
3. Optional: **crop image** to focus on relevant area
4. Click "Verify Step" → image submitted → AI analyzes in background
5. **Parallel flow**: UI auto-advances to next step, QC engineer can capture next photo while AI processes
6. AI result arrives as toast notification: "Step X: Passed" or "Step X: Failed"

**Manual Controls:**
- **Manual Accept**: Override AI to pass with comment
- **Manual Reject**: Override AI to fail with comment
- **Skip Step**: Mark step as not applicable with documented reason (counts as passed)
- **Re-verify**: Retake photo after fixing issue. Previous attempt saved to retry history

**AI Analysis:**
- Model: Google Gemini 2.0 Flash
- Auto-retry: 2 attempts with 2s delay
- Image resized to 800px before AI (speed optimization)
- Reference images resized to 512px, max 5 per step
- Response includes: status, confidence %, detected values, issues, reference comparison
- Gemini connection pre-warmed on server startup

### 4.4 Reports & Analytics

**Test Reports:**
- List all tests with date/status filters and pagination
- PDF download (summary or detailed with images)
- PDFs include QR code, digital signature hash, IST timestamps

**Analytics Dashboard:**
- Total tests, pass rate, passed/failed counts
- Tests over time (7-day trend chart)
- Performance by product (bar chart)
- Common failure points (top 10 failing steps)
- **Failure Trend Dashboard**: per-step pass/fail/warning/skip rates over 30 days
- **AI Confidence Distribution**: histogram of confidence scores, per-step averages, "needs more references" flags
- **Export to Excel**: 3-sheet XLSX (Test Summary, Step Details, Step Pass Rates)

**Comparison Reports:**
- Compare 2-10 test sessions side by side
- Step-by-step comparison with confidence scores
- PDF comparison report

### 4.5 User Management

- Three roles: Super Admin > Admin > QC Engineer
- QC Engineers see only their own test sessions
- Admins see all sessions, manage products/steps/users
- Super Admins access NOC dashboard and operation logs

### 4.6 NOC Dashboard (Super Admin)

- Operation logs: every API call with user, timing, status
- Step testing logs: detailed per-step metrics
- System health: MongoDB status, environment check

---

## 5. Performance Specifications

| Metric | Target | Current |
|--------|--------|---------|
| AI analysis per step | < 30 seconds | 15-30 seconds |
| Total test time (15 steps) | < 20 minutes | ~15-20 minutes (parallel) |
| Dashboard load | < 2 seconds | < 1 second |
| Image upload | < 3 seconds | 1-2 seconds |
| Gallery load (50 images) | < 1 second | < 0.5 seconds (lazy load) |
| Max image size | 5 MB | 5 MB enforced |

---

## 6. Security

- JWT authentication with httpOnly cookies
- bcrypt password hashing
- Role-based endpoint protection
- CORS restricted to configured origins
- Seed/init endpoints protected (blocked if admins exist)
- Image size validation (5MB limit)
- Operation audit logging

---

## 7. Data Model

**Collections:**
- `users` — accounts with roles
- `products` — product definitions with tolerance config
- `product_types` — product categories
- `phases` — verification phase groupings
- `verification_steps` — step definitions with CV tasks
- `step_reference_images` — reference image metadata (images in GridFS)
- `test_sessions` — test execution records with step results
- `parameters` — measurement parameter specs
- `system_settings` — compression settings
- `operation_logs` — API audit trail
- `ref_image_history` — reference image add/delete history

**Image Storage:**
- MongoDB GridFS for binary image storage
- Served via `/api/images/{id}` with 24h browser caching
- No base64 in documents — 95% smaller documents

---

## 8. API Endpoints (74 total)

| Category | Endpoints | Auth |
|----------|-----------|------|
| Auth | register, login, logout, /me | Public (register/login) |
| Users | list, create, update, delete | Admin |
| Product Types | CRUD (5) | Admin write, all read |
| Products | CRUD (5) | Admin write, all read |
| Phases | CRUD (5) | Admin write, all read |
| Steps | CRUD (5) | Admin write, all read |
| Parameters | CRUD (4) | Admin write, all read |
| Reference Images | add, list, get, delete, bulk, history | Admin write |
| Test Sessions | create, list, get, verify-step, complete, step-status | Authenticated |
| Manual Override | manual-override, skip-step | Authenticated |
| Analytics | dashboard, failure-trends, confidence-distribution, export-excel | Authenticated |
| Reports | PDF, comparison, comparison-PDF | Authenticated |
| Compression | get, update | Admin write |
| CV Templates | list, get | Authenticated |
| Operation Logs | list, stats, clear | Super Admin |
| Step Testing Logs | list, detail | Super Admin |
| Seed/Init | init, seed, update-steps, seed-phases | Admin/Protected |
| Images | serve from GridFS | Public (cached) |
| Health | system diagnostics | Public |

---

## 9. Future Roadmap

### Phase 2 (Next Quarter)
- CLIP embeddings for instant pre-screening (< 1 second for 60% of steps)
- MobileNet classifier for object detection steps
- Offline image capture with sync-on-reconnect (PWA)
- QR code scan to start test session

### Phase 3
- Multi-product batch testing mode
- Step dependency rules (auto-skip if prerequisite fails)
- Shift-based analytics (morning vs evening)
- Weekly summary email reports
- S3 image storage for distributed deployment

---

## 10. Success Metrics

| Metric | Target | Measurement |
|--------|--------|-------------|
| First-pass yield | > 80% | Tests passed on first attempt |
| AI accuracy | > 85% | Steps where AI agrees with human |
| Manual override rate | < 15% | Steps requiring human override |
| Test throughput | 15 units/day/engineer | Tests completed per QC engineer |
| Defect escape rate | < 2% | Defects missed by system |
