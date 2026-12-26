# SignAdapt — Models & Assets Inventory

**Last Updated:** 2026-12-17  
**Note:** Local model weights under `artifacts/models/` and environment overrides in `backend/.env` are kept out of Git.

---

## 1. Sign Language Recognition & Landmark Extraction (`ml/`, `POST /api/v1/sign`)

| Model / Component | Identifier / Path | Purpose & Role | Measured Status & Limitations |
|---|---|---|---|
| **MediaPipe Holistic Landmarker** | `artifacts/models/mediapipe/holistic_landmarker.task` | Extracts `374`-dimensional framewise landmarks (`holistic_v1_374d`: both hands, wrist-relative finger geometry, upper-body pose, face) | Shared across offline feature caching (`ml/features/extract.py`) and live `/api/v1/sign` inference |
| **Temporal Transformer** *(Selected Pilot Classifier)* | `artifacts/models/isl_pilot_v1/model.pt` (`ml/models/classifiers.py`) | Closed-set classification of `10` pilot `ISL-CSLRT` phrases (`188,074` params) | `5`-fold grouped CV Acc `0.70 ± 0.1414`, Macro-F1 `0.6467 ± 0.1694`; Held-out Test Acc `0.55`, Macro-F1 `0.45`; Peak VRAM `95.14 MB`; OOV rejection `unvalidated` |
| **BiGRU** *(Baseline)* | `ml/models/classifiers.py` | Recurrent sequence baseline (`319,594` params) | `5`-fold CV Acc `0.62 ± 0.1327`, Test Acc `0.60`, Peak VRAM `129.041 MB` |
| **Pooled MLP** *(Baseline)* | `ml/models/classifiers.py` | Pooled temporal feature baseline (`147,278` params) | `5`-fold CV Acc `0.56 ± 0.1744`, Test Acc `0.35`, Peak VRAM `74.996 MB` |
| **CTC Sequence Model** *(Experimental)* | `ml/models/ctc.py` | Scaffold for continuous sign/gloss sequence recognition | Experimental code only; not wired as a production endpoint |

---

## 2. Multilingual Text Translation (`POST /api/v1/text`, `POST /api/v1/sign`)

| Model | Hugging Face / Local Path | Direction & Languages | License & Status |
|---|---|---|---|
| **IndicTrans2 Indic→En (200M Distilled)** | `ai4bharat/indictrans2-indic-en-dist-200M` (`artifacts/models/indictrans2/indic-en-dist-200M`) | Tamil (`ta`), Telugu (`te`), Kannada (`kn`), Malayalam (`ml`), Hindi (`hi`) → English (`en`) via FLORES-200 tags | MIT (gated on HF); local CPU inference verified (`~259–293 ms` warm) |
| **IndicTrans2 En→Indic (200M Distilled)** | `ai4bharat/indictrans2-en-indic-dist-200M` (`artifacts/models/indictrans2/en-indic-dist-200M`) | English (`en`) → `ta`, `te`, `kn`, `ml`, `hi` | MIT (gated on HF); local CPU inference verified (`~402–524 ms` warm) |
| **Reviewed Phrase Table** *(Non-ML)* | `backend/app/data/multilingual_pilot_phrases.json` | Keyed by Stage 4B `phrase_id` | All non-English entries remain `pending_bilingual_review` (`reviewed_by: null`) |

---

## 3. Speech Recognition / ASR (`POST /api/v1/voice`)

| Model | Hugging Face / Local Path | Purpose | Status & Limitations |
|---|---|---|---|
| **OpenAI Whisper Tiny** | `openai/whisper-tiny` (`artifacts/models/whisper/whisper-tiny`) | Original-language transcription (`task="transcribe"`) for `en`, `ta`, `te`, `kn`, `ml`, `hi` | Loaded via `WHISPER_MODEL_PATH`; `1.5s` synthetic WAV profiled on CPU (`3427.6 ms` cold load, `192.3 ms` inference). Real human-speech WER/CER is **untested** |

---

## 4. Text-to-Speech / TTS (`POST /api/v1/speech` & Browser)

| Model / Engine | Hugging Face / Local Path | Language | Status |
|---|---|---|---|
| **Meta MMS-TTS (VITS) — English** | `facebook/mms-tts-eng` (`artifacts/models/tts/en`) | `en` | Local WAV synthesis via `LocalTTSAdapter` (`TTS_MODEL_PATH`) |
| **Meta MMS-TTS (VITS) — Tamil** | `facebook/mms-tts-tam` (`artifacts/models/tts/ta`) | `ta` (`தமிழ்`) | Local WAV synthesis via `LocalTTSAdapter` |
| **Meta MMS-TTS (VITS) — Telugu** | `facebook/mms-tts-tel` (`artifacts/models/tts/te`) | `te` (`తెలుగు`) | Local WAV synthesis verified (`41,516` bytes for `"నువ్వెవరు?"`) |
| **Meta MMS-TTS (VITS) — Kannada** | `facebook/mms-tts-kan` (`artifacts/models/tts/kn`) | `kn` (`ಕನ್ನಡ`) | Local WAV synthesis via `LocalTTSAdapter` |
| **Meta MMS-TTS (VITS) — Malayalam** | `facebook/mms-tts-mal` (`artifacts/models/tts/ml`) | `ml` (`മലയാളം`) | Local WAV synthesis via `LocalTTSAdapter` |
| **Meta MMS-TTS (VITS) — Hindi** | `facebook/mms-tts-hin` (`artifacts/models/tts/hi`) | `hi` (`हिन्दी`) | Local WAV synthesis via `LocalTTSAdapter` |
| **Browser `window.speechSynthesis`** | Host OS / browser runtime | Locale-matched at runtime | Used when server TTS is unavailable; regional text is never spoken with an English-only voice |

---

## 5. 3D Avatar Rig Asset (Rendering Only — Not an ML Model)

| Asset | Path | Specs & License | Status |
|---|---|---|---|
| **Procedural Test Avatar** *(Active Test Rig)* | `frontend/public/assets/avatar-test.glb` | `42` bones (`30` finger joints), `0` facial morph targets; clips `arm-check` (`3s`) & `finger-check` (`3s`); `CC0-1.0` | Used exclusively for `"Animation test — not ISL"`. Linguistically reviewed 3D ISL phrases = `0` |
| **Joe \| Realistic Human 3D Model** *(Planned Avatar)* | Not yet bundled (`https://skfb.ly/oTNBE`) | By Arjun P Krishna · **CC BY 4.0** (`http://creativecommons.org/licenses/by/4.0/`) | Credits recorded; pending local GLB integration, rig inspection (`REQUIRED_RIG_NODES` + facial morphs), retargeting, and ISL-fluent review |
