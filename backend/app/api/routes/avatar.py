from typing import Optional
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.security import AuthUser, get_optional_user
from app.services.avatar_service import AvatarError, AvatarService


router = APIRouter(prefix="/api/v1/avatar", tags=["avatar"])


class AvatarPlanRequest(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    language: str = Field(default="en", min_length=2, max_length=16)
    phrase_id: Optional[str] = None


def _error_response(exc: AvatarError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                **exc.extra,
            },
            "detail": exc.message,
        },
    )


@router.get("/status")
def avatar_status(
    settings: Settings = Depends(get_settings),
    _user: Optional[AuthUser] = Depends(get_optional_user),
):
    return AvatarService(settings).readiness()


@router.get("/test-plan")
def avatar_test_plan(
    settings: Settings = Depends(get_settings),
    _user: Optional[AuthUser] = Depends(get_optional_user),
):
    try:
        return AvatarService(settings).get_test_plan()
    except AvatarError as exc:
        return _error_response(exc)


@router.post("/plan")
def avatar_phrase_plan(
    body: AvatarPlanRequest,
    settings: Settings = Depends(get_settings),
    _user: Optional[AuthUser] = Depends(get_optional_user),
):
    try:
        return AvatarService(settings).plan_phrase(
            text=body.text,
            language=body.language,
            phrase_id=body.phrase_id,
        )
    except AvatarError as exc:
        return _error_response(exc)
