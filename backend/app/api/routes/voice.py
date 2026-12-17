import os
import tempfile
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import JSONResponse

from app.core.config import Settings, get_settings
from app.core.security import AuthUser, get_optional_user
from app.schemas.common import ErrorDetail, ErrorResponse
from app.services.asr_service import ASRError, LocalWhisperASRProvider
from app.services.model_status_service import get_asr_provider

router = APIRouter(prefix="/api/v1", tags=["Voice"])

ALLOWED_AUDIO_EXTENSIONS = {".wav", ".flac", ".ogg", ".mp3", ".m4a", ".webm"}
ALLOWED_AUDIO_CONTENT_TYPES = {
    "audio/wav",
    "audio/x-wav",
    "audio/wave",
    "audio/flac",
    "audio/ogg",
    "audio/mpeg",
    "audio/mp4",
    "audio/webm",
    "application/octet-stream",
}
_READ_CHUNK_BYTES = 1024 * 1024


def get_asr_provider_dep(settings: Settings = Depends(get_settings)) -> LocalWhisperASRProvider:
    return get_asr_provider(settings)


def _error_response(status_code: int, code: str, message: str, request_id: str) -> JSONResponse:
    payload = ErrorResponse(
        error=ErrorDetail(code=code, message=message, request_id=request_id),
        detail=message,
    )
    return JSONResponse(status_code=status_code, content=payload.model_dump())


@router.post("/voice")
async def transcribe_voice(
    file: Optional[UploadFile] = File(default=None),
    language: str = "en",
    settings: Settings = Depends(get_settings),
    user: Optional[AuthUser] = Depends(get_optional_user),
    asr_provider: LocalWhisperASRProvider = Depends(get_asr_provider_dep),
):
    request_id = str(uuid.uuid4())
    readiness = asr_provider.readiness()
    if not readiness["available"]:
        return _error_response(503, "asr_provider_unavailable", readiness["message"], request_id)

    if file is None or not file.filename:
        return _error_response(400, "missing_audio_file", "An audio file upload is required.", request_id)

    ext = Path(file.filename).suffix.lower()
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if ext not in ALLOWED_AUDIO_EXTENSIONS or (content_type and content_type not in ALLOWED_AUDIO_CONTENT_TYPES):
        return _error_response(
            400,
            "unsupported_audio_format",
            f"Unsupported audio format '{ext or content_type}'. Supported: WAV, FLAC, OGG, MP3, M4A, WEBM.",
            request_id,
        )

    tmp_path: Optional[Path] = None
    try:
        total_bytes = 0
        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp_file:
            tmp_path = Path(tmp_file.name)
            while True:
                chunk = await file.read(_READ_CHUNK_BYTES)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > settings.max_voice_audio_bytes:
                    return _error_response(
                        413,
                        "audio_file_too_large",
                        f"Audio exceeds maximum allowed size of {settings.max_voice_audio_bytes // (1024 * 1024)} MB.",
                        request_id,
                    )
                tmp_file.write(chunk)

        if total_bytes == 0:
            return _error_response(422, "empty_audio_file", "Uploaded audio file is empty.", request_id)

        result = asr_provider.transcribe_file(tmp_path, language=language)
        return {
            "request_id": request_id,
            "auth_mode": "authenticated" if user else "guest",
            **result,
        }
    except ASRError as exc:
        return _error_response(exc.status_code, exc.code, exc.message, request_id)
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
