from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.core.security import AuthUser, require_authenticated_user
from app.services.progress_service import (
    AttemptEventInput,
    LessonCompletionInput,
    ProgressService,
    UserPreferences,
)

router = APIRouter(prefix="/api/v1/progress", tags=["Progress"])


@router.get("")
def get_my_progress(
    settings: Settings = Depends(get_settings),
    user: AuthUser = Depends(require_authenticated_user),
):
    """Return progress and preferences strictly scoped to the verified Auth0 user."""
    return ProgressService(settings).get_progress(user.sub)


@router.post("/attempt")
def record_practice_attempt(
    payload: AttemptEventInput,
    settings: Settings = Depends(get_settings),
    user: AuthUser = Depends(require_authenticated_user),
):
    """Record a model-assisted practice attempt (no camera footage is ever stored)."""
    return ProgressService(settings).record_attempt(user.sub, payload)


@router.post("/lesson")
def set_lesson_completed(
    payload: LessonCompletionInput,
    settings: Settings = Depends(get_settings),
    user: AuthUser = Depends(require_authenticated_user),
):
    """Mark a reviewed lesson complete or incomplete for the authenticated user."""
    return ProgressService(settings).set_lesson_completion(user.sub, payload)


@router.put("/preferences")
def save_my_preferences(
    prefs: UserPreferences,
    settings: Settings = Depends(get_settings),
    user: AuthUser = Depends(require_authenticated_user),
):
    """Persist learner preferences for the authenticated user."""
    return ProgressService(settings).update_preferences(user.sub, prefs)


@router.delete("")
def reset_my_progress(
    settings: Settings = Depends(get_settings),
    user: AuthUser = Depends(require_authenticated_user),
):
    """Reset learning progress and attempt history strictly for the authenticated user."""
    return ProgressService(settings).reset_user_progress(user.sub)
