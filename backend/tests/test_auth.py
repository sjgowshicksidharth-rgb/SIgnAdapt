from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.security import Auth0TokenVerifier, get_token_verifier
from app.main import create_app


def _generate_rsa_keypair():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    return private_key, public_key


class _MockJWKClient:
    def __init__(self, public_key):
        self.public_key = public_key

    def get_signing_key_from_jwt(self, _token: str):
        return SimpleNamespace(key=self.public_key)


def _make_auth_client(settings: Settings, public_key=None):
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    if public_key is not None:
        verifier = Auth0TokenVerifier(settings=settings, jwk_client=_MockJWKClient(public_key))
        app.dependency_overrides[get_token_verifier] = lambda: verifier
    return TestClient(app)


def test_missing_auth0_config_closes_protected_routes_but_allows_guest_text():
    settings = Settings(auth0_domain="", auth0_audience="")
    client = _make_auth_client(settings)

    # Protected route must stay closed even if client sends fake guest headers
    protected_res = client.get(
        "/api/v1/auth/me",
        headers={"X-Guest": "true", "X-Session-Storage": "signadapt_guest=true"},
    )
    assert protected_res.status_code == 503
    assert protected_res.json()["error"]["code"] == "auth_not_configured"

    # Guest-safe text route remains usable
    guest_res = client.post(
        "/api/v1/text",
        json={"text": "I do not need 2 tickets?", "source_language": "en", "requested_action": "process"},
    )
    assert guest_res.status_code == 200
    assert guest_res.json()["auth_mode"] == "guest"


def test_protected_route_rejects_missing_or_fake_guest_auth():
    _, public_key = _generate_rsa_keypair()
    settings = Settings(
        auth0_domain="example-tenant.us.auth0.com",
        auth0_audience="http://127.0.0.1:8000",
    )
    client = _make_auth_client(settings, public_key=public_key)

    res = client.get("/api/v1/auth/me", headers={"X-Guest": "true"})
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "missing_authorization"


def test_valid_rs256_jwt_verifies_and_grants_access():
    private_key, public_key = _generate_rsa_keypair()
    settings = Settings(
        auth0_domain="example-tenant.us.auth0.com",
        auth0_audience="http://127.0.0.1:8000",
    )
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "sub": "auth0|user-123",
            "iss": "https://example-tenant.us.auth0.com/",
            "aud": "http://127.0.0.1:8000",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=15)).timestamp()),
            "scope": "openid profile email",
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "test-key-1"},
    )

    client = _make_auth_client(settings, public_key=public_key)
    me_res = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200
    assert me_res.json()["sub"] == "auth0|user-123"

    text_res = client.post(
        "/api/v1/text",
        headers={"Authorization": f"Bearer {token}"},
        json={"text": "I do not need 2 tickets?", "source_language": "en", "requested_action": "process"},
    )
    assert text_res.status_code == 200
    assert text_res.json()["auth_mode"] == "authenticated"
    assert text_res.json()["user_sub"] == "auth0|user-123"


def test_bad_tokens_rejected_with_401():
    private_key, public_key = _generate_rsa_keypair()
    settings = Settings(
        auth0_domain="example-tenant.us.auth0.com",
        auth0_audience="http://127.0.0.1:8000",
    )
    client = _make_auth_client(settings, public_key=public_key)
    now = datetime.now(timezone.utc)

    # 1. Expired token
    expired_token = jwt.encode(
        {
            "sub": "auth0|user-123",
            "iss": "https://example-tenant.us.auth0.com/",
            "aud": "http://127.0.0.1:8000",
            "exp": int((now - timedelta(minutes=5)).timestamp()),
        },
        private_key,
        algorithm="RS256",
    )
    res_exp = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired_token}"})
    assert res_exp.status_code == 401
    assert res_exp.json()["error"]["code"] == "token_expired"

    # 2. Wrong audience
    wrong_aud = jwt.encode(
        {
            "sub": "auth0|user-123",
            "iss": "https://example-tenant.us.auth0.com/",
            "aud": "https://wrong-api.example.com",
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        private_key,
        algorithm="RS256",
    )
    res_aud = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {wrong_aud}"})
    assert res_aud.status_code == 401
    assert res_aud.json()["error"]["code"] == "invalid_audience"

    # 3. Wrong issuer
    wrong_iss = jwt.encode(
        {
            "sub": "auth0|user-123",
            "iss": "https://evil-issuer.example.com/",
            "aud": "http://127.0.0.1:8000",
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        private_key,
        algorithm="RS256",
    )
    res_iss = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {wrong_iss}"})
    assert res_iss.status_code == 401
    assert res_iss.json()["error"]["code"] == "invalid_issuer"

    # 4. Disallowed algorithm (HS256)
    hs256_token = jwt.encode(
        {
            "sub": "auth0|user-123",
            "iss": "https://example-tenant.us.auth0.com/",
            "aud": "http://127.0.0.1:8000",
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        "secret-key",
        algorithm="HS256",
    )
    res_alg = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {hs256_token}"})
    assert res_alg.status_code == 401
    assert res_alg.json()["error"]["code"] == "invalid_token_algorithm"

    # 5. Bad token sent to guest-safe POST /api/v1/text must still be rejected
    res_text_bad = client.post(
        "/api/v1/text",
        headers={"Authorization": "Bearer not-a-real-jwt"},
        json={"text": "Hello", "source_language": "en", "requested_action": "process"},
    )
    assert res_text_bad.status_code == 401
