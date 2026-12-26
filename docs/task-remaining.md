# SignAdapt — Tasks Remaining

**Last Updated:** 2026-12-26  
**Current Phase:** Phase 6B Learning, Practice & Progress Complete; Pending ISL-Fluent Review, Bilingual Review & Real Speech WER/CER Evaluation

---

## FRONTEND — Stage 2 (Completed)

- [x] F-01 — Project configuration (`package.json`, `vite.config.js`, `tailwind.config.js`, `postcss.config.js`, `index.html`)
- [x] F-02 — Global styles (`src/styles/index.css`)
- [x] F-03 — Entry points (`src/main.jsx`, `src/App.jsx`)
- [x] F-04 — Shared AppShell layout (`src/layouts/AppShell.jsx`)
- [x] F-05 — Welcome & Login page (`src/pages/WelcomePage.jsx`)
- [x] F-06 — Dashboard page (`src/pages/DashboardPage.jsx`)
- [x] F-07 — Translation Hub page (`src/pages/TranslationHubPage.jsx`)
- [x] F-08 — Sign Learning page (`src/pages/SignLearningPage.jsx`)
- [x] F-09 — Practice Mode page (`src/pages/PracticeModePage.jsx`)
- [x] F-10 — Profile & Settings page (`src/pages/ProfileSettingsPage.jsx`)
- [x] F-11 — Shared UI components (`DonutGauge`, `ToggleSwitch`, `SampleDataBadge`)
- [x] F-12 — Routing & navigation configuration
- [x] F-13 — Package installation and production build validation (`npm run build` passed)

---

## BACKEND & INTEGRATION — Phase 3 (Completed)

- [x] B-01 — Setup project-local virtual environment (`backend/.venv`) & install `backend/requirements.txt`
- [x] B-02 — Implement FastAPI application entry point in `backend/app/main.py` with CORS configuration for port 3000 (`http://localhost:3000`, `http://127.0.0.1:3000`)
- [x] B-03 — Implement health check route (`GET /health`) and model readiness route (`GET /api/v1/models/status`)
- [x] B-04 — Implement bounded English text processing route (`POST /api/v1/text`) preserving punctuation, negation, names, and numbers
- [x] B-05 — Register voice input / transcription route (`POST /api/v1/voice`) with truthful `503` unavailable response
- [x] B-06 — Register sign recognition route (`POST /api/v1/sign`) with truthful `503` unavailable response
- [x] B-07 — Register speech generation route (`POST /api/v1/speech`) with truthful `503` unavailable response
- [x] B-08 — Implement server-side Auth0 RS256 JWT verification (`GET /api/v1/auth/me` + optional verified user on guest-safe routes)
- [x] B-09 — Connect frontend service layer (`src/services/api.js`, `signService.js`, `textService.js`, `voiceService.js`) and `TranslationHubPage.jsx` to backend endpoints

---

## ML & DATA — Phase 4

- [x] M-01 — Dataset inspection, provenance, and offline audit/cleaning CLI for ISL-CSLRT (`ml/data_preparation/`, outputs in ignored `data/processed/isl_cslrt_audit/`)
- [x] M-01b — Phase 4B 10-phrase pilot review catalog, opaque ID media streaming with byte-range support, whole-phrase `/api/v1/text` lookup, and HTML `<video>` player in `TranslationHubPage.jsx`
- [x] M-02 — Reproducible train/val/test split definitions (`data/splits/isl_cslrt_pilot_v1/`) respecting conflict quarantine and duplicate deduplication (`recording-disjoint`, `train=40`, `val=10`, `test=20`, 5-fold CV)
- [x] M-03 — Establish shared landmark extraction & preprocessing pipeline (`ml/features/landmarks.py`, `ml/features/preprocessing.py`, `ml/features/extract.py`, `374-dim` MediaPipe Holistic features cached in `data/processed/isl_cslrt_features_v1/`)
- [x] M-04 — Train / configure baseline recognition models (`ml/models/classifiers.py`, `ml/training/train.py`, `ml/training/predict.py`: Pooled MLP, BiGRU, Temporal Transformer compared via 5-fold grouped CV + held-out test on RTX 5070 Ti GPU)
- [x] M-05 — Implement model evaluation metrics (`ml/evaluation/metrics.py`: accuracy, macro-F1, per-class support, confusion matrix, latency, peak VRAM)
- [x] M-06 — Model artifact storage and inference integration with `/api/v1/sign` and `TranslationHubPage.jsx` (upload + explicit `getUserMedia`/`MediaRecorder` capture, closed-set & unvalidated-rejection notices)
- [x] M-07a — Multilingual text layer (`en`, `ta`, `te`, `kn`, `ml`, `hi`) with `TranslationProvider`, local `multilingual_pilot_phrases.json` (`pending_bilingual_review`), optional lazy `IndicTrans2LocalProvider`, confirmation-before-ISL flow, and `TranslationHubPage.jsx` language selectors
- [ ] M-07b — Bilingual human review of `multilingual_pilot_phrases.json`
- [x] M-08a — Local Whisper-tiny ASR (`POST /api/v1/voice`, `voiceService.js`, `audioWavRecorder.js`, editable transcript confirmation) + runtime browser `speechSynthesis` matching + `LocalTTSAdapter` (`POST /api/v1/speech`) backed by local `facebook/mms-tts-*` models (`en`, `ta`, `te`, `kn`, `ml`, `hi`)
- [ ] M-08b — Language-specific WER/CER evaluation on real speech recordings
- [x] M-09a — Phase 6A React 18 + Three.js 3D Avatar Viewer (`AvatarViewer.jsx`, `avatarPlayback.js`, `avatar_service.py`, `/api/v1/avatar/*`), separated `"Animation test — not ISL"` 6s sequence (`avatar-test.glb`), and `docs/avatar-motion-workflow.md`
- [ ] M-09b — Authoring, retargeting, and ISL-fluent review of real 3D ISL signing clips in `backend/data/avatar_manifest.json` (`reviewed_phrase_count: 0`)
- [x] M-10a — Phase 6B Learning catalog separation (`/api/v1/learning/resources`), real Practice Mode recording/upload (`POST /api/v1/sign`), isolated per-user progress & preferences (`/api/v1/progress` + guest `localStorage`), real Dashboard totals, and accessible reduced-motion UI
- [ ] M-10b — Continuous sign/gloss sequence recognition (future phase)

---

## Notes

- `stitch-designs/` remains preserved as the immutable reference design suite.
- Live Auth0 end-to-end login + backend token verification requires real tenant values in `backend/.env` and `frontend/.env` (not committed to Git).
