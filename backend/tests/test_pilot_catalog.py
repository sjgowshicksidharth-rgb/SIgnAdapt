import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app


def _setup_fixture_catalog(tmp_path: Path, create_media_file: bool = True):
    dataset_root = tmp_path / "dataset"
    rel_path = "Videos_Sentence_Level/help me/help me (1).MP4"
    media_file = dataset_root / rel_path
    media_file.parent.mkdir(parents=True, exist_ok=True)
    if create_media_file:
        media_file.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0123456789" * 200)

    catalog_path = tmp_path / "pilot_catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "catalog_scope": "local_review_view",
                "exclusions_count": 6,
                "items": [
                    {
                        "phrase_id": "phrase_375d8089619e",
                        "clip_id": "clip_096a7db79a80",
                        "phrase": "help me",
                        "raw_label": "help me",
                        "gloss": "HELP ME",
                        "aliases": [],
                        "source_relative_path": rel_path,
                        "source_type": "human_dataset_reference",
                        "review_state": "awaiting_isl_review",
                        "review_label": "Dataset example · awaiting ISL review",
                        "reviewed_by": None,
                        "fps": 25.0,
                        "width": 1920,
                        "height": 1080,
                        "duration_sec": 4.16,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    app = create_app()
    settings = Settings(
        dataset_root=str(dataset_root),
        pilot_catalog_path=str(catalog_path),
    )
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app), media_file


def test_phrases_endpoint_hides_raw_paths(tmp_path: Path):
    client, _ = _setup_fixture_catalog(tmp_path)
    res = client.get("/api/v1/phrases")
    assert res.status_code == 200
    data = res.json()
    assert data["total_phrases"] == 1
    assert data["catalog_scope"] == "local_review_view"
    item = data["phrases"][0]
    assert item["phrase"] == "help me"
    assert item["clip_id"] == "clip_096a7db79a80"
    assert item["review_label"] == "Dataset example · awaiting ISL review"
    assert "source_relative_path" not in item


def test_text_to_sign_lookup_and_negation_preservation(tmp_path: Path):
    client, _ = _setup_fixture_catalog(tmp_path)

    # 1. Exact pilot phrase: "help me"
    res_ok = client.post(
        "/api/v1/text",
        json={"text": "help me", "source_language": "en", "requested_action": "text-to-sign"},
    )
    assert res_ok.status_code == 200
    d_ok = res_ok.json()
    assert d_ok["matched_phrase"] is True
    assert d_ok["phrase_id"] == "phrase_375d8089619e"
    assert d_ok["clip_id"] == "clip_096a7db79a80"
    assert d_ok["caption"] == "help me"
    assert d_ok["source_type"] == "human_dataset_reference"
    assert d_ok["review_state"] == "awaiting_isl_review"
    assert d_ok["media_url"] == "/api/v1/media/reference/clip_096a7db79a80"

    # 2. Negated phrase: "do not help me" must NOT match "help me"
    res_neg = client.post(
        "/api/v1/text",
        json={"text": "do not help me", "source_language": "en", "requested_action": "text-to-sign"},
    )
    assert res_neg.status_code == 200
    d_neg = res_neg.json()
    assert d_neg["processed_text"] == "do not help me"
    assert d_neg["matched_phrase"] is False
    assert d_neg["match_type"] == "unmatched"
    assert d_neg["media_url"] is None

    # 3. Unknown sentence
    res_unk = client.post(
        "/api/v1/text",
        json={"text": "where is the railway station?", "source_language": "en", "requested_action": "text-to-sign"},
    )
    assert res_unk.status_code == 200
    assert res_unk.json()["matched_phrase"] is False
    assert res_unk.json()["media_url"] is None


def test_missing_clip_and_path_rejection_and_range_requests(tmp_path: Path):
    client, media_file = _setup_fixture_catalog(tmp_path, create_media_file=True)
    file_size = media_file.stat().st_size

    # Full stream
    res_full = client.get("/api/v1/media/reference/clip_096a7db79a80")
    assert res_full.status_code == 200
    assert res_full.headers.get("accept-ranges") == "bytes"
    assert int(res_full.headers.get("content-length")) == file_size

    # Byte-range 206 Partial Content
    res_range = client.get(
        "/api/v1/media/reference/clip_096a7db79a80",
        headers={"Range": "bytes=0-127"},
    )
    assert res_range.status_code == 206
    assert res_range.headers.get("content-range") == f"bytes 0-127/{file_size}"
    assert len(res_range.content) == 128

    # Unsatisfiable range 416
    res_bad_range = client.get(
        "/api/v1/media/reference/clip_096a7db79a80",
        headers={"Range": f"bytes={file_size + 100}-"},
    )
    assert res_bad_range.status_code == 416

    # Path traversal / invalid clip ID rejection
    res_traversal = client.get("/api/v1/media/reference/..%2F..%2Fetc%2Fpasswd")
    assert res_traversal.status_code in (400, 404)

    res_arbitrary = client.get("/api/v1/media/reference/Videos_Sentence_Level")
    assert res_arbitrary.status_code == 400
    assert res_arbitrary.json()["error"]["code"] == "invalid_clip_id"

    res_unknown_id = client.get("/api/v1/media/reference/clip_000000000000")
    assert res_unknown_id.status_code == 404
    assert res_unknown_id.json()["error"]["code"] == "clip_not_found"

    # Missing media file on disk
    client_missing, _ = _setup_fixture_catalog(tmp_path / "missing_case", create_media_file=False)
    res_missing_media = client_missing.get("/api/v1/media/reference/clip_096a7db79a80")
    assert res_missing_media.status_code == 404
    assert res_missing_media.json()["error"]["code"] == "media_file_missing"

    res_text_missing = client_missing.post(
        "/api/v1/text",
        json={"text": "help me", "source_language": "en", "requested_action": "text-to-sign"},
    )
    assert res_text_missing.status_code == 200
    assert res_text_missing.json()["matched_phrase"] is False
    assert res_text_missing.json()["media_url"] is None
