# SignAdapt — Current Implementation Status

**Last Updated:** 2026-12-14  
**Phase:** Phase 4A — ISL Corpus Audit and Cleaning Complete

---

## Current State

### Backend (`SIgnAdapt/backend`)
- **Status:** **Implemented and verified locally on `127.0.0.1:8000`** (Phase 3)
- `GET /health`, `GET /api/v1/models/status`, `POST /api/v1/text`, `GET /api/v1/auth/me` (RS256 Auth0 JWT verification), and unavailable `503` stubs for `/api/v1/sign`, `/api/v1/voice`, `/api/v1/speech` implemented and tested (`pytest -v`: **10/10** passed).

### Frontend (`SIgnAdapt/frontend`)
- **Status:** **Wired to FastAPI backend; production build and API client tests passing** (Phase 3)
- `TranslationHubPage.jsx` wired to `/api/v1/models/status` and `/api/v1/text` with browser `speechSynthesis`, cancellation/stale-response protection, and truthful unavailable states (`node --test tests/api.test.mjs`: **3/3** passed; `npm run build` succeeded).

### ML & Data (`SIgnAdapt/ml`, `SIgnAdapt/data`) — Phase 4A
- **Status:** **Offline ISL-CSLRT corpus audit and cleaning CLI implemented and verified**
- **Environment:** Separate ML environment at `ml/.venv` (`Python 3.15.0`, `openpyxl 3.1.5`, `opencv-python-headless 5.1.0.95`, `numpy 2.5.5`, `pillow 13.0.0`, `pytest 9.2.0`), documented in [ml/requirements.txt](file:///C:/Users/sjgow/Desktop/SIgnAdapt-Minor%20project/SIgnAdapt/ml/requirements.txt).
- **Offline Audit CLI:** `ml/data_preparation/audit.py` (`python -m ml.data_preparation`), configured via `SIGNADAPT_DATASET_ROOT` (read-only corpus never modified).
- **Real Corpus Audit Results** (outputs written to git-ignored `data/processed/isl_cslrt_audit/`):
  - **Filesystem:** `687` sentence MP4s in `101` folders, `18,863` sentence JPGs in `97` folders, `1,036` word JPGs in `114` folders, `483` `Thumbs.db` files ignored.
  - **Metadata vs. Disk:** `101` gloss CSV rows, `492` workbook-listed videos (`492` matched), `195` unlisted videos on disk, `1` malformed workbook row (`ISL_CSLRT_Corpus details.xlsx` row 494: `('', '>>>')`), `51` sentence-frame path mismatches (all in `i am hungry/3/ i am hungry (N).jpg` due to a stray leading space after `3/`), and `3` word-frame comparison-key collisions (`TELL  (1..3).jpg` vs `TELL (1..3).jpg`).
  - **Aliases & Shared Glosses:** Detected folder `"which collegeschool are you from"` vs annotation `"which college school are you from"`, and shared gloss `WHAT YOU DO` across `"what are you doing"` and `"what do you do"` (distinct `phrase_id`s preserved).
  - **Media, Headers & Conflicts:** All `687` MP4s decodable (`492` `mp42`, `195` `isom`; headers do not establish signer identity, `known_signer: null`). Quarantined `4` cross-label SHA-256 conflict groups (`8` clips), excluded `1` same-label duplicate (`i like you i love you/love.MP4`), leaving `678` included clips.
  - **Rerun & Synthetic Tests:** Stable `clip_id`, `phrase_id`, and `group_id` verified across rerun on all `687` clips; synthetic fixture suite (`ml/data_preparation/tests/test_audit.py`) passed (`1 passed`).

---

## Next Steps
Proceed to Phase 4B: Signer/group-aware split design (`data/splits/`), MediaPipe/pose or frame feature extraction (`ml/features/`), and baseline ISL recognition training & evaluation (`ml/training/`, `ml/evaluation/`).
