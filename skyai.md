# SkyAI Project Standards

This file pins the SkyAI standards release this project follows, the
frameworks it uses, and its Project Map. `skyai install` reads the `yaml`
block below; Claude Code reads the whole file.

- Replace each `TBD` with this project's value, or run `/project-setup` in
  Claude Code to fill in what it can find. `TBD` means "not known yet":
  Claude asks instead of assuming.
- Delete a line if it does not apply to this project.
- Run `skyai install` after changing the `standards` or `frameworks`
  sections. Project Map changes take effect immediately.

```yaml
# ── Global standards ────────────────────────────────────────────────
standards:
  repo: https://SKYAITECH@dev.azure.com/SKYAITECH/SKYAI-CLAUDE-STANDARDS/_git/SKYAI-CLAUDE-STANDARDS # Central standards repo URL. Filled by `skyai init`; normally leave as is
  version: v1.1.0              # Standards release to follow, e.g. v1.0.0. Filled by `skyai init`; change it (or run `skyai upgrade`) to upgrade

# ── Frameworks used in this project ─────────────────────────────────
frameworks:                    # Remove any framework this project does not use
  fastapi:
    paths: backend             # Folder(s) with the fastapi code, comma-separated. Remove the line if it is the whole repo
  react:
    paths: frontend            # Folder(s) with the react code, comma-separated. Remove the line if it is the whole repo

# ── Project Map ─────────────────────────────────────────────────────
project:
  purpose: AI-powered industrial quality control platform for AxisIndia that guides shop-floor testers through step-by-step product verification using computer vision and OCR
  database: MongoDB (motor 3.3.1 / pymongo 4.5.0)
  ci: TBD                      # No CI configuration file found in the repository
  ci_config: TBD               # No CI configuration file found in the repository

paths:
  models: backend/models       # Pydantic models (product.py, step.py, test.py, user.py, report.py)
  migrations: TBD              # MongoDB is schemaless; no migration tool configured
  tests_backend: backend/tests # pytest test files (conftest.py + test_*.py)
  tests_frontend: TBD          # No frontend test files found (no *.test.* or __tests__)
  docs: docs                   # docs/ folder with PRD.md, TECHNICAL_GUIDE.md, Custom_Rules_Guide.md
  architecture_docs: docs/TECHNICAL_GUIDE.md
  schema_docs: TBD             # No dedicated schema document found
  api_docs: TBD                # No OpenAPI export or api_docs file found; FastAPI auto-generates at /docs at runtime
  adr: TBD                     # No ADR folder found
  changelog: TBD               # No CHANGELOG file found

commands:
  install: cd backend && pip install -r requirements.txt && cd ../frontend && npm install
  run: cd backend && uvicorn server:app --reload --port 8001  # dev; prod uses gunicorn (see DEPLOYMENT.md)
  test: cd backend && pytest tests/
  lint: cd backend && flake8 && mypy .  # flake8 and mypy are in requirements.txt
  migrate: TBD                 # No migration tool; MongoDB is schemaless
  build: cd frontend && npm run build

# ── Repository-specific rules ───────────────────────────────────────
rules:
  - backend/model/Debug/ is AI debug output written at runtime; never edit or commit it (covered by .gitignore)
  - backend/venv/ is the local virtualenv; never edit or commit it
  - frontend/src/components/ui/ contains shadcn/ui generated components; do not hand-edit them
```
