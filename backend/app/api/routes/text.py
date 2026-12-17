from typing import Optional

from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.core.security import AuthUser, get_optional_user
from app.schemas.text import TextProcessRequest, TextProcessResponse
from app.services.model_status_service import get_translation_provider
from app.services.text_service import process_text_request
from app.services.translation_provider import TranslationProvider

router = APIRouter(prefix="/api/v1", tags=["Text"])


def get_translation_provider_dep(settings: Settings = Depends(get_settings)) -> TranslationProvider:
    return get_translation_provider(settings)


@router.post("/text", response_model=TextProcessResponse)
def process_text(
    payload: TextProcessRequest,
    settings: Settings = Depends(get_settings),
    user: Optional[AuthUser] = Depends(get_optional_user),
    translator: TranslationProvider = Depends(get_translation_provider_dep),
) -> TextProcessResponse:
    return process_text_request(
        payload=payload,
        settings=settings,
        user=user,
        translation_provider=translator,
    )
