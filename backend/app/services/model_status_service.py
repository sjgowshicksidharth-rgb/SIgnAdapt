from datetime import datetime, timezone

from app.core.config import Settings
from app.schemas.models import ComponentReadiness, ModelsStatusResponse


def get_models_status(settings: Settings) -> ModelsStatusResponse:
    """Return truthful readiness for each backend and client-side capability."""
    return ModelsStatusResponse(
        overall_status="partial",
        text_processing=ComponentReadiness(
            status="ready",
            available=True,
            provider="local-text-pipeline",
            message="English text validation and meaning-preserving normalization ready.",
        ),
        reference_catalog=ComponentReadiness(
            status="unavailable",
            available=False,
            provider=None,
            message="No indexed ISL reference catalog is loaded in Phase 3; UI learning cards remain labelled sample data.",
        ),
        recognition=ComponentReadiness(
            status="unavailable",
            available=False,
            provider=None,
            message="ISL sign recognition model is not yet trained or loaded.",
        ),
        translation=ComponentReadiness(
            status="unavailable",
            available=False,
            provider=None,
            message="English-to-ISL translation model is not yet implemented.",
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
            message="ISL avatar animation assets and generation pipeline are not yet connected.",
        ),
        auth0_configured=settings.is_auth0_configured,
        checked_at=datetime.now(timezone.utc).isoformat(),
    )
