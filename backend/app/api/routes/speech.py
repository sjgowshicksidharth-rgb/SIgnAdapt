import uuid
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.core.security import AuthUser, get_optional_user
from app.schemas.common import ErrorDetail, ErrorResponse

router = APIRouter(prefix="/api/v1", tags=["Speech"])


class SpeechSynthesisRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)
    language: str = Field(default="en-IN")


@router.post("/speech")
def generate_speech(
    payload_in: Optional[SpeechSynthesisRequest] = None,
    user: Optional[AuthUser] = Depends(get_optional_user),
):
    request_id = str(uuid.uuid4())
    message = (
        "Server-side text-to-speech (TTS) provider is not yet available. "
        "Use browser speechSynthesis on the client where supported."
    )
    payload = ErrorResponse(
        error=ErrorDetail(
            code="tts_provider_unavailable",
            message=message,
            details={
                "component": "tts",
                "status": "client_only",
                "client_fallback": "window.speechSynthesis",
                "requested_language": payload_in.language if payload_in else None,
                "auth_mode": "authenticated" if user else "guest",
            },
            request_id=request_id,
        ),
        detail=message,
    )
    return JSONResponse(status_code=503, content=payload.model_dump())
