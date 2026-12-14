# SignAdapt — Experiment Log

> Records measured experiments, verification baselines, and model evaluations. No ML model training or dataset indexing has been conducted yet (scheduled for Phase 4).

## 2026-12-14 — Phase 3 API & Integration Verification Baseline

- **Scope:** FastAPI backend (`127.0.0.1:8000`) + React/Vite frontend service layer (`TranslationHubPage.jsx`, `api.js`).
- **Automated Backend Suite (`pytest -v`):** `10 passed` in `0.83s` (TestClient + mocked RSA-2048/JWKS for Auth0 JWT verification).
- **Live Server Probe (`uvicorn app.main:app --host 127.0.0.1 --port 8000`):**
  - `GET /health` → `200 ok`
  - `GET /api/v1/models/status` → `200 partial` (`tts: client_only`, ML/ASR/avatar/catalog `unavailable`)
  - `POST /api/v1/text` (guest, `"I do not need 2 tickets?"`) → `200`, `processed_text == "I do not need 2 tickets?"`
  - `POST /api/v1/text` (blank whitespace) → `422 validation_error`
  - `POST /api/v1/sign` → `503 sign_model_unavailable`
  - `GET /api/v1/auth/me` (unconfigured Auth0) → `503 auth_not_configured`
- **Frontend API Client Suite (`node --test tests/api.test.mjs`):** `3 passed` (trusted origin token gating, `FormData` boundary preservation, backend offline, timeout, and `AbortController` cancellation).
- **Frontend Production Build (`npm run build`):** Built `51` modules in `1.40s`.
- **Limitations:** Live Auth0 Universal Login token exchange was not executed because real Auth0 tenant credentials are not configured in local `.env` files.
