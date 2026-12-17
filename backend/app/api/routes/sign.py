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
from app.services.model_status_service import get_phrase_table, get_translation_provider
from app.services.recognition_service import RecognitionServiceError, get_recognition_service
from app.services.translation_provider import base_language_code

router = APIRouter(prefix="/api/v1", tags=["Sign"])

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".avi", ".webm"}
ALLOWED_CONTENT_TYPES = {
    "video/mp4",
    "video/quicktime",
    "video/x-msvideo",
    "video/webm",
    "application/octet-stream",
}
_READ_CHUNK_BYTES = 1024 * 1024


def _error_response(status_code: int, code: str, message: str, request_id: str, details=None) -> JSONResponse:
    payload = ErrorResponse(
        error=ErrorDetail(
            code=code,
            message=message,
            details=details,
            request_id=request_id,
        ),
        detail=message,
    )
    return JSONResponse(status_code=status_code, content=payload.model_dump())


@router.post("/sign")
async def recognize_sign(
    file: Optional[UploadFile] = File(default=None),
    target_language: str = "en",
    settings: Settings = Depends(get_settings),
    user: Optional[AuthUser] = Depends(get_optional_user),
):
    request_id = str(uuid.uuid4())
    recognizer = get_recognition_service(settings)

    # Check model readiness first and load on the async main thread (thread-safe for PyTorch on Windows)
    readiness = recognizer.readiness()
    if not readiness.available:
        return _error_response(
            503,
            "sign_model_unavailable",
            readiness.message,
            request_id,
            details={"component": "recognition", "status": "unavailable"},
        )
    recognizer._ensure_loaded()

    if file is None or not file.filename:
        return _error_response(400, "missing_video_file", "A video file upload is required.", request_id)

    ext = Path(file.filename).suffix.lower()
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if ext not in ALLOWED_EXTENSIONS or (content_type and content_type not in ALLOWED_CONTENT_TYPES):
        return _error_response(
            400,
            "unsupported_media_format",
            f"Unsupported video format '{ext or content_type}'. Supported: MP4, MOV, AVI, WEBM.",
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
                if total_bytes > settings.max_sign_video_bytes:
                    return _error_response(
                        413,
                        "video_file_too_large",
                        f"Video exceeds maximum allowed size of {settings.max_sign_video_bytes // (1024 * 1024)} MB.",
                        request_id,
                    )
                tmp_file.write(chunk)

        if total_bytes == 0:
            return _error_response(422, "empty_video_file", "Uploaded video file is empty.", request_id)

        result = recognizer.recognize_video_file(tmp_path)

        # Optional Phase 5A localization of recognized English caption
        tgt_lang = base_language_code(target_language)
        localized_caption = None
        caption_source = None
        caption_review_status = None
        if result.get("status") == "recognized" and result.get("english_caption"):
            if tgt_lang == "en":
                localized_caption = result["english_caption"]
                caption_source = "source_english"
                caption_review_status = "source_english"
            else:
                table = get_phrase_table(settings)
                loc = table.get_localized_caption(result["phrase_id"], tgt_lang)
                if loc and loc["review_status"] == "reviewed":
                    localized_caption = loc["text"]
                    caption_source = "reviewed_localized"
                    caption_review_status = "reviewed"
                else:
                    translator = get_translation_provider(settings)
                    mt_res = translator.translate(result["english_caption"], "en", tgt_lang)
                    if mt_res.available and mt_res.translated_text:
                        localized_caption = mt_res.translated_text
                        caption_source = "machine_generated"
                        caption_review_status = "machine_generated"
                    elif loc:
                        localized_caption = loc["text"]
                        caption_source = "unreviewed_seed"
                        caption_review_status = loc["review_status"]
                    else:
                        localized_caption = result["english_caption"]
                        caption_source = "english_fallback"
                        caption_review_status = "translation_unavailable"

        return {
            "request_id": request_id,
            "auth_mode": "authenticated" if user else "guest",
            "localized_language": tgt_lang,
            "localized_caption": localized_caption,
            "caption_source": caption_source,
            "caption_review_status": caption_review_status,
            **result,
        }
    except RecognitionServiceError as exc:
        return _error_response(exc.status_code, exc.code, exc.message, request_id, details=exc.details)
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
