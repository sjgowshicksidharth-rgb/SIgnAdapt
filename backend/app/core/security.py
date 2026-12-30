import logging
from typing import Any, Dict, List, Optional

import jwt
from fastapi import Depends, Header
from jwt import PyJWKClient, PyJWTError
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


class AuthError(Exception):
    """Structured authentication/authorization error."""

    def __init__(self, status_code: int, code: str, message: str):
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(message)


class AuthUser(BaseModel):
    sub: str
    iss: str
    aud: Any
    exp: int
    scope: Optional[str] = None
    permissions: List[str] = Field(default_factory=list)


class Auth0TokenVerifier:
    """Verifies Auth0 JWT access tokens against JWKS, issuer, audience, expiry, and algorithms."""

    def __init__(self, settings: Settings, jwk_client: Optional[Any] = None):
        self.settings = settings
        self._jwk_client = jwk_client

    @property
    def jwk_client(self) -> Any:
        if self._jwk_client is None:
            self._jwk_client = PyJWKClient(self.settings.jwks_url, cache_keys=True)
        return self._jwk_client

    def verify_token(self, token: str) -> AuthUser:
        if not self.settings.is_auth0_configured:
            raise AuthError(
                status_code=503,
                code="auth_not_configured",
                message="Auth0 token verification is not configured on the server.",
            )

        try:
            header = jwt.get_unverified_header(token)
        except PyJWTError as exc:
            raise AuthError(401, "invalid_token_header", "Malformed JWT header.") from exc

        alg = str(header.get("alg", "")).upper()
        if not alg or alg == "NONE" or alg not in self.settings.auth0_algorithms:
            raise AuthError(
                401,
                "invalid_token_algorithm",
                f"Token algorithm '{alg or 'missing'}' is not permitted.",
            )

        try:
            signing_key = self.jwk_client.get_signing_key_from_jwt(token)
            payload: Dict[str, Any] = jwt.decode(
                token,
                signing_key.key,
                algorithms=self.settings.auth0_algorithms,
                audience=self.settings.auth0_audience,
                issuer=self.settings.resolved_auth0_issuer,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise AuthError(401, "token_expired", "Access token has expired.") from exc
        except jwt.InvalidAudienceError as exc:
            raise AuthError(401, "invalid_audience", "Access token audience is invalid.") from exc
        except jwt.InvalidIssuerError as exc:
            raise AuthError(401, "invalid_issuer", "Access token issuer is invalid.") from exc
        except jwt.InvalidAlgorithmError as exc:
            raise AuthError(401, "invalid_token_algorithm", "Access token algorithm is not allowed.") from exc
        except PyJWTError as exc:
            logger.warning("JWT verification failed (%s): %s", type(exc).__name__, exc)
            raise AuthError(401, "invalid_token", "Access token verification failed.") from exc
        except Exception as exc:
            raise AuthError(503, "jwks_unavailable", "Unable to verify token signing key.") from exc

        permissions = payload.get("permissions")
        if not isinstance(permissions, list):
            permissions = []

        return AuthUser(
            sub=str(payload["sub"]),
            iss=str(payload["iss"]),
            aud=payload["aud"],
            exp=int(payload["exp"]),
            scope=payload.get("scope"),
            permissions=[str(p) for p in permissions],
        )


def get_token_verifier(settings: Settings = Depends(get_settings)) -> Auth0TokenVerifier:
    return Auth0TokenVerifier(settings=settings)


def _extract_bearer_token(authorization: Optional[str]) -> str:
    if not authorization:
        raise AuthError(401, "missing_authorization", "Authorization Bearer token is required.")
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise AuthError(401, "invalid_authorization_header", "Authorization header must be 'Bearer <token>'.")
    return parts[1].strip()


def get_optional_user(
    authorization: Optional[str] = Header(default=None),
    verifier: Auth0TokenVerifier = Depends(get_token_verifier),
) -> Optional[AuthUser]:
    """
    Guest-safe dependency:
    - If no Authorization header is sent, returns None (guest access).
    - If an Authorization header IS sent, it must be a valid Bearer JWT.
    - Never trusts client-side flags (e.g. sessionStorage or custom guest headers) as auth proof.
    """
    if authorization is None:
        return None
    token = _extract_bearer_token(authorization)
    return verifier.verify_token(token)


def require_authenticated_user(
    authorization: Optional[str] = Header(default=None),
    verifier: Auth0TokenVerifier = Depends(get_token_verifier),
) -> AuthUser:
    """
    Protected-route dependency:
    - Fails closed if Auth0 is not configured on the server.
    - Requires and verifies a valid Auth0 Bearer JWT.
    """
    if not verifier.settings.is_auth0_configured:
        raise AuthError(
            status_code=503,
            code="auth_not_configured",
            message="Protected routes are closed because Auth0 verification is not configured.",
        )
    token = _extract_bearer_token(authorization)
    return verifier.verify_token(token)
