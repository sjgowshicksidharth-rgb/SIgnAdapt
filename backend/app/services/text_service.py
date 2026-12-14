import uuid
from typing import Optional

from app.core.config import Settings
from app.core.security import AuthUser
from app.pipelines.text_pipeline import normalize_english_text
from app.schemas.text import TextProcessRequest, TextProcessResponse
from app.services.model_status_service import get_models_status


def process_text_request(
    payload: TextProcessRequest,
    settings: Settings,
    user: Optional[AuthUser] = None,
) -> TextProcessResponse:
    """Process bounded English text while preserving punctuation, negation, names, and numbers."""
    processed = normalize_english_text(payload.text)
    status = get_models_status(settings)

    warnings = []
    if payload.requested_action == "text-to-sign":
        warnings.append(
            "ISL translation and avatar presentation are not yet available; returning validated English text only."
        )
    elif payload.requested_action == "text-to-speech":
        warnings.append(
            "Server-side TTS is unavailable; use browser speechSynthesis for playback where supported."
        )

    return TextProcessResponse(
        request_id=str(uuid.uuid4()),
        original_text=payload.text,
        processed_text=processed,
        source_language=payload.source_language,
        requested_action=payload.requested_action,
        auth_mode="authenticated" if user else "guest",
        user_sub=user.sub if user else None,
        meaning_preserved=True,
        tts_status=status.tts,
        avatar_status=status.avatar,
        warnings=warnings,
    )
