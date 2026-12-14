from fastapi import APIRouter, Depends

from app.core.security import AuthUser, require_authenticated_user

router = APIRouter(prefix="/api/v1/auth", tags=["Auth"])


@router.get("/me")
def get_authenticated_profile(user: AuthUser = Depends(require_authenticated_user)):
    """Protected endpoint requiring a verified Auth0 Bearer access token."""
    return {
        "authenticated": True,
        "sub": user.sub,
        "iss": user.iss,
        "aud": user.aud,
        "scope": user.scope,
        "permissions": user.permissions,
    }
