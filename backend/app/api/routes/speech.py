import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.security import AuthUser, get_optional_user
from app.schemas.common import ErrorDetail, ErrorResponse
from app.services.model_status_service import get_tts_provider
from app.services.tts_service import LocalTTSAdapter, TTSError

router = APIRouter(prefix="/api/v1", tags=["Speech"])


class SpeechSynthesisRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)
    language: str = Field(default="en")


def get_tts_provider_dep(settings: Settings = Depends(get_settings)) -> LocalTTSAdapter:
    return get_tts_provider(settings)


@router.post("/speech")
def generate_speech(
    payload_in: Optional[SpeechSynthesisRequest] = None,
    user: Optional[AuthUser] = Depends(get_optional_user),
    tts_provider: LocalTTSAdapter = Depends(get_tts_provider_dep),
):
    request_id = str(uuid.uuid4())
    if payload_in is None or not payload_in.text.strip():
        msg = "Non-empty text is required for speech generation."
        payload = ErrorResponse(
            error=ErrorDetail(code="validation_error", message=msg, request_id=request_id),
            detail=msg,
        )
        return JSONResponse(status_code=422, content=payload.model_dump())

    try:
        wav_bytes = tts_provider.synthesize(payload_in.text.strip(), language=payload_in.language)
        return Response(
            content=wav_bytes,
            media_type="audio/wav",
            headers={
                "X-Request-Id": request_id,
                "X-Auth-Mode": "authenticated" if user else "guest",
            },
        )
    except TTSError as exc:
        payload = ErrorResponse(
            error=ErrorDetail(
                code=exc.code,
                message=exc.message,
                details={
                    "component": "tts",
                    "status": "client_only",
                    "client_fallback": "window.speechSynthesis",
                    "requested_language": payload_in.language,
                    "auth_mode": "authenticated" if user else "guest",
                },
                request_id=request_id,
            ),
            detail=exc.message,
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())
