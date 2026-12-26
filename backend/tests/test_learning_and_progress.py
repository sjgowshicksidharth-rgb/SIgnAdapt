import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.security import AuthUser, require_authenticated_user
from app.main import create_app


def _make_client(tmp_path: Path, catalog_path: Path | None = None, dataset_root: Path | None = None):
    app = create_app()
    settings = Settings(
        auth0_domain="",
        auth0_audience="",
        dataset_root=str(dataset_root) if dataset_root else "",
        pilot_catalog_path=str(catalog_path) if catalog_path else str(tmp_path / "missing_catalog.json"),
        progress_store_path=str(tmp_path / "progress.json"),
        sign_model_dir="",
        indictrans2_indic_en_path="",
        indictrans2_en_indic_path="",
        asr_model_path="",
        tts_model_path="",
    )
    app.dependency_overrides[get_settings] = lambda: settings
    return app, TestClient(app)


def test_learning_empty_and_unreviewed_vs_reviewed_fixture(tmp_path: Path):
    # 1. Empty / missing catalog
    _, empty_client = _make_client(tmp_path)
    resp = empty_client.get("/api/v1/learning/resources")
    assert resp.status_code == 200
    assert resp.json()["reviewed_count"] == 0
    assert resp.json()["reviewed_resources"] == []

    # 2. Mixed catalog: 1 reviewed fixture with missing asset, 1 unreviewed item
    dataset_root = tmp_path / "dataset"
    dataset_root.mkdir()
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "catalog_scope": "test_fixture",
                "items": [
                    {
                        "phrase_id": "phr_reviewed_001",
                        "clip_id": "clip_000000000001",
                        "phrase": "help me",
                        "gloss": "HELP ME",
                        "review_state": "reviewed",
                        "reviewed_by": "test_isl_reviewer",
                        "source_relative_path": "missing/help.mp4",
                    },
                    {
                        "phrase_id": "phr_pending_002",
                        "clip_id": "clip_000000000002",
                        "phrase": "who are you",
                        "gloss": "WHO YOU",
                        "review_state": "awaiting_isl_review",
                        "reviewed_by": None,
                        "source_relative_path": "missing/who.mp4",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    _, client = _make_client(tmp_path, catalog_path=catalog_path, dataset_root=dataset_root)
    data = client.get("/api/v1/learning/resources").json()
    assert data["reviewed_count"] == 1
    assert data["review_workflow_count"] == 1
    assert data["reviewed_resources"][0]["phrase_id"] == "phr_reviewed_001"
    assert data["reviewed_resources"][0]["asset_available"] is False
    assert data["reviewed_resources"][0]["asset_error"] is not None
    assert data["review_workflow_items"][0]["phrase_id"] == "phr_pending_002"


def test_progress_requires_auth_and_isolates_accounts(tmp_path: Path):
    app, client = _make_client(tmp_path)

    # Unauthenticated request must fail closed
    assert client.get("/api/v1/progress").status_code in (401, 503)

    current_user = {"user": AuthUser(sub="auth0|user_alpha", iss="https://example.auth0.com/", aud=["api"], exp=9999999999)}
    app.dependency_overrides[require_authenticated_user] = lambda: current_user["user"]

    # User A records attempts & completes a lesson
    r1 = client.post(
        "/api/v1/progress/attempt",
        json={"phrase_id": "phr_1", "phrase_label": "help me", "outcome": "matched_target", "is_review_preview": False},
    )
    assert r1.status_code == 200
    r2 = client.post(
        "/api/v1/progress/attempt",
        json={"phrase_id": "phr_1", "phrase_label": "help me", "outcome": "different_prediction", "predicted_phrase": "who are you", "is_review_preview": False},
    )
    assert r2.status_code == 200
    r3 = client.post("/api/v1/progress/lesson", json={"phrase_id": "phr_1", "completed": True})
    assert r3.status_code == 200
    alpha = r3.json()
    assert alpha["attempt_count"] == 2
    assert alpha["target_match_count"] == 1
    assert alpha["different_prediction_count"] == 1
    assert alpha["completed_lesson_count"] == 1

    # Switch to User B -> completely isolated empty state
    current_user["user"] = AuthUser(sub="auth0|user_beta", iss="https://example.auth0.com/", aud=["api"], exp=9999999999)
    beta = client.get("/api/v1/progress").json()
    assert beta["attempt_count"] == 0
    assert beta["completed_lesson_count"] == 0

    # User B updates preferences & resets own progress -> User A remains intact
    client.put("/api/v1/progress/preferences", json={"prefer_avatar": True, "tts_enabled": False, "captions_enabled": True, "reduced_motion": True, "notifications_enabled": False})
    client.delete("/api/v1/progress")

    current_user["user"] = AuthUser(sub="auth0|user_alpha", iss="https://example.auth0.com/", aud=["api"], exp=9999999999)
    alpha_after = client.get("/api/v1/progress").json()
    assert alpha_after["attempt_count"] == 2
    assert alpha_after["completed_lesson_count"] == 1
    assert alpha_after["preferences"]["prefer_avatar"] is False
