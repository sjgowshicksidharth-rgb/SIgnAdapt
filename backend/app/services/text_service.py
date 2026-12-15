import uuid
from typing import Optional

from app.core.config import Settings
from app.core.security import AuthUser
from app.pipelines.text_pipeline import normalize_english_text
from app.schemas.text import TextProcessRequest, TextProcessResponse
from app.services.catalog_service import MediaLookupError, get_catalog_service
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

    matched_phrase = False
    match_type: Optional[str] = None
    phrase_id: Optional[str] = None
    clip_id: Optional[str] = None
    caption: Optional[str] = None
    gloss: Optional[str] = None
    source_type: Optional[str] = None
    review_state: Optional[str] = None
    review_label: Optional[str] = None
    media_url: Optional[str] = None

    if payload.requested_action == "text-to-sign":
        catalog = get_catalog_service(settings)
        lookup = catalog.lookup_phrase(processed)
        match_type = lookup.match_type
        if lookup.matched and lookup.item is not None:
            candidate_clip_id = lookup.item["clip_id"]
            try:
                catalog.resolve_media_path(candidate_clip_id)
                matched_phrase = True
                phrase_id = lookup.item["phrase_id"]
                clip_id = candidate_clip_id
                caption = lookup.item["phrase"]
                gloss = lookup.item.get("gloss")
                source_type = lookup.item.get("source_type", "human_dataset_reference")
                review_state = lookup.item.get("review_state", "awaiting_isl_review")
                review_label = lookup.item.get("review_label", "Dataset example · awaiting ISL review")
                media_url = f"/api/v1/media/reference/{candidate_clip_id}"
            except MediaLookupError as exc:
                warnings.append(exc.message)
        else:
            warnings.append(
                "No matching pilot ISL reference video for this exact phrase; "
                "continuous English-to-ISL translation and 3D avatar synthesis are not yet available."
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
        matched_phrase=matched_phrase,
        match_type=match_type,
        phrase_id=phrase_id,
        clip_id=clip_id,
        caption=caption,
        gloss=gloss,
        source_type=source_type,
        review_state=review_state,
        review_label=review_label,
        media_url=media_url,
    )
