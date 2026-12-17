from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.schemas.models import ModelsStatusResponse
from app.services.model_status_service import get_models_status, get_translation_provider

router = APIRouter(prefix="/api/v1", tags=["Models"])


@router.get("/models/status", response_model=ModelsStatusResponse)
def models_status(settings: Settings = Depends(get_settings)) -> ModelsStatusResponse:
    return get_models_status(settings, translation_provider=get_translation_provider(settings))
