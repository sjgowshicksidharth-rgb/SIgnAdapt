import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app
from app.services.avatar_service import AvatarError, AvatarService, resolve_asset


def _make_client() -> TestClient:
    app = create_app()
    settings = Settings(
        auth0_domain="",
        auth0_audience="",
        dataset_root="",
        sign_model_dir="",
        indictrans2_indic_en_path="",
        indictrans2_en_indic_path="",
        asr_model_path="",
        tts_model_path="",
    )
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def test_avatar_status_reports_viewer_separately_from_approved_phrases():
    client = _make_client()
    resp = client.get("/api/v1/avatar/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["viewer_ready"] is True
    assert data["test_animation_available"] is True
    assert data["reviewed_phrase_count"] == 0
    assert data["supported_phrase_ids"] == []


def test_avatar_test_plan_returns_six_second_explicit_sequence():
    client = _make_client()
    resp = client.get("/api/v1/avatar/test-plan")
    assert resp.status_code == 200
    plan = resp.json()
    assert plan["id"] == "motion-test"
    assert plan["review_status"] == "animation_test"
    assert plan["caption"] == "Animation test — not ISL"
    assert plan["avatar_url"] == "/assets/avatar-test.glb"
    assert plan["requires_facial_controls"] is False
    clips = plan["clips"]
    assert [c["name"] for c in clips] == ["arm-check", "finger-check"]
    assert sum(c["duration_seconds"] for c in clips) == 6
    assert all(c["transition_seconds"] == 0 for c in clips)


def test_avatar_phrase_plan_never_falls_back_to_test_animation():
    client = _make_client()
    resp = client.post("/api/v1/avatar/plan", json={"text": "help me", "language": "en"})
    assert resp.status_code == 422
    body = resp.json()
    assert body["error"]["code"] == "avatar_motion_unavailable"
    assert body["error"]["reviewed_phrase_count"] == 0


def test_avatar_service_rejects_traversal_and_draft_phrases(tmp_path: Path):
    asset_root = tmp_path / "assets"
    asset_root.mkdir()
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "phrases": [
                    {
                        "id": "help-me-draft",
                        "meaning": "help me",
                        "english_phrases": ["help me"],
                        "avatar_url": "/assets/avatar-test.glb",
                        "clips": [{"name": "arm-check", "duration_seconds": 3, "transition_seconds": 0}],
                        "review_status": "draft",
                        "requires_facial_controls": True,
                        "provenance": {"creator": "test", "license": "CC0-1.0"},
                        "review": None,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    try:
        resolve_asset(asset_root, "/assets/../secret.glb")
        assert False, "Expected path traversal rejection"
    except AvatarError as exc:
        assert exc.code == "assets_unavailable"

    svc = AvatarService(Settings(), manifest_path=manifest_path, asset_root=asset_root)
    try:
        svc.plan_phrase("help me", "en")
        assert False, "Expected draft rejection"
    except AvatarError as exc:
        assert exc.status_code == 409
        assert exc.code == "review_required"
