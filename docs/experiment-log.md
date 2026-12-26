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

## 2026-12-15 — Phase 4B Pilot Text-to-ISL Reference Video

- **Pilot Vocabulary (`ml/data_preparation/pilot_catalog.py` -> `data/processed/isl_cslrt_audit/pilot_catalog.json`):**
  - `10` candidate phrases selected (`1` workbook-linked `exact`, `decodable=True`, `review_status="included"`, H.264 MP4 clip per phrase): `are you free today`, `help me`, `how old are you`, `who are you`, `you are welcome`, `do not hurt me`, `how can i help you`, `comb your hair`, `you can do it`, `why are you angry`.
  - `60` additional variants recorded in `exclusions` (`additional_variant_not_selected_for_single_clip_pilot`).
  - All selected items marked `source_type: "human_dataset_reference"`, `review_state: "awaiting_isl_review"`, `reviewed_by: null`, `catalog_scope: "local_review_view"`.
- **Backend Verification:**
  - `pytest -v`: **13 passed** in `1.18s` (includes mocked Auth0 tests and Phase 4B fixture tests for `/api/v1/phrases`, whole-phrase lookup, negation preservation on `"do not help me"`, missing clip, path rejection, and `206`/`416` byte ranges).
  - Live Uvicorn probe against real `ISL_CSLRT_Corpus`: `GET /api/v1/phrases` -> `10` phrases; `POST /api/v1/text` (`"help me"`) -> `matched_phrase: true`, `clip_id: clip_096a7db79a80`; `GET /api/v1/media/reference/clip_096a7db79a80` (`Range: bytes=0-4095`) -> `206 Partial Content` (`bytes 0-4095/15291188`); `POST /api/v1/text` (`"do not help me"`) -> `matched_phrase: false`; `GET /api/v1/media/reference/Videos_Sentence_Level` -> `400 invalid_clip_id`.
- **Frontend Verification:** `node --test tests/api.test.mjs` (**3 passed**); `npm run build` (`51` modules in `2.16s`).
- **Note:** Automated headless browser click-through of `<video>` playback in `localhost:3000` was not executed in this turn; `<video>` element, Seek/Play/Pause/Replay/Speed controls, and HTTP `206` byte-range streaming were verified via production build and live Uvicorn HTTP probes.

## 2026-12-15 — Phase 4C Landmark Extraction & Leakage-Safe Splits

- **Environment:** Python `3.15.0`, `mediapipe 1.4.0` (`HolisticLandmarker`), `torch 2.15.0+cpu` (`cuda_avail: False`; host GPU `NVIDIA GeForce RTX 5070 Ti Laptop GPU` 12,227 MiB).
- **Splits (`ml/data_preparation/splits.py` -> `data/splits/isl_cslrt_pilot_v1/`):**
  - `10` pilot classes × `7` recordings = `70` eligible clips (`0` excluded among pilot classes; `4` cross-label conflicts already quarantined in Stage 4A).
  - Strategy: `recording-disjoint` (`group_id`, `seed=42`, `signer_overlap_possible=true` because `known_signer` is `null`).
  - Split counts: `train=40`, `val=10`, `test=20` (plus 5-fold grouped CV `fold_0`..`fold_4`). `verify_no_leakage` passed with zero overlap.
- **Feature Extraction (`ml/features/extract.py` -> `data/processed/isl_cslrt_features_v1/`):**
  - Smoke run (`--limit 2`): `2` clips, `176` frames, `0` failed.
  - Full pilot run: `70/70` clips (`68` fresh, `2` resumed from cache), `0` failed, `374` features/frame (`holistic_v1_374d`).
  - Detection coverage across `5,601` frames: pose `5,601` (100%), face `5,551` (99.1%), left hand `2,572` (45.9%), right hand `3,436` (61.3%), both hands missing `1,448` (25.9%).
  - Training-only normalization fitted on `40` `train` clips (`normalization_stats.json`).
  - Offline vs. inference parity verified on `clip_096a7db79a80` (`(104, 374)`, `np.allclose` at `atol=1e-6`).
- **ML Pytest Suite (`pytest ml/ -v`):** **5 passed** in `0.62s`. No model training performed in Phase 4C.

## 2026-12-15 — Phase 4D Pilot Recognition Training & Comparison (RTX 5070 Ti CUDA)

- **Environment:** `torch 2.14.1+cu130`, `NVIDIA GeForce RTX 5070 Ti Laptop GPU` (12,227 MiB VRAM), `seed=42`, `epochs=80` (early stopping `patience=18`), `batch_size=8`, `CrossEntropyLoss(label_smoothing=0.05)`, `AdamW(lr=1e-3, weight_decay=1e-2)`.
- **Data & Splits:** Frozen Stage 4C `recording-disjoint` pilot (`10` classes, `70` clips: `40` train / `10` val / `20` held-out test; `5`-fold grouped CV on `50` trainval clips; `dataset_fingerprint_sha256`: `04e51f04bffa11bbb62e2a24d79d00993db2ee504528c47f36cde2ab53de324a`).
- **Smoke Test (`--smoke`, 1 epoch):** Ran on CUDA (`pooled_mlp` `69.26 MB`, `bigru` `111.44 MB`, `transformer` `77.56 MB`). Note: initial runs without `os._exit(0)` hit a Windows `torch 2.14.1+cu130` DLL teardown access violation (`exit code 1`) after finishing computation.
- **Measured Comparison (5-Fold Grouped CV & Once-Evaluated Held-Out Test):**
  - `pooled_mlp` (`147,278` params): CV Acc `0.56 ± 0.1744`, CV Macro-F1 `0.4913 ± 0.1824`, Peak VRAM `74.996 MB`, Test Acc `0.35`, Test Macro-F1 `0.2767`, Test Latency `0.438 ms/clip`.
  - `bigru` (`319,594` params): CV Acc `0.62 ± 0.1327`, CV Macro-F1 `0.5613 ± 0.1491`, Peak VRAM `129.041 MB`, Test Acc `0.60`, Test Macro-F1 `0.58`, Test Latency `5.822 ms/clip`.
  - `transformer` (`188,074` params, **Selected Candidate**): CV Acc `0.70 ± 0.1414`, CV Macro-F1 `0.6467 ± 0.1694`, Peak VRAM `95.14 MB`, Test Acc `0.55`, Test Macro-F1 `0.45`, Test Latency `1.256 ms/clip`.
- **Verification:** `pytest ml/ -v` (**9 passed**); fresh-process `predict.py --video` and `--features` deterministic on CUDA (`104` frames for `clip_096a7db79a80`); missing/bad input raised `InvalidInputError` (`exit code 1`).
- **Rejection Status:** `unvalidated` (`rejection_validated: false` — no negative/out-of-vocabulary recordings available).

## 2026-12-15 — Phase 4E Video Upload & Camera Recognition Integration

- **Backend (`POST /api/v1/sign` & `SignRecognitionService`):**
  - Loaded `artifacts/models/isl_pilot_v1/model.pt` (`transformer`) on CPU (`torch==2.15.0`) in `backend/.venv` using shared Stage 4C `holistic_v1_374d` preprocessing.
  - `pytest -v`: **16 passed** in `10.20s` (missing checkpoint `503`, invalid format `400`, empty/damaged `422`, synthetic blank-video `low_visibility`, and real held-out video backend-vs-CLI prediction parity).
  - Live Uvicorn probe on `127.0.0.1:8000` (held-out test clip `"are you free today"`): `status: "recognized"`, `english_caption: "are you free today"`, `raw_softmax_score: 0.99258`, `preprocessing_ms: 2659.864 ms`, `model_inference_ms: 4.909 ms`, `end_to_end_ms: 2758.777 ms`.
- **Frontend (`signService.js` & `TranslationHubPage.jsx`):**
  - `node --test tests/api.test.mjs tests/signService.test.mjs`: **4 passed** (simulated camera `Blob` upload + cancellation with mocked `fetch`).
  - `npm run build`: built `51` modules in `1.40s`.
- **Simulation / Limitations:** Live physical webcam hardware (`getUserMedia`) and browser-denied permission prompts were not driven in a headless browser; camera upload & cancellation were verified via `Blob` `FormData` unit tests and production build compilation.

## 2026-12-16 — Phase 5A Multilingual Text Layer & IndicTrans2 Evaluation

- **IndicTrans2 Evaluation (`ai4bharat/indictrans2-indic-en-dist-200M`, `ai4bharat/indictrans2-en-indic-dist-200M`):**
  - License: `MIT` (gated on Hugging Face; requires accepting terms + `huggingface-cli login` + `transformers` + `IndicTransToolkit` with FLORES-200 tags `eng_Latn`, `tam_Taml`, `tel_Telu`, `kan_Knda`, `mal_Mlym`, `hin_Deva`).
  - Local Environment Status: `transformers: False`, `IndicTransToolkit: False`, local weights absent -> provider kept truthfully `unavailable` (`status: "unavailable"`).
- **Adapter & Phrase Table Tests (`backend/tests/test_multilingual.py`):**
  - `pytest -v`: **20 passed** in `12.89s`.
  - Tested all 5 regional languages (`ta`, `te`, `kn`, `ml`, `hi`) in both directions, confirmation-before-ISL lookup, Hindi/Tamil negatives and numbered questions, blank/unsupported inputs, offline IndicTrans2 reporting, and `_MockIndicTransAdapter` FLORES-200 tag routing + reviewed-table bypass.
  - **Bilingual Human Evaluation:** Not yet performed; all 10×5 non-English entries in `multilingual_pilot_phrases.json` remain marked `pending_bilingual_review` (`reviewed_by: null`).
  - **Live IndicTrans2 Latency:** Not measured because gated weights and `transformers`/`IndicTransToolkit` are not installed locally.
- **Frontend Verification:** `node --test tests/api.test.mjs tests/signService.test.mjs` (**4 passed**); `npm run build` (`51` modules in `2.54s`).

### Live Local IndicTrans2 Inference Measured (2026-12-16)
- **Installed Stack:** `IndicTransToolkit==1.1.1` (built with MSVC C++ Build Tools), `transformers==4.57.6`, `sentencepiece==0.2.3`, `sacremoses==0.2.0`, `huggingface_hub==0.36.2`.
- **Weights:** `ai4bharat/indictrans2-indic-en-dist-200M` and `ai4bharat/indictrans2-en-indic-dist-200M` downloaded into git-ignored `artifacts/models/indictrans2/` and wired via `backend/.env`.
- **Measured CPU Inference (`use_cache=False`):**
  - `indic-en`: `hi->en` (`4458.57 ms` cold load) `"मेरी मदद मत करो।"` -> `"Don't help me."`; `ta->en` (`293.03 ms`) `"எனக்கு 2 டிக்கெட் தேவையில்லை?"` -> `"I don't need 2 tickets?"`; `te->en` (`281.41 ms`) -> `"Don't I need 2 tickets?"`; `kn->en` (`268.54 ms`) -> `"Don't want 2 tickets?"`; `ml->en` (`259.17 ms`) -> `"I don't want 2 tickets?"`.
  - `en-indic` (`"I do not need 2 tickets?"`): `hi` (`1003.36 ms` cold load) `"मुझे 2 टिकटों की आवश्यकता नहीं है?"`; `ta` (`423.91 ms`) `"எனக்கு 2 டிக்கெட்டுகள் தேவையில்லை?"`; `te` (`423.30 ms`) `"నాకు 2 టిక్కెట్లు అవసరం లేదా?"`; `kn` (`402.06 ms`) `"ನನಗೆ 2 ಟಿಕೆಟ್ಗಳ ಅಗತ್ಯವಿಲ್ಲವೇ?"`; `ml` (`523.82 ms`) `"എനിക്ക് 2 ടിക്കറ്റുകൾ വേണ്ടേ?"`.
- **Bilingual Human Evaluation:** Still pending; all 50 phrase-table entries remain `pending_bilingual_review` (`reviewed_by: null`).

## 2026-12-16 — Phase 5B Speech Recognition (Whisper-tiny) & Speech Output

- **ASR Provider (`openai/whisper-tiny` in `artifacts/models/whisper/whisper-tiny`):**
  - Backend environment: `backend/.venv` (`torch==2.15.0+cpu`, `cuda_available: False`, `transformers==4.57.6`, `soundfile==0.14.0`). Note: `ml/.venv` has `torch==2.14.1+cu130` with `cuda: True` (`NVIDIA GeForce RTX 5070 Ti Laptop GPU`), while FastAPI runs on CPU `torch`.
  - Real `LocalWhisperASRProvider` profiling (`1.5s` 16 kHz mono WAV fixture): cold model load `3427.6 ms`, CPU inference `192.3 ms` (`task="transcribe"`, `language="en"`).
  - **Language WER / CER Status:** Because no ground-truth spoken audio dataset with reference transcripts is in the repo for `en`, `ta`, `te`, `kn`, `ml`, or `hi`, WER/CER across all 6 languages remains `untested` with real human speech recordings (`backend/app/services/asr_service.py` marks `en` capability checked locally and regional languages `untested` for WER).
- **Backend Verification (`backend/tests/test_voice_and_speech.py`):**
  - `pytest -v`: **22 passed** in `9.78s`.
  - Covered: unconfigured `503` for `/api/v1/voice` & `/api/v1/speech`, unsupported audio extension (`400`), corrupt/empty file (`422`), duration below `0.3s` (`422`), RMS silence detection (`status: "silence_detected"`), `_MockASRBackend` original-language transcript preservation (`ta` without English overwrite), and `_MockTTSBackend` audio byte synthesis.
- **Frontend Verification (`frontend/tests/voiceService.test.mjs`, `npm.cmd run build`):**
  - `node --test tests/*.test.mjs`: **6 passed** (including WAV `Blob` upload + cancellation and `503`/WAV `Blob` handling for `synthesizeSpeech`).
  - `npm.cmd run build`: `52` modules built in `1.44s`.
  - Live microphone hardware (`getUserMedia`), denied permission prompts, and browser `speechSynthesis.getVoices()` lists depend on the host browser/OS audio stack and were verified via unit tests + build compilation rather than headless browser UI automation.

## 2026-12-16 — Phase 6A 3D Avatar Viewer & Manifest-Driven Sequence Planner

- **Renderer & Compatibility:** Installed `three` in React 18.3.1 `frontend/` (`AvatarViewer.jsx` uses plain Three.js `WebGLRenderer`, `GLTFLoader`, `AnimationMixer`, `ResizeObserver`, and `webglcontextlost`/`restored` listeners instead of React 19 / Fiber 9).
- **Copied Prototype Rig (`frontend/public/assets/avatar-test.glb`, `CC0-1.0`):** `741,460` bytes, `42` bones (`30` finger joints), `0` facial morph targets, clips `arm-check` (`3s`) and `finger-check` (`3s`).
- **Backend Verification (`backend/tests/test_avatar.py` & `test_api.py`):**
  - `pytest -v`: **26 passed** in `10.21s`.
  - Verified `GET /api/v1/avatar/status` (`viewer_ready: true`, `reviewed_phrase_count: 0`), `GET /api/v1/avatar/test-plan` (`arm-check` 3s + `finger-check` 3s, `transition_seconds: 0`, `review_status: "animation_test"`), `POST /api/v1/avatar/plan` (`422 avatar_motion_unavailable` — never maps phrases to test motion), path traversal rejection, and draft-entry rejection (`409 review_required`).
- **Frontend Verification (`frontend/tests/avatarPlayback.test.mjs`, `npm.cmd run build`):**
  - `node --test tests/*.test.mjs`: **9 passed** (covers `validatePlan` duration mismatch & blended-transition rejection, `clipAtTime` 0–3s `arm-check` -> 3–6s `finger-check` -> stop at `6.0s`, and `inspectRig` joint/morph detection).
  - `npm.cmd run build`: `60` modules built in `2.30s`.
- **Browser Automation Limitation:** Chrome DevTools connection failed (`ENOENT: DevToolsActivePort`) because remote debugging was not enabled in Chrome (`chrome://inspect/#remote-debugging`), so live WebGL canvas rendering and interactive resize/WebGL-loss UI clicks remain to be checked interactively in the user's browser at `http://localhost:3000/translation?mode=text-to-sign`.

## 2026-12-26 — Phase 6B Learning, Practice and Progress Integration

- **Backend (`backend/app/api/routes/learning.py`, `progress.py`, `services/progress_service.py`):**
  - `GET /api/v1/learning/resources` enforces strict separation between reviewed resources (`review_state` approved + non-empty `reviewed_by`) and unreviewed pilot review-workflow items.
  - Protected `/api/v1/progress` endpoints store attempts, completed lessons, and preferences isolated strictly by verified Auth0 `user.sub` in git-ignored `data/processed/user_progress.json` (no camera footage retained).
  - Tests: `pytest -v` ran **28** tests (`27` passed on initial run; `test_progress_requires_auth_and_isolates_accounts` failed due to missing `exp` in test fixture `AuthUser`); fixed `exp=9999999999` and re-ran `pytest tests/test_learning_and_progress.py -v` (**2/2 passed**).
- **Frontend (`SignLearningPage.jsx`, `PracticeModePage.jsx`, `DashboardPage.jsx`, `ProfileSettingsPage.jsx`, `progressService.js`):**
  - Removed all simulated `"correct"`/`"partial"`/`"try_again"` toggles, invented hand-position tips, and fake dashboard/mastery numbers.
  - `node --test tests/*.test.mjs`: **11/11 passed** (includes `evaluatePracticeOutcome` neutral messaging and guest progress isolation/reset/clear tests).
  - `npm.cmd run build`: `61` modules built in `2.93s`.
- **Limitations:** No real ISL-fluent reviewed lessons exist yet (`reviewed_count: 0`), so the learner catalog displays its honest empty state while unreviewed pilot clips stay inside the separate **Local Review Workflow**. Live webcam capture and Auth0 end-to-end token flows require host camera permissions and matching Auth0 credentials in `backend/.env`.
