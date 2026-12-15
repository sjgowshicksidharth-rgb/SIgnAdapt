from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.services.catalog_service import get_catalog_service

router = APIRouter(prefix="/api/v1", tags=["Phrases"])


@router.get("/phrases")
def list_pilot_phrases(settings: Settings = Depends(get_settings)):
    """Return the Phase 4B pilot review vocabulary (without exposing raw filesystem paths)."""
    catalog = get_catalog_service(settings)
    return catalog.list_phrases()
