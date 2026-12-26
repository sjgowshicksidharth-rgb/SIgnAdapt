# SignAdapt — Current Implementation Status

**Last Updated:** 2026-12-26  
**Phase:** Phase 6B — Learning, Practice and Progress Complete

---

## Current State

### Backend (`SIgnAdapt/backend`)
- **Status:** **Implemented and verified locally on `127.0.0.1:8000`** (Phases 3, 4B, 4E, 5A, 5B, 6A, & 6B)
- **Learning Resources (`backend/app/api/routes/learning.py`, `GET /api/v1/learning/resources`):**
  - Strictly separates `reviewed_resources` (requiring approved `review_state` and non-empty `reviewed_by`) from `review_workflow_items` (`awaiting_isl_review` pilot examples). Checks media file availability (`asset_available`) and attaches multilingual captions and validated avatar plans when present.
- **Per-User Progress & Preferences (`backend/app/services/progress_service.py`, `backend/app/api/routes/progress.py`):**
  - Protected routes (`/api/v1/progress`, `/attempt`, `/lesson`, `/preferences`, `DELETE /api/v1/progress`) requiring verified Auth0 JWT (`require_authenticated_user`), strictly keyed by `user.sub`, persisted in git-ignored `data/processed/user_progress.json` (`PROGRESS_STORE_PATH`). Never stores camera footage.
- **3D Avatar Planner & Readiness (`backend/app/services/avatar_service.py`, `backend/app/api/routes/avatar.py`, `backend/data/avatar_manifest.json`):**
  - Manifest-driven planner reporting `viewer_ready: true` separately from `reviewed_phrase_count: 0`.
- **Speech Recognition & Output (`backend/app/services/asr_service.py`, `tts_service.py`):**
  - `POST /api/v1/voice` (`openai/whisper-tiny`) and `POST /api/v1/speech` (`facebook/mms-tts-*`, `low_cpu_mem_usage=False`).
- **Verification:** `pytest -v` collected **28** tests (`27 passed` on full run before `AuthUser` `exp` fix; `test_learning_and_progress.py` re-run passed **2/2**).

### Frontend (`SIgnAdapt/frontend`)
- **Status:** **Sign Learning, Practice Mode, Dashboard, and Profile/Settings wired to real catalog, recognizer, and isolated progress**
- [SignLearningPage.jsx](file:///c:/Users/sjgow/Desktop/SIgnAdapt-Minor%20project/SIgnAdapt/frontend/src/pages/SignLearningPage.jsx): Shows honest empty state for `reviewed_resources` (`0` approved), separates **Local Review Workflow**, prefers reviewed 3D avatar when enabled and validated, provides real `<video>` controls, multilingual captions, missing-asset error UI, and keyboard/screen-reader accessibility.
- [PracticeModePage.jsx](file:///c:/Users/sjgow/Desktop/SIgnAdapt-Minor%20project/SIgnAdapt/frontend/src/pages/PracticeModePage.jsx): Replaces all simulated toggles and fake mastery scores with explicit `getUserMedia`/`MediaRecorder` capture (no auto-activation) + video upload sent to `POST /api/v1/sign`, neutral evidence-based comparison (`evaluatePracticeOutcome`), camera permission recovery, and real attempt totals.
- [DashboardPage.jsx](file:///c:/Users/sjgow/Desktop/SIgnAdapt-Minor%20project/SIgnAdapt/frontend/src/pages/DashboardPage.jsx) & [ProfileSettingsPage.jsx](file:///c:/Users/sjgow/Desktop/SIgnAdapt-Minor%20project/SIgnAdapt/frontend/src/pages/ProfileSettingsPage.jsx): Displays real attempt/completion totals and persists preferences (`tts_enabled`, `prefer_avatar`, `captions_enabled`, `reduced_motion`, `notifications_enabled`) with guest-vs-authenticated isolation and reset/clear controls.
- **Verification:** `node --test tests/*.test.mjs` passed **11/11** tests; `npm.cmd run build` succeeded (`61` modules in `2.93s`).

### ML & Data (`SIgnAdapt/ml`, `SIgnAdapt/data`, `SIgnAdapt/artifacts`)
- Stage 4A–4D audit, pilot catalog, `374`-dim holistic landmarks, `recording-disjoint` splits, and `isl_pilot_v1:transformer` checkpoint intact (`ml/` `pytest`: **9/9** passed).
- Experimental real-motion authoring & review workflow documented in [avatar-motion-workflow.md](file:///c:/Users/sjgow/Desktop/SIgnAdapt-Minor%20project/SIgnAdapt/docs/avatar-motion-workflow.md).

---

## Next Steps
Conduct ISL-fluent human review to promote pilot lessons and 3D avatar clips from review workflow to `reviewed_resources`, complete bilingual review of `multilingual_pilot_phrases.json`, evaluate speech WER/CER on real human recordings, and test live Auth0 end-to-end login with `backend/.env` configured.
