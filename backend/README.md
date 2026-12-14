# SignAdapt Backend (FastAPI)

Phase 3 FastAPI backend providing English text processing, truthful model/provider readiness reporting, unavailable modality stubs, and Auth0 JWT access-token verification.

## Tested Environment & Dependencies

- **Python:** `3.15.0` (project-local venv at `backend/.venv`)
- **Key installed packages** (`backend/requirements.txt`):
  - `fastapi==0.168.0`
  - `uvicorn==0.56.0`
  - `pydantic-settings==2.16.4`
  - `python-multipart==0.0.34`
  - `httpx==0.29.0`
  - `PyJWT==2.15.1` (`cryptography==51.0.1`)
  - `pytest==8.4.2`, `pytest-asyncio==1.5.0`

## Local Setup & Startup (Windows PowerShell)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

- **API Base URL:** `http://127.0.0.1:8000`
- **CORS Origins (default):** `http://localhost:3000`, `http://127.0.0.1:3000`
- **OpenAPI Docs:** `http://127.0.0.1:8000/docs`

## Access Control Matrix (Public, Guest-Safe, Protected)

| Endpoint | Method | Access Level | Behavior |
|---|---|---|---|
| `/health` | `GET` | Public | Returns service health and timestamp. |
| `/api/v1/models/status` | `GET` | Public | Reports separate readiness for `text_processing`, `reference_catalog`, `recognition`, `translation`, `asr`, `tts`, `avatar`, and `auth0_configured`. |
| `/api/v1/text` | `POST` | Guest-Safe / Authenticated | Allows guest requests (no `Authorization` header). If an `Authorization: Bearer <token>` header is sent, it is verified server-side; bad tokens return `401`. |
| `/api/v1/sign` | `POST` | Guest-Safe / Unavailable | Accepts multipart video upload; returns `503 sign_model_unavailable` until Phase 4 recognition is integrated. |
| `/api/v1/voice` | `POST` | Guest-Safe / Unavailable | Accepts multipart audio upload; returns `503 asr_provider_unavailable` until ASR is integrated. |
| `/api/v1/speech` | `POST` | Guest-Safe / Unavailable | Returns `503 tts_provider_unavailable` (client may use browser `speechSynthesis`). |
| `/api/v1/auth/me` | `GET` | **Protected** | Requires a verified Auth0 RS256 Bearer access token (`iss`, `aud`, `exp`, `alg`, JWKS). Returns `503` if Auth0 is unconfigured and `401` if missing/invalid. Never accepts `sessionStorage` or custom guest headers. |

## Verification

### Automated Tests (Mocked RSA/JWKS)
```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

### Live Auth0 Verification (Separate from Mocked Tests)
1. Set `AUTH0_DOMAIN` and `AUTH0_AUDIENCE` in `backend/.env` and matching `VITE_AUTH0_*` in `frontend/.env`.
2. Start backend (`127.0.0.1:8000`) and frontend (`localhost:3000`).
3. Sign in via Auth0 Universal Login on `/login`, obtain an access token, and call `GET http://127.0.0.1:8000/api/v1/auth/me` with `Authorization: Bearer <token>`.
4. Confirm `200 OK` with the authenticated `sub` claim, and confirm `401` when the token is omitted or tampered with.
