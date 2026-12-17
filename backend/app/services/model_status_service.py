from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Optional

from app.core.config import Settings
from app.schemas.models import ComponentReadiness, ModelsStatusResponse
from app.services.asr_service import LocalWhisperASRProvider
from app.services.avatar_service import AvatarService
from app.services.catalog_service import get_catalog_service
from app.services.recognition_service import get_recognition_service
from app.services.translation_provider import (
    SUPPORTED_LANGUAGES,
    IndicTrans2LocalProvider,
    MultilingualPhraseTable,
    TranslationProvider,
)
from app.services.tts_service import LocalTTSAdapter


@lru_cache(maxsize=4)
def _cached_phrase_table(path_str: str) -> MultilingualPhraseTable:
    return MultilingualPhraseTable(Path(path_str))


def get_phrase_table(settings: Settings) -> MultilingualPhraseTable:
    return _cached_phrase_table(settings.multilingual_phrases_path)


@lru_cache(maxsize=4)
def _cached_translation_provider(indic_en_path: str, en_indic_path: str) -> IndicTrans2LocalProvider:
    settings = Settings(
        indictrans2_indic_en_path=indic_en_path,
        indictrans2_en_indic_path=en_indic_path,
    )
    return IndicTrans2LocalProvider(settings=settings)


def get_translation_provider(settings: Settings) -> TranslationProvider:
    return _cached_translation_provider(
        settings.indictrans2_indic_en_path,
        settings.indictrans2_en_indic_path,
    )


@lru_cache(maxsize=4)
def _cached_asr_provider(asr_model_path: str) -> LocalWhisperASRProvider:
    return LocalWhisperASRProvider(settings=Settings(asr_model_path=asr_model_path))


def get_asr_provider(settings: Settings) -> LocalWhisperASRProvider:
    return _cached_asr_provider(settings.asr_model_path)


@lru_cache(maxsize=4)
def _cached_tts_provider(tts_model_path: str) -> LocalTTSAdapter:
    return LocalTTSAdapter(settings=Settings(tts_model_path=tts_model_path))


def get_tts_provider(settings: Settings) -> LocalTTSAdapter:
    return _cached_tts_provider(settings.tts_model_path)


def get_models_status(
    settings: Settings,
    translation_provider: Optional[TranslationProvider] = None,
) -> ModelsStatusResponse:
    """Return truthful readiness for each backend and client-side capability."""
    catalog = get_catalog_service(settings)
    recognizer = get_recognition_service(settings)
    translator = translation_provider or get_translation_provider(settings)

    if catalog.is_available:
        listing = catalog.list_phrases()
        ref_catalog_status = ComponentReadiness(
            status="ready",
            available=True,
            provider="isl-cslrt-pilot-review-catalog",
            message=(
                f"{listing['total_phrases']} pilot English phrases mapped to uncontested "
                "ISL-CSLRT human reference videos (awaiting ISL review)."
            ),
        )
    else:
        ref_catalog_status = ComponentReadiness(
            status="unavailable",
            available=False,
            provider=None,
            message="Pilot reference catalog or SIGNADAPT_DATASET_ROOT is not configured.",
        )

    indic_en_status = translator.readiness("indic-en")
    en_indic_status = translator.readiness("en-indic")
    any_mt_ready = indic_en_status["available"] or en_indic_status["available"]

    if any_mt_ready:
        trans_status = ComponentReadiness(
            status="ready",
            available=True,
            provider="indictrans2-dist-200M",
            message="Local IndicTrans2 200M provider active for configured directions.",
        )
    else:
        trans_status = ComponentReadiness(
            status="unavailable",
            available=False,
            provider=None,
            message=(
                "IndicTrans2 200M (MIT, gated) is not configured locally. "
                "Local multilingual phrase table (pending bilingual review) remains available."
            ),
        )

    per_language = {}
    for code, meta in SUPPORTED_LANGUAGES.items():
        if code == "en":
            per_language[code] = {
                **meta,
                "to_en_ready": True,
                "from_en_ready": True,
                "phrase_table_status": "source_english",
            }
        else:
            per_language[code] = {
                **meta,
                "to_en_ready": indic_en_status["available"],
                "from_en_ready": en_indic_status["available"],
                "phrase_table_status": "pending_bilingual_review",
            }

    asr_provider = get_asr_provider(settings)
    asr_info = asr_provider.readiness()
    tts_provider = get_tts_provider(settings)
    tts_info = tts_provider.readiness()
    avatar_info = AvatarService(settings).readiness()

    return ModelsStatusResponse(
        overall_status="partial",
        text_processing=ComponentReadiness(
            status="ready",
            available=True,
            provider="local-text-pipeline",
            message="Unicode & English text validation and meaning-preserving normalization ready.",
        ),
        reference_catalog=ref_catalog_status,
        recognition=recognizer.readiness(),
        translation=trans_status,
        asr=ComponentReadiness(
            status=asr_info["status"],
            available=asr_info["available"],
            provider=asr_info["provider"],
            message=asr_info["message"],
        ),
        tts=ComponentReadiness(
            status=tts_info["status"],
            available=tts_info["server_available"],
            provider=tts_info["provider"],
            message=tts_info["message"],
        ),
        avatar=ComponentReadiness(
            status=avatar_info["status"],
            available=avatar_info["viewer_ready"],
            provider=avatar_info["provider"],
            message=avatar_info["message"],
        ),
        supported_languages=list(SUPPORTED_LANGUAGES.values()),
        translation_directions={
            "indic-en": indic_en_status,
            "en-indic": en_indic_status,
            "per_language": per_language,
        },
        asr_languages=asr_info["languages"],
        tts_details=tts_info,
        avatar_details=avatar_info,
        auth0_configured=settings.is_auth0_configured,
        checked_at=datetime.now(timezone.utc).isoformat(),
    )
