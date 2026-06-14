# VerifyPro Axis — Technical Guide & Onboarding

> A complete reference for developers joining the VerifyPro Axis project. Read this top to bottom before touching the code.

---

## 1. What This System Does

VerifyPro Axis is an industrial quality-control platform. QC engineers photograph each assembly step of a manufactured product (water analyzers, gas analyzers, etc.) on their phone. Google Gemini Vision analyzes each photo against reference standards and returns pass / fail / warning with a confidence score. Every result is stored with the photo, the AI reasoning, and a full audit trail.

**Stack at a glance:**

| Layer | Technology |
|-------|-----------|
| Frontend | React 19, TailwindCSS, shadcn/ui (Radix), Recharts |
| Backend | Python 3.11, FastAPI, Motor (async MongoDB driver) |
| Database | MongoDB |
| AI | Google Gemini Vision (`google.genai` SDK) |
| Image storage | DigitalOcean Spaces (S3-compatible) + base64 fallback |
| Auth | JWT (HS256) via Bearer header and httpOnly cookie |

---

## 2. Repository Layout

```
verifypro-axis/
├── backend/
│   ├── server.py              # The entire backend — ~3,800 lines, all routes
│   ├── pdf_builder.py         # PDF report generation (ReportLab)
│   ├── generate_docs.py       # Technical documentation PDF generator
│   ├── generate_deployment_pdf.py
│   ├── requirements.txt       # Python dependencies
│   ├── static/                # Generated PDFs
│   └── tests/                 # Integration tests (need live server + DB)
│
├── frontend/
│   ├── src/
│   │   ├── App.js             # Routing, AuthContext, API base URL, providers
│   │   ├── index.js           # React entry point
│   │   ├── pages/             # 16 page components (one per route)
│   │   ├── components/        # Shared + feature components
│   │   │   ├── ui/            # shadcn/ui primitives (button, card, dialog…)
│   │   │   ├── verification/  # Verification flow components
│   │   │   ├── finetuning/    # AI reference image components
│   │   │   ├── noc/           # NOC dashboard tabs
│   │   │   ├── steps/         # Step management components
│   │   │   ├── Layout.jsx     # App shell, sidebar, walkthrough mount
│   │   │   ├── ImageCropper.jsx
│   │   │   └── Walkthrough.jsx
│   │   ├── utils/             # imageCompression, imageQuality, CompressionContext, dateUtils
│   │   ├── hooks/             # use-toast
│   │   └── lib/               # utils (cn helper for Tailwind)
│   ├── package.json
│   ├── craco.config.js        # Build config override (CRA + Craco)
│   └── tailwind.config.js
│
├── docs/                      # PRD, demo deck, custom rules guide, this file
├── tests/                     # Top-level test helpers
├── test_live_server.py        # End-to-end test against a deployed server
├── DEPLOYMENT.md              # Deployment runbook
└── README.md
```

The most important thing to understand: **the entire backend lives in one file, `backend/server.py`.** It is large but organized into clearly commented sections. Use your editor's symbol outline to navigate it.

---

## 3. Backend Deep Dive (`server.py`)

### 3.1 Startup sequence (top of the file)

1. Load environment variables from `backend/.env` via `python-dotenv`.
2. Connect to MongoDB: `client = AsyncIOMotorClient(MONGO_URL)`, `db = client[DB_NAME]`.
3. Read JWT config (`JWT_SECRET`, `JWT_ALGORITHM = "HS256"`, `JWT_EXPIRATION_HOURS = 24`).
4. Read `GEMINI_MODEL` (default `gemini-flash-latest`).
5. Set up S3 client lazily (`_get_s3()` — only initialized on first use).
6. Create the FastAPI app and an `APIRouter(prefix="/api")`.
7. On `@app.on_event("startup")`: verify DB access, auto-detect the authorized database if the configured one is not reachable, and pre-warm the Gemini connection so the first real request is fast.
8. At the bottom: `app.include_router(api_router)` and add CORS middleware.

### 3.2 Authentication

- **Login** (`POST /api/auth/login`) verifies the bcrypt password hash, issues a JWT, and sets it both as a Bearer token in the response and as an httpOnly cookie (`access_token`).
- **`get_current_user`** dependency reads the token from the Bearer header first, then the cookie, decodes the JWT, and loads the user from MongoDB.
- **`require_admin`** allows roles `admin` and `superadmin`.
- **`require_superadmin`** allows only `superadmin`.
- Three roles, in increasing power: `quality_engineer` → `admin` → `superadmin`.
- Quality engineers only see their own test sessions. Admins and superadmins see all.

### 3.3 Data models (Pydantic)

Defined near the top of `server.py`. The important ones:

| Model | Purpose |
|-------|---------|
| `UserCreate`, `UserLogin`, `UserResponse` | Auth + user management |
| `ProductTypeCreate/Response` | Product categories (Water Analyzer, etc.) |
| `ProductCreate/Response` | Individual products, includes `tolerance_config` |
| `PhaseCreate/Response` | Verification phase groupings |
| `VerificationStepCreate/Response` | A single QC step (name, cv_task, pass_criteria, expected_values) |
| `ParameterCreate/Response` | Measurement parameter specs |
| `TestSessionCreate`, `StepResultCreate`, `TestSessionResponse` | The verification run |
| `ManualOverride`, `StepSkip`, `ReAnalyzeRequest` | Manual QC controls |
| `CompressionSettings` | Image compression config |
| `ComparisonReportRequest` | Multi-test comparison |
| `AnalyticsResponse` | Dashboard analytics |

### 3.4 API endpoints (76 total)

Grouped by section. All are prefixed with `/api`.

**Auth** — `register`, `login`, `logout`, `me`

**Users** (admin) — list, create, update, delete

**CV Templates** — list all 12 CV task types, get one

**Operation Logs** (superadmin) — list, stats, clear

**Step Testing Logs** (superadmin) — list, per-test detail

**Reference Images / Finetuning** (admin write) — add, list, get one, delete, history, bulk finetune upload

**Product Types / Phases / Products / Steps / Parameters** — standard CRUD (admin for writes, any authenticated user for reads)

**Compression Settings** — get, update

**Test Sessions** — create, list, get one, **verify-step** (the core AI flow), step-status (polling), re-analyze, manual-override, skip-step, complete

**Analytics** — dashboard summary, failure-trends, retry-history, confidence-distribution, export-excel

**Reports** — PDF report, compare (JSON), compare PDF

**Seed / Init** — `init` (creates default admins, blocked if admins exist), `seed` (full demo data), `update-steps` (admin-only, refreshes step definitions in place), `seed-phases`

**Documentation** — technical PDF, deployment PDF, demo deck

**System** — `/`, `/health` (diagnostics: MongoDB status, env vars, available databases)

**Images** — served from S3 CDN URLs; base64 is the fallback stored in documents

### 3.5 The core verification flow

This is the heart of the system. Read these functions carefully:

1. **`POST /api/tests`** — creates a session with one `step_result` per product step, all `status: "pending"`.

2. **`POST /api/tests/{id}/verify-step`** — accepts a base64 image:
   - Validates size (max 5 MB → 413 if too large).
   - Saves the previous attempt to `retry_history` if this is a re-verification.
   - Uploads the image to S3 (`captures/{test_id}/{step_id}.jpg`), keeps base64 as fallback.
   - Marks the step `status: "analyzing"` and returns immediately.
   - Kicks off `_run_ai_analysis_background` as a FastAPI `BackgroundTask`.

3. **`_run_ai_analysis_background`** — runs Gemini analysis with up to 2 retries:
   - Loads up to 5 reference images for the step.
   - Injects sensor-count context and the product's `tolerance_config` into the prompt.
   - Calls `analyze_image_with_ai`.
   - Writes the result back with an **atomic MongoDB positional update** (`step_results.$.status` etc.) to avoid race conditions when steps are verified in parallel.
   - Recalculates session progress and final status.

4. **`GET /api/tests/{id}/step-status/{step_id}`** — the frontend polls this every 2 seconds until status changes from `analyzing`.

5. **`POST /api/tests/{id}/complete`** — finalizes the session as `passed` or `failed`.

**Parallel verification:** the frontend does not block on each step. It submits a photo, immediately advances to the next step, and shows the AI result as a toast notification when it arrives.

### 3.6 The AI layer

- **`_build_analysis_prompt`** assembles the prompt: a system message with 10 critical rules (orientation tolerance, dust-vs-defect, single-channel handling, numeric thresholds, negative-example enforcement, assembly context, date tolerance, OCR behaviour, loose-connection detection, detail inspection), the step description, pass criteria, expected values, channel configuration, product tolerance config, and reference images labelled positive/negative.
- **`_prepare_images`** decodes the test image and reference images, auto-rotates via EXIF, resizes (test → 800px, references → 512px) for speed, and returns them.
- **`analyze_image_with_ai`** sends prompt + images to Gemini. It tries the new `google.genai` SDK first and falls back to the legacy `google.generativeai` SDK if needed.
- **`_parse_ai_response`** extracts the JSON block from Gemini's response (handles markdown code fences) into a structured result: status, confidence, detected_values, issues, summary, reference_comparison.

### 3.7 Image storage

- Each captured/reference image is uploaded to DigitalOcean Spaces and the public CDN URL is stored on the document (`captured_image_url`, `image_url`).
- base64 is also kept on the document as a fallback so images are never lost if S3 is unavailable.
- Helper functions: `_get_s3()`, `upload_to_s3()`, `upload_base64_to_s3()`.

### 3.8 PDF reports (`pdf_builder.py`)

Separate module used by the report endpoints. Builds a ReportLab document: header with logo, title and status, product info, summary table, per-step details with images, QR code, digital signature hash. The endpoint `GET /api/tests/{id}/report/pdf?include_images=true|false` calls it.

---

## 4. Database (MongoDB)

No fixed schema (MongoDB is document-based), but these collections are used:

| Collection | Holds |
|------------|-------|
| `users` | Accounts, bcrypt password hashes, roles |
| `product_types` | Product categories |
| `products` | Products + `tolerance_config` |
| `phases` | Verification phase groupings |
| `verification_steps` | Step definitions (name, cv_task, pass_criteria, expected_values) |
| `step_reference_images` | Reference images for AI finetuning |
| `ref_image_history` | Audit log of reference image add/delete |
| `test_sessions` | Verification runs + nested `step_results` |
| `parameters` | Measurement parameter specs |
| `system_settings` | Compression settings |
| `operation_logs` | API audit trail (for NOC dashboard) |

Documents are identified by a UUID string `id` field, not Mongo's `_id` (which is always excluded in queries with `{"_id": 0}`).

---

## 5. Frontend Deep Dive

### 5.1 Entry & routing (`App.js`)

- Defines `AuthContext` (user, token, login, logout) — use the `useAuth()` hook anywhere.
- API base URL: `process.env.REACT_APP_BACKEND_URL || window.location.origin`, then `+ "/api"`.
- Axios is configured with `withCredentials: true` so the auth cookie is sent automatically.
- Wraps the app in `CompressionProvider` (image compression settings) and the router.
- Routes are role-gated: `/admin/*` for admin/superadmin, `/tester/*` for quality engineers, `/login` public.

### 5.2 Pages (`src/pages/`)

| Page | Route area | Purpose |
|------|-----------|---------|
| `LoginPage` | `/login` | Authentication |
| `AdminDashboard` | `/admin` | Stats, recent tests, failure points |
| `TesterDashboard` | `/tester` | QC engineer's tests, start new test |
| `ProductTypesPage` | admin | Manage product categories |
| `ProductsPage` | admin | Manage products + tolerance config |
| `PhasesPage` | admin | Manage verification phases |
| `StepsPage` | admin | Manage verification steps |
| `ParametersPage` | admin | Manage measurement parameters |
| `FinetuningPage` | admin | Upload reference images, view history |
| `VerificationFlow` | tester | **The core test-running screen** |
| `TestReportsPage` | both | List tests, download PDFs |
| `AnalyticsPage` | admin | Charts, failure trends, confidence, Excel export |
| `ComparisonPage` | admin | Compare multiple tests |
| `NOCDashboard` | superadmin | Operation logs, step testing logs |
| `UserManagementPage` | admin | Manage user accounts |
| `HelpPage` | both | FAQs, walkthrough, guided help |

### 5.3 Key components

- **`Layout.jsx`** — app shell: sidebar navigation, dark mode toggle, mounts the walkthrough.
- **`Walkthrough.jsx`** — interactive guided tour. Auto-starts on first visit (tracked in `localStorage`), separate flows for admin and QC engineer, re-triggerable from the Help Center.
- **`ImageCropper.jsx`** — canvas-based crop tool used before submitting a photo.
- **`verification/StepVerificationPanel.jsx`** — the per-step UI: reference image, captured image, camera/upload, manual accept/reject/skip, re-analyze, crop, retry history.
- **`finetuning/ReferenceImageGallery.jsx`** — lazy-loading gallery of reference images.
- **`ui/`** — shadcn/ui primitives. Don't reinvent these; reuse them.

### 5.4 Utilities (`src/utils/`)

- **`imageCompression.js`** — compresses images client-side before upload.
- **`imageQuality.js`** — checks brightness, contrast, and blur (Laplacian variance) and warns the user before they submit a poor photo.
- **`CompressionContext.jsx`** — provides compression settings fetched from the backend.
- **`dateUtils.js`** — date formatting helpers.

### 5.5 Styling

TailwindCSS with the shadcn/ui design system. The `cn()` helper in `src/lib/utils.js` merges class names. Path alias `@/` maps to `src/` (configured in `craco.config.js` and `jsconfig.json`).

---

## 6. Environment Variables

### Backend (`backend/.env`)

```env
# Database
MONGO_URL=mongodb://localhost:27017
DB_NAME=verifypro_production

# AI
GEMINI_API_KEY=AIza...               # Google Gemini API key (must start with AIza)
GEMINI_MODEL=gemini-flash-latest      # optional, this is the default

# Auth
JWT_SECRET_KEY=<long-random-string>   # REQUIRED in production

# CORS & links
FRONTEND_URL=https://verify.yourdomain.com
CORS_ORIGINS=https://verify.yourdomain.com,http://localhost:3000

# Image storage (DigitalOcean Spaces / any S3-compatible)
S3_ENDPOINT=https://sgp1.digitaloceanspaces.com
S3_BUCKET=verify-pro
S3_ACCESS_KEY=...
S3_SECRET_KEY=...
S3_CDN_URL=https://verify-pro.sgp1.digitaloceanspaces.com
```

Notes:
- If `JWT_SECRET_KEY` is missing, the server logs a loud warning and falls back to an insecure dev secret. Always set it in production.
- If S3 keys are missing, image storage silently falls back to base64-in-document. The app still works.
- `GEMINI_API_KEY` must be valid; get one from Google AI Studio.

### Frontend

Set at **build time**:

```env
REACT_APP_BACKEND_URL=https://verify.yourdomain.com
```

If unset, the frontend talks to the same origin it is served from.

---

## 7. Local Setup From Scratch

### Prerequisites

- Python 3.11+
- Node.js 18+ (tested on 22)
- MongoDB 6.0+ running locally (or a connection string to a remote instance)
- A Google Gemini API key

### Backend

```bash
cd backend

# Create and activate a virtual environment
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Create the .env file (see section 6) — at minimum:
#   MONGO_URL, DB_NAME, GEMINI_API_KEY, JWT_SECRET_KEY

# Run the dev server
uvicorn server:app --host 0.0.0.0 --port 8001 --reload
```

The API is now at `http://localhost:8001/api`. Check `http://localhost:8001/api/health` to confirm everything is wired up.

**First-time data:** call `POST /api/seed` once to create demo users, a product, phases, 15 verification steps, and parameters. Default logins (password `admin123`):
- `superadmin@axisindia.in`
- `admin@axisindia.in`
- `test_qc@axisindia.in`

### Frontend

```bash
cd frontend

# Peer-dependency conflicts require legacy resolution; ajv@8 is needed for the build
npm install --legacy-peer-deps
npm install ajv@8 --legacy-peer-deps

# Point the frontend at your backend (optional for local same-origin)
echo "REACT_APP_BACKEND_URL=http://localhost:8001" > .env

# Dev server on port 3000
npm start

# Production build
npx craco build
```

---

## 8. Common Commands

```bash
# Backend dev server
cd backend && uvicorn server:app --host 0.0.0.0 --port 8001 --reload

# Run the full backend test suite (uses mongomock — no real DB needed)
python -m pytest backend/tests/test_verify_functionality.py -v

# Run one test class or test
python -m pytest backend/tests/test_verify_functionality.py::TestAuthentication -v

# Frontend dev server
cd frontend && npm start

# Frontend production build
cd frontend && npx craco build

# End-to-end test against a deployed server
python test_live_server.py
```

---

## 9. Testing

- **Primary suite:** `backend/tests/test_verify_functionality.py`. It patches Motor with `mongomock-motor` before importing `server`, then drives the API with FastAPI's `TestClient`. No real MongoDB or network is required.
- Users in tests are created through the real `/api/auth/register` endpoint to avoid async event-loop issues.
- AI-touching tests will be slow or time out locally because the Gemini call (and its retry delay) runs for real unless mocked — they pass against a live server with a valid key.
- The other files in `backend/tests/` are integration tests that need a running server and MongoDB.
- `test_live_server.py` runs 70+ checks against a deployed instance.

---

## 10. Deployment Overview

The recommended single-server layout (see `DEPLOYMENT.md` for the full runbook):

```
Nginx (:80/:443)  →  FastAPI/Gunicorn (:8001)  →  MongoDB (:27017)
                                              →  DigitalOcean Spaces (images)
                                              →  Google Gemini (AI)
```

Production backend command:

```bash
gunicorn server:app -w 4 -k uvicorn.workers.UvicornWorker -b 0.0.0.0:8001
```

Nginx serves the built frontend (`frontend/build/`) and proxies `/api/*` to port 8001. Increase the proxy read timeout (e.g. 120s) because AI analysis can take time.

After deploying new step definitions, call `POST /api/update-steps` (admin auth required) to refresh them in place without losing data.

---

## 11. Gotchas & Things To Know

1. **`server.py` uses `sr.get("ai_analysis")` which can be explicit `None`** (not `{}`) for unverified steps. Always use the `(x.get("ai_analysis") or {})` pattern before chaining `.get()`.
2. **Frontend install needs `--legacy-peer-deps`** because `react-day-picker` conflicts with React 19, and `ajv@8` must be installed separately for the Craco build to succeed.
3. **The legacy `google.generativeai` package is deprecated.** The code primarily uses the newer `google.genai` SDK and falls back to the old one. Model names matter — `gemini-flash-latest` works broadly; older `gemini-1.5-flash` may 404 on some keys.
4. **Image storage is dual-write:** S3 URL + base64. If you ever remove the base64 fallback, make sure the MongoDB user actually has S3/GridFS permissions first — a permissions gap previously caused silent image loss.
5. **Progress counts** must only count `pass / fail / warning / skipped` as completed — never `analyzing` or `pending`. This applies in both backend (`_calculate_session_progress`) and the frontend dashboards.
6. **Seed endpoints are guarded:** `/api/init` is blocked once admin users exist, and `/api/update-steps` requires admin auth.
7. **CORS** only allows origins explicitly listed in `CORS_ORIGINS`. There is no wildcard fallback in production.

---

## 12. Where To Start Reading

If you are new, read in this order:

1. This document.
2. `backend/server.py` — the verification flow section (`verify-step`, `_run_ai_analysis_background`, `analyze_image_with_ai`).
3. `frontend/src/pages/VerificationFlow.jsx` and `components/verification/StepVerificationPanel.jsx` — the core user experience.
4. `frontend/src/App.js` — routing and auth.
5. `docs/Custom_Rules_Guide.md` — how product-specific AI behaviour is configured.
6. `DEPLOYMENT.md` — how it runs in production.

Welcome aboard.
