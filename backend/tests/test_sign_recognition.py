import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app


REPO_ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = REPO_ROOT / "artifacts" / "models" / "isl_pilot_v1"
MEDIAPIPE_MODEL = REPO_ROOT / "artifacts" / "models" / "mediapipe" / "holistic_landmarker.task"
SPLITS_PATH = REPO_ROOT / "data" / "splits" / "isl_cslrt_pilot_v1" / "splits.json"
CORPUS_ROOT = Path(r"C:\Users\sjgow\Desktop\SIgnAdapt-Minor project\ISL_CSLRT_Corpus\ISL_CSLRT_Corpus")


def _make_client(sign_model_dir: str = str(MODEL_DIR)) -> TestClient:
    app = create_app()
    settings = Settings(
        sign_model_dir=sign_model_dir,
        mediapipe_model_path=str(MEDIAPIPE_MODEL),
    )
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def test_missing_checkpoint_returns_503():
    client = _make_client(sign_model_dir=str(REPO_ROOT / "artifacts" / "models" / "nonexistent_dir"))
    status_res = client.get("/api/v1/models/status")
    assert status_res.status_code == 200
    assert status_res.json()["recognition"]["available"] is False

    res = client.post("/api/v1/sign", files={"file": ("clip.mp4", b"fake", "video/mp4")})
    assert res.status_code == 503
    assert res.json()["error"]["code"] == "sign_model_unavailable"


def test_invalid_format_empty_and_damaged_media_rejected(tmp_path: Path):
    if not (MODEL_DIR / "model.pt").is_file():
        pytest.skip("Stage 4D model artifact not present.")
    client = _make_client()

    # Unsupported format
    res_fmt = client.post("/api/v1/sign", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert res_fmt.status_code == 400
    assert res_fmt.json()["error"]["code"] == "unsupported_media_format"

    # Empty file
    res_empty = client.post("/api/v1/sign", files={"file": ("empty.mp4", b"", "video/mp4")})
    assert res_empty.status_code == 422
    assert res_empty.json()["error"]["code"] == "empty_video_file"

    # Damaged MP4
    res_dmg = client.post("/api/v1/sign", files={"file": ("broken.mp4", b"not-a-valid-mp4", "video/mp4")})
    assert res_dmg.status_code == 422
    assert res_dmg.json()["error"]["code"] == "invalid_or_damaged_media"

    # Low visibility (blank dark video created with OpenCV)
    blank_mp4 = tmp_path / "blank_dark.mp4"
    writer = cv2.VideoWriter(str(blank_mp4), cv2.VideoWriter_fourcc(*"mp4v"), 15.0, (160, 120))
    for _ in range(15):
        writer.write(np.zeros((120, 160, 3), dtype=np.uint8))
    writer.release()

    with blank_mp4.open("rb") as fh:
        res_blank = client.post("/api/v1/sign", files={"file": ("blank_dark.mp4", fh, "video/mp4")})
    assert res_blank.status_code == 200
    blank_data = res_blank.json()
    assert blank_data["status"] == "low_visibility"
    assert blank_data["retry_recommended"] is True
    assert blank_data["english_caption"] is None


def test_held_out_recording_backend_matches_cli_prediction():
    if not (MODEL_DIR / "model.pt").is_file() or not SPLITS_PATH.is_file() or not CORPUS_ROOT.is_dir():
        pytest.skip("Real corpus or Stage 4D checkpoint not available.")

    splits = json.loads(SPLITS_PATH.read_text(encoding="utf-8"))
    test_row = [r for r in splits["assignments"] if r["split"] == "test"][0]
    video_path = CORPUS_ROOT / test_row["source_relative_path"]
    assert video_path.is_file()

    # 1. CLI prediction
    from ml.training.predict import load_inference_bundle, predict_from_video

    bundle = load_inference_bundle(MODEL_DIR)
    cli_pred = predict_from_video(video_path, bundle)

    # 2. FastAPI POST /api/v1/sign prediction
    client = _make_client()
    with video_path.open("rb") as fh:
        res = client.post("/api/v1/sign", files={"file": (video_path.name, fh, "video/mp4")})

    assert res.status_code == 200
    api_data = res.json()
    assert api_data["auth_mode"] == "guest"
    assert api_data["rejection_validated"] is False
    assert api_data["model_version"] == f"{MODEL_DIR.name}:{cli_pred['architecture']}"
    assert api_data["english_caption"] == cli_pred["predicted_label"]
    assert abs(api_data["raw_softmax_score"] - cli_pred["top_k"][0]["raw_softmax_score"]) < 1e-4
    assert api_data["timing"]["model_inference_ms"] > 0
    assert api_data["timing"]["end_to_end_ms"] >= api_data["timing"]["model_inference_ms"]
