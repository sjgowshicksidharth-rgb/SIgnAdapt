import uuid
from typing import Optional

from app.core.config import Settings
from app.core.security import AuthUser
from app.pipelines.text_pipeline import normalize_english_text
from app.schemas.text import TextProcessRequest, TextProcessResponse
from app.services.catalog_service import MediaLookupError, get_catalog_service
from app.services.model_status_service import (
    get_models_status,
    get_phrase_table,
    get_translation_provider,
)
from app.services.translation_provider import TranslationProvider, base_language_code


def process_text_request(
    payload: TextProcessRequest,
    settings: Settings,
    user: Optional[AuthUser] = None,
    translation_provider: Optional[TranslationProvider] = None,
) -> TextProcessResponse:
    """
    Process bounded multilingual text while preserving Unicode, punctuation, negation, names, and numbers.
    Keeps original_text, english_intermediate, translated_output, and review_status separate.
    """
    processed = normalize_english_text(payload.text)
    src_lang = base_language_code(payload.source_language)
    tgt_lang = base_language_code(payload.target_language or ("en" if payload.requested_action == "text-to-sign" else src_lang))

    translator = translation_provider or get_translation_provider(settings)
    phrase_table = get_phrase_table(settings)
    status = get_models_status(settings, translation_provider=translator)
    warnings = []

    english_intermediate: Optional[str] = None
    translated_output: Optional[str] = None
    translation_source: Optional[str] = None
    review_status: Optional[str] = None
    confirmation_required = False
    translation_latency_ms = 0.0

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

    # Step 1: Resolve English intermediate when input is non-English
    if src_lang == "en":
        english_intermediate = processed
        translation_source = "source_english"
        review_status = "source_english"
    elif payload.confirmed_english and payload.confirmed_english.strip():
        english_intermediate = normalize_english_text(payload.confirmed_english)
        translation_source = "user_confirmed_english"
        review_status = "user_confirmed"
    else:
        table_hit = phrase_table.lookup_by_input(processed, src_lang)
        if table_hit is not None:
            english_intermediate = table_hit["en"]
            review_status = table_hit["review_status"]
            if review_status == "reviewed":
                translation_source = "reviewed_phrase_table"
                confirmation_required = False
            else:
                translation_source = "unreviewed_seed"
                confirmation_required = payload.requested_action == "text-to-sign"
                if confirmation_required:
                    warnings.append(
                        "Phrase table translation is pending bilingual human review. "
                        "Confirm the English meaning before viewing the ISL reference video."
                    )
        else:
            mt_res = translator.translate(processed, src_lang, "en")
            translation_latency_ms = mt_res.latency_ms
            if mt_res.available and mt_res.translated_text:
                english_intermediate = normalize_english_text(mt_res.translated_text)
                translation_source = "indictrans2_machine"
                review_status = "machine_generated"
                confirmation_required = payload.requested_action == "text-to-sign"
                if confirmation_required:
                    warnings.append(
                        "Machine-generated English translation (IndicTrans2). "
                        "Confirm the English meaning before ISL phrase lookup."
                    )
            else:
                translation_source = "unavailable"
                review_status = "unavailable"
                warnings.append(
                    mt_res.message
                    or "Regional-to-English translation provider is unavailable; "
                    "no keyword fallback is performed to preserve negation, names, numbers, and questions."
                )

    # Step 2: Action routing
    if payload.requested_action == "text-to-sign":
        if confirmation_required:
            match_type = "awaiting_user_confirmation"
        elif english_intermediate:
            catalog = get_catalog_service(settings)
            lookup = catalog.lookup_phrase(english_intermediate)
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
        else:
            match_type = "translation_unavailable"
    else:
        # Text normalization or Text-to-Speech in target_language
        if tgt_lang == src_lang:
            translated_output = processed
        elif tgt_lang == "en":
            translated_output = english_intermediate
        else:
            # English/Indic -> regional target language
            src_for_target = english_intermediate or processed
            table_hit_en = phrase_table.lookup_by_input(src_for_target, "en") if src_for_target else None
            if table_hit_en is not None:
                loc = phrase_table.get_localized_caption(table_hit_en["phrase_id"], tgt_lang)
                if loc and loc["review_status"] == "reviewed":
                    translated_output = loc["text"]
                    translation_source = "reviewed_phrase_table"
                    review_status = "reviewed"
                else:
                    mt_res = translator.translate(src_for_target, "en", tgt_lang)
                    translation_latency_ms += mt_res.latency_ms
                    if mt_res.available and mt_res.translated_text:
                        translated_output = mt_res.translated_text
                        translation_source = "indictrans2_machine"
                        review_status = "machine_generated"
                    elif loc:
                        translated_output = loc["text"]
                        translation_source = "unreviewed_seed"
                        review_status = loc["review_status"]
                        warnings.append(
                            "Showing unreviewed seed translation (pending bilingual review); "
                            "local IndicTrans2 provider is unavailable."
                        )
                    else:
                        translation_source = "unavailable"
                        review_status = "unavailable"
                        warnings.append(mt_res.message or "Target language translation unavailable.")
            elif src_for_target:
                mt_res = translator.translate(src_for_target, "en", tgt_lang)
                translation_latency_ms += mt_res.latency_ms
                if mt_res.available and mt_res.translated_text:
                    translated_output = mt_res.translated_text
                    translation_source = "indictrans2_machine"
                    review_status = "machine_generated"
                else:
                    translation_source = "unavailable"
                    review_status = "unavailable"
                    warnings.append(mt_res.message or "Target language translation unavailable.")

        if payload.requested_action == "text-to-speech":
            warnings.append(
                "Server-side TTS is unavailable; use browser speechSynthesis for playback where supported."
            )

    return TextProcessResponse(
        request_id=str(uuid.uuid4()),
        original_text=payload.text,
        processed_text=processed,
        source_language=payload.source_language,
        target_language=tgt_lang,
        requested_action=payload.requested_action,
        english_intermediate=english_intermediate,
        translated_output=translated_output,
        translation_source=translation_source,
        review_status=review_status,
        confirmation_required=confirmation_required,
        translation_latency_ms=round(translation_latency_ms, 3),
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
