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

## 2026-12-14 — Phase 4A ISL-CSLRT Corpus Audit & Cleaning

- **Dataset:** ISL-CSLRT (Elakkiya R & Natarajan B, Mendeley Data V1, DOI `10.17632/kcmpdxky7p.1`, CC BY 4.0, `https://data.mendeley.com/datasets/kcmpdxky7p/1`).
- **Audit CLI:** `ml/data_preparation/audit.py` (`python -m ml.data_preparation`), read-only against `SIGNADAPT_DATASET_ROOT`.
- **Measured Real Corpus Counts (`data/processed/isl_cslrt_audit/`):**
  - `687` sentence MP4s in `101` folders (`492` listed in `ISL_CSLRT_Corpus details.xlsx` with `mp42` header; `195` unlisted with `isom` header); `0` undecodable videos.
  - `18,863` sentence JPGs in `97` folders; `1,036` word JPGs in `114` folders; `483` `Thumbs.db` ignored.
  - `51` sentence-frame path mismatches (all in `i am hungry/3/ i am hungry (N).jpg` due to a leading space after `3/`).
  - `1` malformed workbook row (`ISL_CSLRT_Corpus details.xlsx` row `494`: `('', '>>>')`).
  - `3` word-frame comparison-key collisions (`TELL  (1..3).jpg` vs `TELL (1..3).jpg`).
  - `4` cross-label SHA-256 conflict groups (`8` clips quarantined); `1` same-label duplicate group (`1` clip excluded); `678` clips included; `known_signer` = `null` for all clips.
  - `15,988` candidate alternate-encoding pairs flagged at `duration_tolerance_sec=0.25, mad_threshold=1.0` (heuristic screen; requires tighter thresholding or manual review before exclusion).
- **Verification:**
  - Synthetic fixture suite (`ml/data_preparation/tests/test_audit.py`): `1 passed`.
  - Real corpus rerun stability check: `clip_id`, `phrase_id`, and `group_id` identical across all `687` clips.
- **No model training was performed in this phase.**
