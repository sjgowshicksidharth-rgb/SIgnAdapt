from datetime import datetime, timezone

from app.core.config import Settings
from app.schemas.models import ComponentReadiness, ModelsStatusResponse
from app.services.catalog_service import get_catalog_service
from app.services.recognition_service import get_recognition_service


def get_models_status(settings: Settings) -> ModelsStatusResponse:
    """Return truthful readiness for each backend and client-side capability."""
    catalog = get_catalog_service(settings)
    recognizer = get_recognition_service(settings)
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

    return ModelsStatusResponse(
        overall_status="partial",
        text_processing=ComponentReadiness(
            status="ready",
            available=True,
            provider="local-text-pipeline",
            message="English text validation and meaning-preserving normalization ready.",
        ),
        reference_catalog=ref_catalog_status,
        recognition=recognizer.readiness(),
        translation=ComponentReadiness(
            status="unavailable",
            available=False,
            provider=None,
            message="Continuous English-to-ISL translation model is not yet implemented.",
        ),
        asr=ComponentReadiness(
            status="unavailable",
            available=False,
            provider=None,
            message="Speech-to-text (ASR) provider is not yet configured.",
        ),
        tts=ComponentReadiness(
            status="client_only",
            available=False,
            provider="browser-speechSynthesis",
            message="Server-side TTS is unavailable; browser speechSynthesis may be used on the client.",
        ),
        avatar=ComponentReadiness(
            status="unavailable",
            available=False,
            provider=None,
            message="3D ISL avatar animation assets and generation pipeline are not yet connected.",
        ),
        auth0_configured=settings.is_auth0_configured,
        checked_at=datetime.now(timezone.utc).isoformat(),
    )
