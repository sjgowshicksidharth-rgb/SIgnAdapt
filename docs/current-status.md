# SignAdapt — Current Implementation Status

**Last Updated:** 2026-12-15  
**Phase:** Phase 4E — Video Upload and Camera Recognition Complete

---

## Current State

### Backend (`SIgnAdapt/backend`)
- **Status:** **Implemented and verified locally on `127.0.0.1:8000`** (Phases 3, 4B, & 4E)
- **Sign Recognition Service (`backend/app/services/recognition_service.py` & `POST /api/v1/sign`):**
  - Loads the verified Stage 4D `isl_pilot_v1:transformer` checkpoint once on CPU (`torch==2.15.0`) and verifies `extractor_version == "holistic_v1_374d"`, `feature_schema_version == "1.0.0"`, vocabulary size, and MediaPipe `holistic_landmarker.task`.
  - Validates upload size (`<= 50 MB`), format (`.mp4`, `.mov`, `.avi`, `.webm`), decodability, duration (`0.35s`–`20s`), hand/pose visibility, and tracked hand motion (`motion_score`), deleting temporary files in `finally:` without retaining or logging recordings.
  - Returns structured `status` (`recognized`, `uncertain`, `insufficient_motion`, `low_visibility`), `phrase_id`, `english_caption`, `model_version`, `raw_softmax_score`, `rejection_validated: false`, and separate `timing` (`preprocessing_ms`, `model_inference_ms`, `end_to_end_ms`).
  - `GET /api/v1/models/status` reports `recognition: ready` when artifacts are valid and `unavailable` (`503` on `/api/v1/sign`) when missing.
- **Verification:** `pytest -v` passed **16/16** tests (including missing checkpoint `503`, unsupported format `400`, empty/damaged `422`, synthetic dark-video `low_visibility`, and real held-out video backend-vs-CLI prediction parity). Live Uvicorn probe on `127.0.0.1:8000` verified `POST /api/v1/sign` on a held-out `"are you free today"` video (`model_inference_ms: 4.909 ms`, `end_to_end_ms: 2758.777 ms`).

### Frontend (`SIgnAdapt/frontend`)
- **Status:** **Wired to `/api/v1/sign` with upload and explicit camera capture; production build passing**
- `signService.js` uploads `File` or camera `Blob` via `FormData` with filename preservation and `AbortSignal` cancellation.
- `TranslationHubPage.jsx` (`sign-to-text` mode):
  - Explicit **Start Camera** -> live `<video>` preview -> **Start Recording** (`MediaRecorder`) -> **Stop & Recognize** + **Upload Video** + **Cancel**, with no automatic camera activation and full track release on mode switch/unmount.
  - Displays **Model prediction** with supported 10-phrase vocabulary, uncalibrated score note, `rejection_validated: false` notice, timing breakdown, and retry prompts; withholds `uncertain` / `insufficient_motion` / `low_visibility` results from automatic speech and avatar output.
- **Verification:** `node --test tests/api.test.mjs tests/signService.test.mjs` passed **4/4** tests (mocked `fetch` / `Blob` simulation); `npm run build` succeeded (`51` modules in `1.40s`).

### ML & Data (`SIgnAdapt/ml`, `SIgnAdapt/data`, `SIgnAdapt/artifacts`)
- Stage 4A audit, Stage 4B 10-phrase pilot catalog, Stage 4C `374`-dim holistic landmark extraction + `recording-disjoint` splits, and Stage 4D `isl_pilot_v1:transformer` checkpoint remain intact (`ml/` `pytest`: **9/9** passed).

---

## Next Steps
Proceed to Phase 5 (Interactive Learning / Practice Mode integration, ASR/TTS providers, or expanded ISL dataset & out-of-vocabulary negative data collection).
