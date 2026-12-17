from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app


def _make_client(auth0_domain: str = "", auth0_audience: str = "") -> TestClient:
    app = create_app()
    settings = Settings(
        auth0_domain=auth0_domain,
        auth0_audience=auth0_audience,
        dataset_root="",
        sign_model_dir="",
        indictrans2_indic_en_path="",
        indictrans2_en_indic_path="",
        asr_model_path="",
        tts_model_path="",
    )
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def test_health_endpoint():
    client = _make_client()
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "SignAdapt API"
    assert "timestamp" in data


def test_models_status_reports_separate_readiness():
    client = _make_client()
    response = client.get("/api/v1/models/status")
    assert response.status_code == 200
    data = response.json()

    for key in (
        "text_processing",
        "reference_catalog",
        "recognition",
        "translation",
        "asr",
        "tts",
        "avatar",
    ):
        assert key in data
        assert "status" in data[key]
        assert "available" in data[key]
        assert "message" in data[key]

    assert data["text_processing"]["available"] is True
    assert data["text_processing"]["status"] == "ready"
    assert data["reference_catalog"]["available"] is False
    assert data["recognition"]["available"] is False
    assert data["translation"]["available"] is False
    assert data["asr"]["available"] is False
    assert data["tts"]["available"] is False
    assert data["tts"]["status"] == "client_only"
    assert data["avatar"]["available"] is True
    assert data["avatar_details"]["viewer_ready"] is True
    assert data["avatar_details"]["reviewed_phrase_count"] == 0
    assert data["auth0_configured"] is False


def test_guest_text_preserves_meaning_punctuation_negation_names_and_numbers():
    client = _make_client()

    # Required acceptance check: "I do not need 2 tickets?"
    response = client.post(
        "/api/v1/text",
        json={
            "text": "  I do not need 2 tickets?  ",
            "source_language": "en",
            "requested_action": "text-to-sign",
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["processed_text"] == "I do not need 2 tickets?"
    assert data["auth_mode"] == "guest"
    assert data["meaning_preserved"] is True
    assert data["avatar_status"]["available"] is True
    assert len(data["warnings"]) >= 1

    # Additional check for proper names, contractions, numbers, and punctuation
    response2 = client.post(
        "/api/v1/text",
        json={
            "text": "Aarav won't arrive at 5:30 PM, right!",
            "source_language": "en-IN",
            "requested_action": "text-to-speech",
        },
    )
    assert response2.status_code == 200
    assert response2.json()["processed_text"] == "Aarav won't arrive at 5:30 PM, right!"


def test_blank_and_oversized_text_return_structured_errors():
    client = _make_client()

    blank_res = client.post(
        "/api/v1/text",
        json={"text": "   \t\n  ", "source_language": "en", "requested_action": "process"},
    )
    assert blank_res.status_code == 422
    blank_data = blank_res.json()
    assert blank_data["error"]["code"] == "validation_error"
    assert "blank" in blank_data["error"]["message"].lower()
    assert blank_data["error"]["request_id"]

    long_res = client.post(
        "/api/v1/text",
        json={"text": "a" * 2001, "source_language": "en", "requested_action": "process"},
    )
    assert long_res.status_code == 422
    assert long_res.json()["error"]["code"] == "validation_error"


def test_unavailable_modality_routes_return_503_structured_errors():
    client = _make_client()

    sign_res = client.post("/api/v1/sign", files={"file": ("sample.mp4", b"fake-video", "video/mp4")})
    assert sign_res.status_code == 503
    assert sign_res.json()["error"]["code"] == "sign_model_unavailable"

    voice_res = client.post("/api/v1/voice", files={"file": ("sample.wav", b"fake-audio", "audio/wav")})
    assert voice_res.status_code == 503
    assert voice_res.json()["error"]["code"] == "asr_provider_unavailable"

    speech_res = client.post("/api/v1/speech", json={"text": "Hello", "language": "en-IN"})
    assert speech_res.status_code == 503
    assert speech_res.json()["error"]["code"] == "tts_provider_unavailable"


def test_cors_allows_port_3000_origins():
    client = _make_client()
    for origin in ("http://localhost:3000", "http://127.0.0.1:3000"):
        res = client.options(
            "/api/v1/text",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
            },
        )
        assert res.status_code == 200
        assert res.headers.get("access-control-allow-origin") == origin
